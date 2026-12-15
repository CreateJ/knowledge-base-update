"""smartpage 链接模板与生成。

模板形如：
  https://doc.weixin.qq.com/smartpage/a1_xxx?scode=yyy&p={page_id}
其中 {page_id} 为占位符。也支持把 p= 后的值整体替换。
"""

import re
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

PAGE_ID_PLACEHOLDER = "{page_id}"


def parse_sample_url(sample_url: str) -> str:
    """把一个实际 smartpage 链接转成模板（p= 参数值替换为 {page_id}）。"""
    sample_url = sample_url.strip()
    if not sample_url:
        raise ValueError("sample_url 不能为空")

    parsed = urlparse(sample_url)
    qs = parse_qs(parsed.query, keep_blank_values=True)

    if "p" in qs:
        qs["p"] = [PAGE_ID_PLACEHOLDER]
        # 去掉一次性客户端参数，保留链接稳定打开所需的部分
        for drop in ("version", "platform"):
            qs.pop(drop, None)
        new_query = urlencode(qs, doseq=True).replace(
            "%7Bpage_id%7D", PAGE_ID_PLACEHOLDER
        )
        return urlunparse(parsed._replace(query=new_query))

    # 没有 p= 参数：尝试在路径末尾追加 ?p={page_id}
    sep = "&" if parsed.query else "?"
    return f"{sample_url}{sep}p={PAGE_ID_PLACEHOLDER}"


def render_url(template: str, page_id: str) -> str:
    if PAGE_ID_PLACEHOLDER in template:
        return template.replace(PAGE_ID_PLACEHOLDER, page_id)
    # 兜底：假定模板以 p= 结尾
    return f"{template}{page_id}"


def extract_page_id_from_url(url: str) -> str:
    qs = parse_qs(urlparse(url).query)
    vals = qs.get("p") or qs.get("page_id")
    return vals[0] if vals else ""
