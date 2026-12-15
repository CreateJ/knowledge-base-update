"""smartpage 链接模板与生成。

模板形如：
  https://doc.weixin.qq.com/smartpage/a1_xxx?scode=yyy&p={page_id}
其中 {page_id} 为占位符。也支持把 p= 后的值整体替换。
"""

import re
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

PAGE_ID_PLACEHOLDER = "{page_id}"


def normalize_url_template(url: str) -> str:
    """把任意 smartpage 链接（含真实 p 值或 {page_id} 占位符）归一化为模板。

    - 去掉 version / platform 等一次性参数
    - 删除所有 p / page_id 参数，最后统一追加一个 p={page_id}
    """
    url = url.strip()
    if not url:
        raise ValueError("url 不能为空")

    parsed = urlparse(url)
    qs = parse_qs(parsed.query, keep_blank_values=True)
    for drop in ("version", "platform", "p", "page_id", "P"):
        qs.pop(drop, None)
    items = [(k, v) for k, vs in qs.items() for v in vs]
    items.append(("p", PAGE_ID_PLACEHOLDER))
    new_query = urlencode(items).replace("%7Bpage_id%7D", PAGE_ID_PLACEHOLDER)
    return urlunparse(parsed._replace(query=new_query))


def parse_sample_url(sample_url: str) -> str:
    """把一个实际 smartpage 链接转成模板（p= 参数值替换为 {page_id}）。"""
    return normalize_url_template(sample_url)


def render_url(template: str, page_id: str) -> str:
    if PAGE_ID_PLACEHOLDER in template:
        return template.replace(PAGE_ID_PLACEHOLDER, page_id)
    # 兜底：假定模板以 p= 结尾
    return f"{template}{page_id}"


def extract_page_id_from_url(url: str) -> str:
    qs = parse_qs(urlparse(url).query)
    vals = qs.get("p") or qs.get("page_id")
    return vals[0] if vals else ""
