"""专区程序入口：接收企微后台请求 → SDK 调用 → 加密回包。

协议（与官方 demoloadsdk.py 示例一致）：
  request_data = {"input": {"func": "<sdk方法名>", "func_req": {...接口参数...}}}
  response_data = SDK 接口原始返回（JSON 字符串）

依赖官方 SDK 文件 wwspecapisdk.so（与本文件同目录），
以及 pycryptodome、requests。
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
    WWToSpecRetryNotifyException,
    ChatDataSDK,
    spec_open_debug_mode,
    spec_make_internal_error_rsp_data,
    spec_log_info,
    spec_log_error,
    spec_log_debug,
)

# 管理端点口令：用于 /_admin/* 调试管理接口，与企微业务请求隔离
ADMIN_TOKEN = os.environ.get("SPEC_ADMIN_TOKEN", "")

CORP_MODEL_CORP_CALL = 1
CORP_MODEL_WEWORK_CALL = 2

# 允许调用的 SDK 接口（方法名以 wwspecapisdk.so 实际导出为准）
ALLOWED_FUNCS = {
    "knowledge_base_list",
    "knowledge_base_detail",
    "knowledge_base_create",
    "knowledge_base_add_doc",
    "knowledge_base_remove_doc",
    "knowledge_base_modify_name",
    "knowledge_base_delete",
    "sync_msg",
    "echo",
}


def dispatch(sdk, func: str, func_req) -> str:
    """调用 ChatDataSDK 对应方法，返回 JSON 字符串。"""
    if func not in ALLOWED_FUNCS:
        return spec_make_internal_error_rsp_data(f"func not allowed: {func}")
    method = getattr(sdk, func)
    req_json = func_req if isinstance(func_req, str) else json.dumps(func_req)
    return method(req_json)


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        self.req_decode = None
        super().__init__(*args, **kwargs)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def do_GET(self):
        # 健康检查（不验签，方便探活）
        self._json_reply(200, {"status": "ok"})

    def do_POST(self):
        # 管理端点：SDK 调试模式开关（不走企微验签，靠 ADMIN_TOKEN 保护）
        if self.path.startswith("/_admin/"):
            self._handle_admin()
            return

        body = self._read_body()
        headers = list(self.headers.items())
        try:
            self.req_decode = WWToSpecHTTPReqDecoder(headers, body.decode("utf-8", "replace"))
            call_type = self.req_decode.get_call_type()
            spec_log_info(
                f"req call_type={call_type} corpid={self.req_decode.get_corpid()} "
                f"agentid={self.req_decode.get_agentid()} ability={self.req_decode.get_ability_id()}"
            )
            if call_type == CORP_MODEL_CORP_CALL:
                self._corp_call()
            else:
                # 回调类请求（wework_call）暂不需要，回错误包
                self.send_rsp(spec_make_internal_error_rsp_data("unsupported call_type"))
        except WWToSpecRetryNotifyException as e:
            spec_log_error(f"WWToSpecRetryNotifyException {e}")
            self.send_retry_notify_rsp("", e.GetStatus())
        except Exception as e:
            spec_log_error(f"error {e}")
            traceback.print_exc()
            self.send_rsp(spec_make_internal_error_rsp_data(str(e)))

    # ---------- 业务处理 ----------
    def _corp_call(self):
        data = self.req_decode.get_data() or ""
        input_data = json.loads(data) if data else {}

        corpid = self.req_decode.get_corpid()
        agentid = self.req_decode.get_agentid()
        ability_id = self.req_decode.get_ability_id()
        job_info = self.req_decode.get_job_info()

        sdk = ChatDataSDK(corpid, agentid, ability_id, job_info or "")
        sdk.set_req_id(self.req_decode.get_req_id())

        # 两种 request_data 格式都兼容：
        # 1. 官方 demo 格式 {"input": {"func": "<方法>", "func_req": {...}}}
        # 2. 管理端输入协议即接口原始请求体，此时用 ability_id 作为 SDK 方法名
        corp_call_data = input_data.get("input")
        if isinstance(corp_call_data, dict) and corp_call_data.get("func"):
            func = corp_call_data.get("func", "")
            func_req = corp_call_data.get("func_req", {})
        else:
            func = ability_id
            func_req = input_data
        spec_log_info(f"func={func} func_req={json.dumps(func_req, ensure_ascii=False)[:500]}")

        # 异步调用：先回空包，再通过 program_async_job_call_back 上报结果
        is_async = self.req_decode.get_is_async()
        if is_async:
            self.send_rsp("")

        try:
            rsp = dispatch(sdk, func, func_req)
            spec_log_info(f"sdk rsp: {rsp[:1000]}")
        except Exception as e:
            spec_log_error(f"dispatch error: {e}")
            rsp = spec_make_internal_error_rsp_data(str(e))

        if is_async:
            report_sdk = ChatDataSDK(corpid, agentid, ability_id, job_info or "")
            report_sdk.set_req_id(self.req_decode.get_req_id())
            report_sdk.program_async_job_call_back(
                json.dumps({"errcode": 0, "result": rsp})
            )
        else:
            self.send_rsp(rsp)

    # ---------- 回包 ----------
    def send_rsp(self, rsp_data: str):
        rsp = WWToSpecHTTPRspConstructor(rsp_data)
        rsp_header = rsp.get_normal_header()
        rsp_body = rsp.get_encoded_body()
        self.send_response(200)
        for k, v in rsp_header.items():
            self.send_header(k, v)
        self.end_headers()
        if rsp_body is not None:
            self.wfile.write(rsp_body.encode("utf-8"))

    def send_retry_notify_rsp(self, rsp_data: str, status: str = "1"):
        rsp = WWToSpecHTTPRspConstructor(rsp_data)
        rsp_header = rsp.get_retry_notify_header(status)
        rsp_body = rsp.get_encoded_body()
        self.send_response(200)
        for k, v in rsp_header.items():
            self.send_header(k, v)
        self.end_headers()
        if rsp_body is not None:
            self.wfile.write(rsp_body.encode("utf-8"))

    # ---------- 管理端点 ----------
    def _handle_admin(self):
        if not ADMIN_TOKEN or self.headers.get("X-Admin-Token") != ADMIN_TOKEN:
            self._json_reply(403, {"ok": False, "errmsg": "forbidden"})
            return
        try:
            payload = json.loads(self._read_body().decode("utf-8") or "{}")
            if self.path == "/_admin/debug_open":
                ok = spec_open_debug_mode(
                    payload.get("debug_token", ""), payload.get("access_token", "")
                )
                self._json_reply(200, {"ok": bool(ok)})
            elif self.path == "/_admin/call":
                # 调试用：本地直接调 SDK 方法（需先开调试模式）
                func = payload.get("func", "")
                func_req = payload.get("func_req", {})
                corpid = payload.get("corpid") or os.environ.get("SPEC_CORPID", "")
                agentid = payload.get("agentid") or os.environ.get("SPEC_AGENTID", "")
                try:
                    agentid = int(agentid)
                except (TypeError, ValueError):
                    agentid = 0
                ability = payload.get("ability_id") or func
                sdk = ChatDataSDK(corpid, agentid, ability, payload.get("job_info") or "")
                req_json = (
                    func_req if isinstance(func_req, str) else json.dumps(func_req)
                )
                self._json_reply(200, {"ok": True, "rsp": dispatch(sdk, func, req_json)})
            else:
                self._json_reply(200, {"ok": False, "errmsg": "unknown admin api"})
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

    def log_message(self, fmt, *args):
        sys.stderr.write("[zone] " + fmt % args + "\n")


if __name__ == "__main__":
    port = int(os.environ.get("SPEC_PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"zone program listening on :{port}")
    server.serve_forever()
