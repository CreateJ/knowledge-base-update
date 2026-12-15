"""把企微知识库目录树 JSON 解析成扁平节点列表。

支持的输入形态：
1. 嵌套树：{"title": "...", "children": [...]}（children/items/nodes/sub_items 均可）
2. 扁平列表：[{"id": "...", "parent_id": "...", "title": "...", "sort": 1}, ...]
3. 路径式：[{"path": "a/b/c", "page_id": "..."}, ...]
"""

import hashlib
import json
import re
from dataclasses import dataclass, field

TITLE_KEYS = ("title", "name", "text", "label", "doc_name")
CHILD_KEYS = ("children", "items", "nodes", "sub_items", "childList", "list")
ID_KEYS = ("id", "node_id", "key", "doc_id", "page_id", "p", "block_id")
TYPE_KEYS = ("type", "node_type", "kind", "doc_type")
PAGE_ID_KEYS = ("page_id", "p", "pageId", "id")
URL_KEYS = ("url", "web_url", "link", "href")
PATH_KEYS = ("path", "full_path")


@dataclass
class Node:
    node_key: str
    title: str = ""
    node_path: str = ""
    page_id: str = ""
    node_type: str = ""
    sort_order: int = 0
    depth: int = 0
    url: str = ""
    raw: dict = field(default_factory=dict)


def _pick(d: dict, keys) -> str:
    for k in keys:
        v = d.get(k)
        if v is not None and str(v) != "":
            return str(v)
    # 企微智能文档块结构：props.title.text
    props = d.get("props")
    if isinstance(props, dict):
        title = props.get("title")
        if isinstance(title, dict) and title.get("text"):
            return str(title["text"])
        if isinstance(title, str) and title:
            return title
    return ""


def _children_of(d: dict):
    for k in CHILD_KEYS:
        v = d.get(k)
        if isinstance(v, list):
            return v
    return None


def _node_key(d: dict, path: str) -> str:
    for k in ("page_id", "p", "id", "node_id", "key", "doc_id"):
        v = d.get(k)
        if v:
            return f"{k}:{v}"
    digest = hashlib.md5(path.encode("utf-8")).hexdigest()[:12]
    return f"path:{digest}"


def _walk_nested(obj, path_parts, depth, sort_counter, out):
    """递归遍历嵌套树。"""
    if isinstance(obj, list):
        for i, item in enumerate(obj):
            _walk_nested(item, path_parts, depth, sort_counter, out)
        return
    if not isinstance(obj, dict):
        return

    title = _pick(obj, TITLE_KEYS)
    node_path = "/".join(path_parts + ([title] if title else []))
    children = _children_of(obj)

    # 叶子节点（无 children）或显式带 page_id/url 的节点才算一个可同步节点；
    # 纯目录节点也保留（标题层级信息），但前端可标记。
    node = Node(
        node_key=_node_key(obj, node_path),
        title=title,
        node_path=node_path,
        page_id=_pick(obj, PAGE_ID_KEYS),
        node_type=_pick(obj, TYPE_KEYS),
        sort_order=sort_counter[0],
        depth=depth,
        url=_pick(obj, URL_KEYS),
        raw=obj,
    )
    sort_counter[0] += 1
    out.append(node)

    if children:
        _walk_nested(children, path_parts + ([title] if title else []), depth + 1, sort_counter, out)


def _parse_flat_list(items: list) -> list[Node]:
    """扁平列表：通过 parent_id 还原层级。"""
    by_id = {}
    nodes = []
    for i, d in enumerate(items):
        if not isinstance(d, dict):
            continue
        nid = _pick(d, ("id", "node_id", "key")) or f"__idx{i}"
        title = _pick(d, TITLE_KEYS)
        node = Node(
            node_key=f"id:{nid}",
            title=title,
            node_path=_pick(d, PATH_KEYS),
            page_id=_pick(d, PAGE_ID_KEYS),
            node_type=_pick(d, TYPE_KEYS),
            sort_order=int(d.get("sort", i) or i),
            depth=0,
            url=_pick(d, URL_KEYS),
            raw=d,
        )
        node.raw["_nid"] = nid
        node.raw["_parent"] = _pick(d, ("parent_id", "parent", "pid"))
        by_id[nid] = node
        nodes.append(node)

    # 计算 depth 与 path
    def depth_of(n: Node) -> int:
        pid = n.raw.get("_parent")
        if not pid or pid not in by_id:
            return 0
        return depth_of(by_id[pid]) + 1

    for n in nodes:
        n.depth = depth_of(n)
        if not n.node_path:
            parts = []
            cur = n
            seen = set()
            while cur and cur.raw.get("_nid") not in seen:
                seen.add(cur.raw.get("_nid"))
                if cur.title:
                    parts.append(cur.title)
                pid = cur.raw.get("_parent")
                cur = by_id.get(pid) if pid else None
            n.node_path = "/".join(reversed(parts))
    nodes.sort(key=lambda n: (n.depth, n.sort_order))
    return nodes


def _looks_like_flat_list(items: list) -> bool:
    if not items or not all(isinstance(x, dict) for x in items):
        return False
    keys = set()
    for x in items[:20]:
        keys.update(x.keys())
    return bool(keys & {"parent_id", "parent", "pid"})


def parse_tree(data) -> list[Node]:
    """解析原始 JSON（dict 或 list），返回扁平 Node 列表。"""
    if isinstance(data, str):
        data = json.loads(data)

    if isinstance(data, dict):
        # 常见包装：{"tree": [...]} / {"data": [...]} / {"root": {...}}
        # 注意：自身带 title/name 的 dict 是根节点，不能按包装解包
        has_title = any(data.get(k) for k in TITLE_KEYS)
        if not has_title:
            for wrap in ("tree", "data", "root", "result", "children", "list"):
                if wrap in data and isinstance(data[wrap], (list, dict)):
                    data = data[wrap]
                    break

    if isinstance(data, list):
        if _looks_like_flat_list(data):
            return _parse_flat_list(data)
        out: list[Node] = []
        _walk_nested(data, [], 0, [0], out)
        return out

    if isinstance(data, dict):
        out = []
        _walk_nested(data, [], 0, [0], out)
        return out

    raise ValueError("无法识别的树数据格式")


def sanitize_filename(title: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", title or "untitled")[:80]
