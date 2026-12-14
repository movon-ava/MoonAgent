"""Per-run instrumentation: plan state and action novelty.

Added after a review of 461 traces showed we were flying blind: `loop_break`
fired 0 times and `stalled` 8 times, so every claim about "the agent is stuck"
was anecdote. These metrics change nothing on their own — they only make the
dynamics measurable (T0 of the merged plan).
"""

from __future__ import annotations

import re
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Any

WINDOW = 12

# Strip a leading `cd <dir>` (and any shell redirects on it) so the step is
# fingerprinted by the command that does the work. The old pattern required the
# separator right after the path, so `cd /challenge/workspace 2>/dev/null; ...`
# never matched: every step in a workspace started with `bash:cd ...`, which made
# distinct approaches look like one repeated action and deflated fresh_ratio.
_CD = re.compile(r"^\s*cd\s+\S+(?:\s+(?:\d?>>?|2>&1)\S*)*\s*(?:&&|;)\s*")
# Pure navigation says nothing about the approach: counting `cd` / `ls` as a new
# action would make every loop look productive.
_NAV = frozenset({"cd", "ls", "pwd", "echo", "cat", "clear", "whoami"})


def action_key(tool: str, args: dict[str, Any] | Any) -> str:
    """Fingerprint of what the step *tried to do*, not how it was spelled."""
    if not isinstance(args, dict):
        return tool
    if tool == "bash":
        text = str(args.get("command") or "").strip()
        while True:
            stripped = _CD.sub("", text)
            if stripped == text:
                break
            text = stripped
        for sep in ("&&", "||", ";", "|"):
            if sep in text:
                text = text.split(sep, 1)[0]
        words = text.split()
        if words and words[0] in _NAV and len(words) < 3:
            return f"{tool}:nav"
        return f"{tool}:{' '.join(words[:2])}" if words else f"{tool}:empty"
    return tool


@dataclass
class RunMetrics:
    """Rolling novelty window + plan snapshot (shadow mode: observation only)."""

    window: int = WINDOW
    _actions: deque[str] = field(default_factory=deque, repr=False)
    _all: Counter[str] = field(default_factory=Counter, repr=False)

    def observe(self, tool: str, args: dict[str, Any] | Any) -> str:
        key = action_key(tool, args)
        self._actions.append(key)
        while len(self._actions) > self.window:
            self._actions.popleft()
        self._all[key] += 1
        return key

    def fresh_ratio(self) -> float:
        """Share of the recent window that was a *new* action for this run."""
        if not self._actions:
            return 0.0
        fresh = 0
        seen: set[str] = set()
        for key in self._actions:
            if key not in seen:
                fresh += 1
                seen.add(key)
        return fresh / len(self._actions)

    def repeat_max(self) -> int:
        return max(self._all.values()) if self._all else 0

    def plan_state(self, plan: Any) -> dict[str, Any]:
        if plan is None:
            return {"has_plan": False, "hypothesis": 0, "ruled_out": 0, "evidence": 0, "todos": 0}
        return {
            "has_plan": not plan.is_empty(),
            "hypothesis": 1 if getattr(plan, "hypothesis", "") else 0,
            "ruled_out": len(getattr(plan, "ruled_out", []) or []),
            "evidence": len(getattr(plan, "evidence", []) or []),
            "todos": len(getattr(plan, "todos", []) or []),
        }

    def snapshot(self, plan: Any, *, step: int) -> dict[str, Any]:
        return {
            "step": step,
            "fresh_ratio": round(self.fresh_ratio(), 3),
            "repeat_max": self.repeat_max(),
            "distinct": len(self._all),
            **self.plan_state(plan),
        }
