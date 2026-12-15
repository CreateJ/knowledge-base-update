import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _get(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


CORPID = _get("CORPID")
CORPSECRET = _get("CORPSECRET")
WECHAT_API_BASE = _get("WECHAT_API_BASE", "https://qyapi.weixin.qq.com").rstrip("/")

# ===== 知识集（数据与智能专区）=====
# 知识集接口必须通过「专区程序」调用：应用 -> sync_call_program -> 专区程序 -> SDK。
# program_id / ability_id 在管理端创建专区程序/能力后获得。
KB_PROGRAM_ID = _get("KB_PROGRAM_ID")
KB_ABILITY_ID = _get("KB_ABILITY_ID")
KB_CALL_ASYNC = _get("KB_CALL_ASYNC", "0") == "1"

# 专区程序部署地址（调试模式下企微转发请求到这里）及管理口令
ZONE_PROGRAM_URL = _get("ZONE_PROGRAM_URL", "").rstrip("/")
ZONE_ADMIN_TOKEN = _get("ZONE_ADMIN_TOKEN", "")

SYNC_BATCH_SIZE = int(_get("SYNC_BATCH_SIZE", "200"))
KB_DRY_RUN = _get("KB_DRY_RUN", "0") == "1"

HOST = _get("HOST", "0.0.0.0")
PORT = int(_get("PORT", "8000"))

DB_PATH = BASE_DIR / "kb_sync.db"
STATIC_DIR = BASE_DIR / "static"
