"""专区程序入口：接收企微后台请求 → SDK 调用 → 加密回包。

依赖官方 SDK 文件 wwspecapisdk.so（与本文件同目录），
以及 pycryptodome（SDK 依赖）。
"""

import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from wwspecapisdk import (  # noqa: E402
    WWToSpecHTTPReqDecoder,
    WWToSpecHTTPRspConstructor,
    ChatDataSDK,
    spec_open_debug_mode,
)

# 管理端点口令：用于 /_admin/* 调试管理接口，与企微业务请求隔离
ADMIN_TOKEN = os.environ.get("SPEC_ADMIN_TOKEN", "")

# 专区程序运行所需的企业/应用上下文。
# corpid/agentid 也可以从每次请求的 decoder 中获取（get_corpid/get_agentid），
# 这里用环境变量做兜底。
CORPID = os.environ.get("SPEC_CORPID", "")
AGENTID = int(os.environ.get("SPEC_AGENTID", "0"))

# 允许调用的 SDK 接口白名单（方法名以 wwspecapisdk.so 实际导出为准）
ALLOWED_APIS = {
    "knowledge_base_list",
    "knowledge_base_detail",
    "knowledge_base_create",
    "knowledge_base_add_doc",
    "knowledge_base_remove_doc",
    "knowledge_base_modify_name",
    "knowledge_base_delete",
}


def dispatch(api: str, body: dict, corpid: str, agentid: int, ability_id: str, job_info: str):
    """调用 ChatDataSDK 对应接口，返回 (http_code, response_dict)。"""
    if api not in ALLOWED_APIS:
        return 400, {"errcode": -1, "errmsg": f"api not allowed: {api}"}
    sdk = ChatDataSDK(corpid or CORPID, agentid or AGENTID, ability_id, job_info or "")
    method = getattr(sdk, api)
    req_json = json.dumps(body if body is not None else {}, ensure_ascii=False)
    raw = method(req_json)  # 返回 JSON 字符串；失败抛异常
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        data = {"raw": raw}
    return 200, {"errcode": 0, "data": data}


class Handler(BaseHTTPRequestHandler):
    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def do_GET(self):
        # 健康检查（不验签，方便探活）
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def do_POST(self):
        # 管理端点：SDK 调试模式开关（不走企微验签，靠 ADMIN_TOKEN 保护）
        if self.path.startswith("/_admin/"):
            self._handle_admin()
            return
        body = self._read_body()
        # headers 需要 list[tuple] 格式
        headers = list(self.headers.items())

        decoder = None
        try:
            decoder = WWToSpecHTTPReqDecoder(headers, body.decode("utf-8", "replace"))
        except Exception:
            # 验签/解密失败：用异常 header 回包
            try:
                err_rsp = WWToSpecHTTPRspConstructor("")
                hdrs = err_rsp.get_exception_header()
                self._reply(hdrs, err_rsp.get_encoded_body())
            except Exception:
                self.send_response(400)
                self.end_headers()
            return

        try:
            request_data = decoder.get_data() or ""
            payload = json.loads(request_data) if request_data else {}
            # 输入协议为 {"input": {...}}，兼容裸 payload
            if isinstance(payload, dict) and "input" in payload:
                payload = payload["input"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            # ability_id 即 SDK 接口名（如 knowledge_base_add_doc）时直接用作 api
            api = payload.get("api") or decoder.get_ability_id() or ""
            # 输入协议即接口原始请求体：整个 payload 就是 body；
            # 兼容 {"body": {...}} / {"params": {...}} 包装
            if "body" in payload or "params" in payload:
                req_body = payload.get("body", payload.get("params", {}))
            else:
                req_body = payload

            corpid = decoder.get_corpid() or CORPID
            agentid = decoder.get_agentid() or AGENTID
            ability_id = decoder.get_ability_id()
            job_info = decoder.get_job_info() or ""

            code, result = dispatch(api, req_body, corpid, agentid, ability_id, job_info)
            # 输出协议即 SDK 接口原始返回，直接透传
            rsp_data = json.dumps(result, ensure_ascii=False)
            rsp = WWToSpecHTTPRspConstructor(rsp_data)
            self._reply(rsp.get_normal_header(), rsp.get_encoded_body(), code)
        except Exception:
            traceback.print_exc()
            try:
                rsp = WWToSpecHTTPRspConstructor("")
                self._reply(rsp.get_exception_header(), rsp.get_encoded_body(), 500)
            except Exception:
                self.send_response(500)
                self.end_headers()

    def _handle_admin(self):
        if not ADMIN_TOKEN or self.headers.get("X-Admin-Token") != ADMIN_TOKEN:
            self.send_response(403)
            self.end_headers()
            return
        body = self._read_body()
        try:
            payload = json.loads(body.decode("utf-8") or "{}")
        except ValueError:
            payload = {}
        try:
            if self.path == "/_admin/debug_open":
                ok = spec_open_debug_mode(payload.get("debug_token", ""), payload.get("access_token", ""))
                result = {"ok": bool(ok)}
            else:
                result = {"ok": False, "errmsg": "unknown admin api"}
            self._json_reply(200, result)
        except Exception as e:
            traceback.print_exc()
            self._json_reply(500, {"ok": False, "errmsg": str(e)})

    def _json_reply(self, code: int, obj: dict):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _reply(self, headers: dict, encoded_body: str, code: int = 200):
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(encoded_body.encode("utf-8"))))
        self.end_headers()
        self.wfile.write(encoded_body.encode("utf-8"))

    def log_message(self, fmt, *args):
        sys.stderr.write("[zone] " + fmt % args + "\n")


if __name__ == "__main__":
    port = int(os.environ.get("SPEC_PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"zone program listening on :{port}")
    server.serve_forever()
