"""``use_chain`` tool: load one accumulated solving chain in full."""

from __future__ import annotations

from pydantic_ai import RunContext

from backend import chains
from backend.deps import SolverDeps

__all__ = ["use_chain"]


async def use_chain(ctx: RunContext[SolverDeps], name: str) -> str:
    """展开一条解题链的完整阶段、判据与失败分支。

    ``name`` 必须来自提示词里的链列表（例如 ``re/upx-garble-go``）。
    """
    wanted = (name or "").strip()
    if not wanted:
        return "Provide a chain name, e.g. use_chain('re/upx-garble-go')."
    settings = getattr(getattr(ctx, "deps", None), "settings", None)
    directory = chains.resolve_dir(getattr(settings, "chains_dir", "") if settings else "")
    text = chains.body(wanted, directory=directory)
    if text is not None:
        return text
    from backend import skills

    skill = skills.body(
        wanted,
        skills.resolve_dir(getattr(settings, "skills_dir", "") if settings else ""),
    )
    if skill is not None:
        return f"（`{wanted}` 是技能不是链；下次请用 use_skill。先把内容给你）\n\n" + skill
    available = ", ".join(chains.names(directory)) or "(no chains yet)"
    return f"Unknown chain '{wanted}'. Available chains: {available}"
