"""Tools for the per-challenge notebook (see backend/memory.py)."""

from __future__ import annotations

from pydantic_ai import RunContext

from backend import memory
from backend.deps import SolverDeps


async def remember(ctx: RunContext[SolverDeps], text: str) -> str:
    """Save a short fact for later rounds of this same challenge.

    Write down what would be expensive to rediscover: the service protocol you
    confirmed, file offsets / struct layouts, a working payload skeleton, or a
    dead end that clearly does not work ("X returns 403 even with admin cookie").
    Do not paste huge outputs; one or two sentences per call.
    """
    if not str(text or "").strip():
        return "Nothing to remember."
    path = memory.note(ctx.deps.challenge_name, "note", text)
    return f"Remembered for this challenge ({path})."


async def recall(ctx: RunContext[SolverDeps]) -> str:
    """Show the notes previous rounds left for this challenge."""
    text = memory.digest(ctx.deps.challenge_name, max_chars=4000)
    return text or "No notes for this challenge yet."
