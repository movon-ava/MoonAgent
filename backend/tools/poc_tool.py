"""``search_pocs`` — look up known exploits for a product/version we just found."""

from __future__ import annotations

from pydantic_ai import RunContext

from backend import pocs
from backend.deps import SolverDeps


async def search_pocs(ctx: RunContext[SolverDeps], query: str, limit: int = 4) -> str:
    """查离线漏洞库：已知产品/CVE 的指纹、影响版本与 payload。

    什么时候用：一旦指纹到一个**具体产品或中间件**（含版本号更好），先查这里，
    再决定是照 POC 打、还是判定为自定义服务回到黑盒流程。
    也适用于：只知道 CVE 编号、只知道报错里的组件名、拿到一个可疑的 Server 头。

    Args:
        query: 产品名 / 版本 / CVE / 一段 banner，例如 "ofbiz 18.12"、"CVE-2025-3248"、
            "泛微 e-office"、"Apache 2.4.49"。
        limit: 返回条数，1–6，默认 4。
    """
    text = (query or "").strip()
    if not text:
        return "search_pocs 需要一个查询词（产品名 / 版本 / CVE / banner）。"
    try:
        count = max(1, min(6, int(limit)))
    except (TypeError, ValueError):
        count = 4
    hits = pocs.search_text(text, limit=count)
    return hits
