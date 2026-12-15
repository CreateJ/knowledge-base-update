import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db
from .links import parse_sample_url, normalize_url_template, extract_page_id_from_url
from .sync import create_task, start_task
from .tree import parse_tree, Node
from .wecom import get_client, WeComError

app = FastAPI(title="知识库链接同步")
db.init_db()


# ---------- 页面 ----------
@app.get("/")
def index():
    return FileResponse(config.STATIC_DIR / "index.html")


# ---------- 树导入 ----------
class TreeIn(BaseModel):
    name: str
    data: object


def _store_tree(name: str, raw: str, nodes: list[Node]) -> dict:
    cur = db.execute(
        "INSERT INTO trees (name, raw_json, node_count, created_at) VALUES (?, ?, ?, ?)",
        (name, raw, len(nodes), db.now()),
    )
    tree_id = cur.lastrowid
    for n in nodes:
        db.execute(
            """INSERT OR REPLACE INTO nodes
               (tree_id, node_key, title, node_path, page_id, node_type, sort_order, depth, has_url, own_url)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                tree_id,
                n.node_key,
                n.title,
                n.node_path,
                n.page_id,
                n.node_type,
                n.sort_order,
                n.depth,
                1 if n.url else 0,
                n.url,
            ),
        )
    return {"tree_id": tree_id, "node_count": len(nodes)}


@app.post("/api/trees")
def import_tree(body: TreeIn):
    try:
        nodes = parse_tree(body.data)
    except Exception as e:
        raise HTTPException(400, f"树解析失败: {e}")
    raw = json.dumps(body.data, ensure_ascii=False)
    result = _store_tree(body.name, raw, nodes)
    return result


@app.post("/api/trees/upload")
async def upload_tree(name: str, file: UploadFile = File(...)):
    raw_bytes = await file.read()
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except Exception as e:
        raise HTTPException(400, f"文件不是合法 JSON: {e}")
    try:
        nodes = parse_tree(data)
    except Exception as e:
        raise HTTPException(400, f"树解析失败: {e}")
    return _store_tree(name, json.dumps(data, ensure_ascii=False), nodes)


@app.get("/api/trees")
def list_trees():
    return [dict(r) for r in db.query("SELECT * FROM trees ORDER BY id DESC")]


@app.get("/api/trees/{tree_id}/nodes")
def tree_nodes(tree_id: int, limit: int = 500, offset: int = 0):
    rows = db.query(
        "SELECT * FROM nodes WHERE tree_id = ? ORDER BY sort_order LIMIT ? OFFSET ?",
        (tree_id, limit, offset),
    )
    total = db.query_one("SELECT COUNT(*) c FROM nodes WHERE tree_id = ?", (tree_id,))["c"]
    return {"total": total, "nodes": [dict(r) for r in rows]}


# ---------- 链接模板 ----------
class TemplateIn(BaseModel):
    name: str
    sample_url: str = ""
    url_template: str = ""


@app.post("/api/templates")
def create_template(body: TemplateIn):
    template = body.url_template.strip()
    if not template and body.sample_url.strip():
        template = body.sample_url.strip()
    if not template:
        raise HTTPException(400, "需要 sample_url 或 url_template")
    try:
        template = normalize_url_template(template)
    except ValueError as e:
        raise HTTPException(400, str(e))
    cur = db.execute(
        "INSERT INTO link_templates (name, url_template, sample_url, created_at) VALUES (?, ?, ?, ?)",
        (body.name, template, body.sample_url, db.now()),
    )
    return {"id": cur.lastrowid, "url_template": template}


@app.get("/api/templates")
def list_templates():
    return [dict(r) for r in db.query("SELECT * FROM link_templates ORDER BY id DESC")]


@app.delete("/api/templates/{tid}")
def delete_template(tid: int):
    db.execute("DELETE FROM link_templates WHERE id = ?", (tid,))
    return {"ok": True}


@app.post("/api/templates/preview")
def preview_link(body: dict):
    from .links import render_url

    template = body.get("url_template", "")
    page_id = body.get("page_id", "")
    if not template or not page_id:
        raise HTTPException(400, "需要 url_template 和 page_id")
    return {"url": render_url(template, page_id)}


# ---------- 知识集 ----------
@app.get("/api/config/status")
def config_status():
    return {
        "corpid_set": bool(config.CORPID),
        "corpsecret_set": bool(config.CORPSECRET),
        "kb_dry_run": config.KB_DRY_RUN,
        "kb_program_id_set": bool(config.KB_PROGRAM_ID),
        "kb_ability_id_set": bool(config.KB_ABILITY_ID),
    }


@app.get("/api/kb/list")
def kb_list():
    try:
        return {"list": get_client().kb_list()}
    except WeComError as e:
        raise HTTPException(502, str(e))
    except Exception as e:
        raise HTTPException(502, f"请求失败: {e}")


# ---------- 同步任务 ----------
class SyncIn(BaseModel):
    tree_id: int
    template_id: int
    kb_id: str
    kb_name: str = ""
    dry_run: bool = False


@app.post("/api/sync")
def run_sync_task(body: SyncIn):
    if not db.query_one("SELECT id FROM trees WHERE id = ?", (body.tree_id,)):
        raise HTTPException(404, "tree 不存在")
    if not db.query_one("SELECT id FROM link_templates WHERE id = ?", (body.template_id,)):
        raise HTTPException(404, "template 不存在")
    if not body.kb_id.strip():
        raise HTTPException(400, "kb_id 不能为空")
    task_id = create_task(body.tree_id, body.template_id, body.kb_id.strip(), body.kb_name, body.dry_run)
    start_task(task_id)
    return {"task_id": task_id}


@app.get("/api/tasks")
def list_tasks():
    return [dict(r) for r in db.query("SELECT * FROM sync_tasks ORDER BY id DESC LIMIT 100")]


@app.get("/api/tasks/{task_id}")
def task_detail(task_id: int):
    task = db.query_one("SELECT * FROM sync_tasks WHERE id = ?", (task_id,))
    if not task:
        raise HTTPException(404, "task 不存在")
    return dict(task)


@app.get("/api/tasks/{task_id}/records")
def task_records(task_id: int, status: str = "", limit: int = 500, offset: int = 0):
    sql = "SELECT * FROM sync_records WHERE task_id = ?"
    params: list = [task_id]
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY id LIMIT ? OFFSET ?"
    params += [limit, offset]
    rows = db.query(sql, tuple(params))
    total = db.query_one(
        "SELECT COUNT(*) c FROM sync_records WHERE task_id = ?" + (" AND status = ?" if status else ""),
        tuple(params[:-2]) if status else (task_id,),
    )["c"]
    return {"total": total, "records": [dict(r) for r in rows]}


# ---------- 专区调试模式 ----------
class DebugOpenIn(BaseModel):
    debug_token: str


@app.post("/api/debug/open")
def debug_open(body: DebugOpenIn):
    """开启调试模式：先调应用侧 open_debug_mode，再让专区程序调 SDK spec_open_debug_mode。"""
    program_id = config.KB_PROGRAM_ID
    if not program_id:
        raise HTTPException(400, "未配置 KB_PROGRAM_ID")
    if not body.debug_token.strip():
        raise HTTPException(400, "debug_token 不能为空")
    client = get_client()
    try:
        r1 = client.debug_open(program_id, body.debug_token.strip())
    except WeComError as e:
        raise HTTPException(502, f"open_debug_mode 失败: {e}")

    # 第二步：通知专区程序调 SDK spec_open_debug_mode
    sdk_result = {"skipped": True, "reason": "未配置 ZONE_PROGRAM_URL/ZONE_ADMIN_TOKEN"}
    if config.ZONE_PROGRAM_URL and config.ZONE_ADMIN_TOKEN:
        try:
            import requests as _req
            resp = _req.post(
                f"{config.ZONE_PROGRAM_URL}/_admin/debug_open",
                json={
                    "debug_token": body.debug_token.strip(),
                    "access_token": client.get_token(),
                },
                headers={"X-Admin-Token": config.ZONE_ADMIN_TOKEN},
                timeout=15,
            )
            sdk_result = resp.json()
        except Exception as e:
            sdk_result = {"ok": False, "errmsg": str(e)}
    return {"app_side": r1, "sdk_side": sdk_result}


@app.post("/api/debug/close")
def debug_close():
    program_id = config.KB_PROGRAM_ID
    if not program_id:
        raise HTTPException(400, "未配置 KB_PROGRAM_ID")
    try:
        return get_client().debug_close(program_id)
    except WeComError as e:
        raise HTTPException(502, str(e))


@app.get("/api/debug/status")
def debug_status():
    program_id = config.KB_PROGRAM_ID
    if not program_id:
        raise HTTPException(400, "未配置 KB_PROGRAM_ID")
    try:
        return get_client().debug_status(program_id)
    except WeComError as e:
        raise HTTPException(502, str(e))


# 静态资源
app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")
