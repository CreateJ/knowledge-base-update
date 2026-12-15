"""同步引擎：树节点 → smartpage 链接 → 知识集批量添加。"""

import threading
import traceback

from . import config, db
from .links import render_url
from .tree import sanitize_filename
from .wecom import get_client, WeComError

_running: dict[int, threading.Thread] = {}


def _set_task(task_id: int, **fields):
    sets = ", ".join(f"{k} = ?" for k in fields)
    db.execute(f"UPDATE sync_tasks SET {sets} WHERE id = ?", (*fields.values(), task_id))


def create_task(tree_id: int, template_id: int, kb_id: str, kb_name: str = "", dry_run: bool = False) -> int:
    ts = db.now()
    cur = db.execute(
        """INSERT INTO sync_tasks (tree_id, template_id, kb_id, kb_name, dry_run, status, created_at)
           VALUES (?, ?, ?, ?, ?, 'pending', ?)""",
        (tree_id, template_id, kb_id, kb_name, int(dry_run or config.KB_DRY_RUN), ts),
    )
    return cur.lastrowid


def start_task(task_id: int):
    t = threading.Thread(target=run_sync, args=(task_id,), daemon=True)
    _running[task_id] = t
    t.start()


def run_sync(task_id: int):
    _set_task(task_id, status="running", message="初始化")
    try:
        task = db.query_one("SELECT * FROM sync_tasks WHERE id = ?", (task_id,))
        template = db.query_one("SELECT * FROM link_templates WHERE id = ?", (task["template_id"],))
        nodes = db.query(
            "SELECT * FROM nodes WHERE tree_id = ? ORDER BY sort_order", (task["tree_id"],)
        )

        # 生成链接并写入 sync_records
        records = []
        skipped = 0
        for n in nodes:
            page_id = (n["page_id"] or "").strip()
            if not page_id and not n["has_url"]:
                db.execute(
                    """INSERT INTO sync_records (task_id, node_id, doc_name, web_url, status, errmsg)
                       VALUES (?, ?, ?, '', 'skipped', '缺少 page_id，无法生成 smartpage 链接')""",
                    (task_id, n["id"], n["title"] or ""),
                )
                skipped += 1
                continue
            if page_id:
                url = render_url(template["url_template"], page_id)
            elif n["own_url"]:
                url = n["own_url"]
            else:
                url = ""
            doc_name = sanitize_filename(
                n["title"] or n["page_id"] or n["node_path"] or n["node_key"]
            )
            cur = db.execute(
                """INSERT INTO sync_records (task_id, node_id, doc_name, web_url, status, batch_index)
                   VALUES (?, ?, ?, ?, 'pending', NULL)""",
                (task_id, n["id"], doc_name, url),
            )
            records.append({"record_id": cur.lastrowid, "node": n, "doc_name": doc_name, "url": url})

        total = len(records)
        _set_task(task_id, total=total, skipped=skipped, message=f"共 {total} 条待同步")

        if total == 0:
            _set_task(task_id, status="done", finished_at=db.now(), message="没有可同步的节点")
            return

        client = get_client()
        batch_size = config.SYNC_BATCH_SIZE
        success = rejected = failed = done = 0

        for start in range(0, total, batch_size):
            batch = records[start : start + batch_size]
            doc_list = [
                {"doc_name": r["doc_name"], "type": 101, "web_url": r["url"]}
                for r in batch
            ]
            batch_idx = start // batch_size

            if task["dry_run"]:
                for r in batch:
                    db.execute(
                        "UPDATE sync_records SET status='dry_run', batch_index=? WHERE id=?",
                        (batch_idx, r["record_id"]),
                    )
                done += len(batch)
                success += len(batch)
                _set_task(
                    task_id,
                    success=success,
                    message=f"dry-run：已生成 {done}/{total}",
                )
                continue

            try:
                resp = client.kb_add_docs(task["kb_id"], doc_list, task["kb_name"] or "")
            except WeComError as e:
                for r in batch:
                    db.execute(
                        """UPDATE sync_records SET status='failed', errcode=?, errmsg=?, batch_index=?
                           WHERE id=?""",
                        (e.errcode, e.errmsg, batch_idx, r["record_id"]),
                    )
                failed += len(batch)
                _set_task(task_id, failed=failed, message=f"批次 {batch_idx} 失败: {e.errmsg}")
                continue
            except Exception as e:  # 网络等异常
                for r in batch:
                    db.execute(
                        """UPDATE sync_records SET status='failed', errcode=-1, errmsg=?, batch_index=?
                           WHERE id=?""",
                        (str(e)[:500], batch_idx, r["record_id"]),
                    )
                failed += len(batch)
                _set_task(task_id, failed=failed, message=f"批次 {batch_idx} 异常: {e}")
                continue

            # 解析返回：doc_list 为成功项，rejected_item_list 为被拒项
            ok_items = resp.get("doc_list", [])
            rej_items = resp.get("rejected_item_list", [])
            ok_names = {item.get("doc_name") for item in ok_items}
            # rejected_item_list 与入参按 doc_name 对齐
            rej_by_name = {item.get("doc_name"): item for item in rej_items}

            for r in batch:
                if r["doc_name"] in rej_by_name:
                    item = rej_by_name[r["doc_name"]]
                    db.execute(
                        """UPDATE sync_records SET status='rejected', errcode=?, errmsg=?, batch_index=?
                           WHERE id=?""",
                        (
                            item.get("reject_errcode"),
                            item.get("reject_errmsg"),
                            batch_idx,
                            r["record_id"],
                        ),
                    )
                    rejected += 1
                elif r["doc_name"] in ok_names or not rej_items:
                    kb_docid = None
                    for item in ok_items:
                        if item.get("doc_name") == r["doc_name"]:
                            kb_docid = item.get("docid")
                            break
                    db.execute(
                        """UPDATE sync_records SET status='success', kb_docid=?, batch_index=?
                           WHERE id=?""",
                        (kb_docid, batch_idx, r["record_id"]),
                    )
                    success += 1
                else:
                    db.execute(
                        """UPDATE sync_records SET status='failed', errcode=-2,
                           errmsg='响应中未匹配到该条结果', batch_index=? WHERE id=?""",
                        (batch_idx, r["record_id"]),
                    )
                    failed += 1
                done += 1

            _set_task(
                task_id,
                success=success,
                rejected=rejected,
                failed=failed,
                message=f"进度 {done}/{total}（成功 {success}，拒绝 {rejected}，失败 {failed}）",
            )


        status = "done" if failed == 0 and rejected == 0 else ("partial" if success else "failed")
        _set_task(
            task_id,
            status=status,
            finished_at=db.now(),
            message=f"完成：成功 {success}，拒绝 {rejected}，失败 {failed}，跳过 {skipped}",
        )
    except Exception as e:
        traceback.print_exc()
        _set_task(task_id, status="failed", finished_at=db.now(), message=f"任务异常: {e}")
    finally:
        _running.pop(task_id, None)
