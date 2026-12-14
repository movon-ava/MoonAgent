"""Per-challenge wall-clock budget shared by the tools and the runner.

The runner wraps ``swarm.run()`` in ``asyncio.wait_for(...)``; that cancels the
solver, but a single ``bash`` call can legitimately ask for a one-hour timeout and
then the solver sits inside it, producing no output for the rest of the budget
(observed on MISC3: a 25-minute brute force that outlived the 30-minute round and
never reported back).

So the runner publishes the deadline here and the ``bash`` tool clamps its own
timeout to whatever is left.  Keeping it module-level avoids threading a new
field through every solver/swarm constructor.

``progress()`` exposes how much of that budget is spent, which the solver uses to
force a hypothesis switch at the halfway mark: a run that spends its whole budget
polishing one dead hypothesis is the most common expensive failure (observed on
TSec ``c-09``: 67 steps, 20 minutes, one JDWP idea).
"""

from __future__ import annotations

import time

_DEADLINE: float = 0.0
_START: float = 0.0
_TOTAL: float = 0.0


def set_budget(seconds: float) -> None:
    """Start a budget of ``seconds`` from now (0 or less clears it)."""
    global _DEADLINE, _START, _TOTAL
    budget = float(seconds)
    if budget > 0:
        _START = time.time()
        _TOTAL = budget
        _DEADLINE = _START + budget
    else:
        _DEADLINE = 0.0
        _START = 0.0
        _TOTAL = 0.0


def clear() -> None:
    set_budget(0.0)


def remaining() -> float | None:
    """Seconds left, or ``None`` when no budget is set."""
    if _DEADLINE <= 0:
        return None
    return max(0.0, _DEADLINE - time.time())


def total() -> float | None:
    """Budget length in seconds, or ``None`` when no budget is set."""
    return _TOTAL or None


def elapsed() -> float | None:
    """Seconds spent since the budget was set."""
    if _START <= 0:
        return None
    return max(0.0, time.time() - _START)


def progress() -> float | None:
    """Fraction of the budget already spent (0..1), or ``None`` without one."""
    if _TOTAL <= 0:
        return None
    return min(1.0, max(0.0, (time.time() - _START) / _TOTAL))
