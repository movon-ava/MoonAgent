"""Stage ledger for multi-flag challenges.

A multi-flag challenge (b-01: 4 flags, b-02: 6, b-03: 4) is a chain, and the
measured failure is that the run either stops after flag one or keeps grinding
the same entry point.  A hand-off therefore needs four *parseable* facts:

    OWNED <ip:port>   what we control now (the pivot)
    CRED  <user:pass@host>
    REACH <cidr>
    NEXT  <ip:port>   where the next flag should be, with the observable test

``OWNED``/``NEXT`` are the two that can be checked mechanically: if the model
cannot name a next target that differs from the one it owns, it has no plan for
the remaining flags and is about to burn the budget in place.

Kept deliberately dumb (regex over the plan text) so a test can assert it and a
model cannot satisfy it by writing prose.
"""

from __future__ import annotations

import re

TARGET = r"[A-Za-z0-9_.\-]+:\d{1,5}"
OWNED_RE = re.compile(rf"\bOWNED\b[^\n]{{0,40}}?({TARGET})", re.I)
NEXT_RE = re.compile(rf"\bNEXT\b[^\n]{{0,40}}?({TARGET})", re.I)
CRED_RE = re.compile(r"\bCRED\b[^\n]{0,80}", re.I)
REACH_RE = re.compile(r"\bREACH\b[^\n]{0,60}", re.I)

HINT = (
    'update_plan(evidence="OWNED <ip:port> 角色 | CRED <user:pass@host> | '
    'REACH <cidr> | NEXT <ip:port> 服务 + 判据 <可观测事实>")'
)


def parse(text: str) -> dict[str, list[str]]:
    """Pull the four ledger fields out of a plan's evidence text."""
    text = text or ""
    return {
        "owned": [m.group(1) for m in OWNED_RE.finditer(text)],
        "next": [m.group(1) for m in NEXT_RE.finditer(text)],
        "cred": [m.group(0).strip() for m in CRED_RE.finditer(text)],
        "reach": [m.group(0).strip() for m in REACH_RE.finditer(text)],
    }


def ready(text: str) -> bool:
    """True when the ledger names a pivot *and* a different next hop."""
    found = parse(text)
    owned = {item.lower() for item in found["owned"]}
    nxt = {item.lower() for item in found["next"]}
    return bool(owned) and bool(nxt - owned)


def next_hop(text: str) -> str:
    """The next target, ignoring anything we already own."""
    found = parse(text)
    owned = {item.lower() for item in found["owned"]}
    for item in found["next"]:
        if item.lower() not in owned:
            return item
    return ""


def handoff(text: str, *, flags_seen: int, total: int) -> str:
    """Note injected into the next round: start from the recorded next hop.

    Written to memory, because a nudge that only lives in the conversation is
    gone after the context rebuild that starts every round.
    """
    if total <= 1 or flags_seen >= total:
        return ""
    hop = next_hop(text)
    if not hop:
        return (
            f"[多阶段 · 交接] 已拿 {flags_seen}/{total} 个 flag，但账本里没有 NEXT。"
            "下一轮先写 OWNED / CRED / REACH / NEXT 四项再动手；不要再深挖当前入口。"
        )
    return (
        f"[多阶段 · 交接] 已拿 {flags_seen}/{total} 个 flag。上一轮记录的下一跳是 {hop}："
        f"这一轮第一个动作就应该是 `curl -i -m 10 http://{hop}/`（或对应的协议），"
        "确认可达、识别服务、再决定打哪个接口。不要从头再扫一遍入口。"
    )
