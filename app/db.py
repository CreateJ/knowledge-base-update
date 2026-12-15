import sqlite3
import threading
import time
from contextlib import contextmanager

from . import config

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS link_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    doc_key TEXT,
    url_template TEXT NOT NULL,
    sample_url TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS trees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    node_count INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tree_id INTEGER NOT NULL REFERENCES trees(id) ON DELETE CASCADE,
    node_key TEXT NOT NULL,
    title TEXT,
    node_path TEXT,
    page_id TEXT,
    node_type TEXT,
    sort_order INTEGER DEFAULT 0,
    depth INTEGER DEFAULT 0,
    has_url INTEGER DEFAULT 0,
    own_url TEXT,
    UNIQUE(tree_id, node_key)
);
CREATE INDEX IF NOT EXISTS idx_nodes_tree ON nodes(tree_id);

CREATE TABLE IF NOT EXISTS sync_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tree_id INTEGER NOT NULL REFERENCES trees(id),
    template_id INTEGER NOT NULL REFERENCES link_templates(id),
    kb_id TEXT NOT NULL,
    kb_name TEXT,
    dry_run INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    total INTEGER NOT NULL DEFAULT 0,
    success INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    created_at REAL NOT NULL,
    finished_at REAL
);

CREATE TABLE IF NOT EXISTS sync_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES sync_tasks(id) ON DELETE CASCADE,
    node_id INTEGER,
    doc_name TEXT,
    web_url TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    errcode INTEGER,
    errmsg TEXT,
    kb_docid INTEGER,
    batch_index INTEGER
);
CREATE INDEX IF NOT EXISTS idx_records_task ON sync_records(task_id);
"""


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(str(config.DB_PATH), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        _local.conn = conn
    return conn


def init_db():
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.commit()


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    cur = get_conn().execute(sql, params)
    return cur.fetchall()


def query_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    return get_conn().execute(sql, params).fetchone()


def execute(sql: str, params: tuple = ()) -> sqlite3.Cursor:
    cur = get_conn().execute(sql, params)
    get_conn().commit()
    return cur


def now() -> float:
    return time.time()
