"""企微服务端 API 客户端：access_token 管理 + 知识集接口。"""

import threading
import time

import requests

from . import config


class WeComError(Exception):
    def __init__(self, errcode: int, errmsg: str):
        super().__init__(f"[{errcode}] {errmsg}")
        self.errcode = errcode
        self.errmsg = errmsg


import json


class WxClient:
    def __init__(self):
        self._token = ""
        self._token_expire_at = 0.0
        self._lock = threading.Lock()
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})

    # ---------- access_token ----------
    def get_token(self, force_refresh: bool = False) -> str:
        with self._lock:
            if not force_refresh and self._token and time.time() < self._token_expire_at:
                return self._token
            resp = self.session.get(
                f"{config.WECHAT_API_BASE}/cgi-bin/gettoken",
                params={"corpid": config.CORPID, "corpsecret": config.CORPSECRET},
                timeout=15,
            )
            data = resp.json()
            if data.get("errcode") != 0:
                raise WeComError(data.get("errcode", -1), data.get("errmsg", "gettoken failed"))
            self._token = data["access_token"]
            # 提前 5 分钟过期
            self._token_expire_at = time.time() + int(data.get("expires_in", 7200)) - 300
            return self._token

    # ---------- 通用 POST ----------
    def post(self, base: str, path: str, payload: dict, retry: bool = True) -> dict:
        token = self.get_token()
        url = f"{base}{path}?access_token={token}"
        resp = self.session.post(url, json=payload, timeout=30)
        try:
            data = resp.json()
        except ValueError:
            raise WeComError(-1, f"non-json response: {resp.text[:200]}")

        errcode = data.get("errcode", 0)
        # token 过期常见错误码：40014 / 42001 / 40001
        if errcode in (40014, 42001, 40001) and retry:
            self.get_token(force_refresh=True)
            return self.post(base, path, payload, retry=False)
        if errcode != 0:
            raise WeComError(errcode, data.get("errmsg", ""))
        return data

    # ---------- 应用调用专区程序 ----------
    def call_program(self, api: str, body: dict) -> dict:
        """通过 sync_call_program 调用专区程序，专区程序内再调对应 SDK 接口。

        api 为 SDK 接口名（如 knowledge_base_add_doc），body 为接口请求体。
        返回专区程序 response_data 中的 {"errcode":0,"data":{...}} 结构，
        本方法解包后直接返回 data 部分（即 SDK 的原始返回）。
        """
        if not config.KB_PROGRAM_ID or not config.KB_ABILITY_ID:
            raise WeComError(-1, "未配置 KB_PROGRAM_ID / KB_ABILITY_ID")
        # 官方协议：request_data = {"input": {"func": <sdk方法>, "func_req": <接口参数>}}
        request_data = json.dumps(
            {"input": {"func": api, "func_req": body}}, ensure_ascii=False
        )
        payload = {
            "program_id": config.KB_PROGRAM_ID,
            "ability_id": config.KB_ABILITY_ID,
            "request_data": request_data,
        }
        data = self.post(
            config.WECHAT_API_BASE,
            "/cgi-bin/chatdata/sync_call_program",
            payload,
        )
        response_data = data.get("response_data", "")
        try:
            inner = json.loads(response_data) if response_data else {}
        except ValueError:
            raise WeComError(-1, f"response_data 非 JSON: {response_data[:200]}")
        # 输出协议即 SDK 接口的原始返回 {"errcode","errmsg","doc_list",...}
        if isinstance(inner, dict) and inner.get("errcode") not in (0, None):
            raise WeComError(inner.get("errcode", -1), inner.get("errmsg", "zone program error"))
        return inner

    # ---------- 知识集（经专区程序） ----------
    # api 名称为专区 SDK 的实际方法名（见 wwspecapisdk.so 导出）
    def kb_list(self) -> list[dict]:
        data = self.call_program("knowledge_base_list", {})
        return data.get("kb_info_list", data.get("list", []))

    def kb_detail(self, kb_id: str) -> dict:
        return self.call_program("knowledge_base_detail", {"kb_id": kb_id})

    def kb_add_docs(self, kb_id: str, doc_list: list[dict], kb_name: str = "") -> dict:
        """doc_list 每项: {doc_name, type:101, web_url} 或 {doc_name, online_docid}"""
        body = {
            "kb_name": kb_name or kb_id,
            "kb_id": kb_id,
            "doc_list": doc_list,
        }
        return self.call_program("knowledge_base_add_doc", body)

    def kb_remove_docs(self, kb_id: str, doc_id_list: list[int]) -> dict:
        return self.call_program(
            "knowledge_base_remove_doc",
            {"kb_id": kb_id, "doc_id_list": doc_id_list},
        )

    # ---------- 专区调试模式 ----------
    def debug_open(self, program_id: str, debug_token: str) -> dict:
        return self.post(
            config.WECHAT_API_BASE,
            "/cgi-bin/chatdata/open_debug_mode",
            {"program_id": program_id, "debug_token": debug_token},
        )

    def debug_close(self, program_id: str) -> dict:
        return self.post(
            config.WECHAT_API_BASE,
            "/cgi-bin/chatdata/close_debug_mode",
            {"program_id": program_id},
        )

    def debug_status(self, program_id: str) -> dict:
        return self.post(
            config.WECHAT_API_BASE,
            "/cgi-bin/chatdata/check_debug_mode",
            {"program_id": program_id},
        )


_client: WxClient | None = None
_client_lock = threading.Lock()


def get_client() -> WxClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = WxClient()
        return _client
