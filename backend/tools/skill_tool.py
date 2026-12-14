"""Tool for pulling one skill's full text into the conversation on demand."""

from __future__ import annotations

import json
import time
from pathlib import Path

from pydantic_ai import RunContext

from backend import skills
from backend.deps import SolverDeps

_ROUTE_LOG = Path(__file__).resolve().parent.parent.parent / "logs" / "skill-usage.jsonl"


def _record(skill: str, deps: SolverDeps) -> None:
    """Append one usage line so retirement can be driven by data, not vibes."""
    try:
        _ROUTE_LOG.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "skill": skill,
            "challenge": getattr(deps, "challenge_name", ""),
        }
        with _ROUTE_LOG.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:  # telemetry must never break a solve
        pass


async def use_skill(ctx: RunContext[SolverDeps], name: str) -> str:
    """Load the full instructions of one skill from the catalogue.

    The prompt only lists skill names and when they apply. Call this with the
    exact ``name`` (for example ``pwn/format-string``) before writing an exploit
    or a payload; the reply contains the concrete commands, script templates and
    pitfalls for that technique.
    """
    wanted = str(name or "").strip()
    if not wanted:
        return "Give me a skill name, e.g. use_skill('pwn/format-string')."
    folder = skills.resolve_dir(getattr(ctx.deps.settings, "skills_dir", ""))
    text = skills.body(wanted, folder)
    if text is not None:
        _record(wanted, ctx.deps)
        return text
    available = ", ".join(skills.names(folder)) or "(none installed)"
    return f"Unknown skill '{wanted}'. Available: {available}"


async def search_skills(
    ctx: RunContext[SolverDeps], query: str, category: str = "", limit: int = 3
) -> str:
    """Look up skills by what you just saw (banner, header, error text, path).

    Use this after a fingerprint lands in front of you ("Server: Apache OFBiz",
    "/switch_personal_path", "rememberMe=") or when you are stuck and want to
    know whether a technique covering this situation exists. It returns names
    and one-line summaries only; call ``use_skill`` to load the full text.
    """
    wanted = str(query or "").strip()
    if not wanted:
        return "Describe what you observed, e.g. search_skills('OFBiz webtools error page')."
    folder = skills.resolve_dir(getattr(ctx.deps.settings, "skills_dir", ""))
    hits = skills.search(wanted, category=str(category or "").strip().lower(), limit=max(1, min(int(limit or 3), 6)), directory=folder)
    if not hits:
        return f"No skill mentions '{wanted}'. Keep going: a miss here does not mean the path is wrong."
    lines = [f"- {skill.name} — {skills.summarize(skill)}" for skill in hits]
    return "匹配到的技能（用 use_skill 加载全文）:\n" + "\n".join(lines)
