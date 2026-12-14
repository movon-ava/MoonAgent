"""A solver's working plan: one live hypothesis, dead ends, evidence, todos.

Why this exists
---------------
Loop handling used to delete the transcript (`Solver._rollback_history`). That
removed the *evidence* that explained why the path was dead, so the next turn
re-derived the same wrong idea and re-ran the same command. A plan is the cheap
alternative: a few hundred characters saying what is being tested, what is
already dead, and what to do next — small enough to re-render into every tool
result, and it survives context compaction.

Everything is capped so a chatty model cannot turn the plan into a transcript.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_HYPOTHESIS = 400
MAX_RULED_OUT = 12
MAX_EVIDENCE = 8
MAX_TODOS = 7
MAX_ITEM = 200
MAX_RENDER = 1400

_DEDUPE_CHARS = 110
_WS = re.compile(r"\s+")
_TODO_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\[(?P<mark>[ xX✓])\]\s*)?(?P<body>.+?)\s*$")


def clean(text: str, limit: int = MAX_ITEM) -> str:
    """One plan item, one line: collapse whitespace and cap the length."""
    flat = _WS.sub(" ", str(text or "")).strip()
    return flat[:limit]


def _key(text: str) -> str:
    """Dedupe key: enough of the item that a paraphrase still matches."""
    return clean(text, _DEDUPE_CHARS).casefold()


def split_items(raw: str | None) -> list[str]:
    """Split multi-line tool input into items (newlines or ';' separators)."""
    if not raw:
        return []
    parts = re.split(r"[\n;]+", raw)
    return [clean(p) for p in parts if clean(p)]


@dataclass
class Plan:
    """Mutable per-solver plan. Never grows past the caps above."""

    hypothesis: str = ""
    ruled_out: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    todos: list[str] = field(default_factory=list)
    revisions: int = 0

    # ---------------------------------------------------------------- updates

    def set_hypothesis(self, text: str) -> bool:
        value = clean(text, MAX_HYPOTHESIS)
        if not value or value == self.hypothesis:
            return False
        self.hypothesis = value
        self.revisions += 1
        return True

    def note_ruled_out(self, item: str) -> bool:
        """Append a dead end; returns False when it was already recorded."""
        value = clean(item)
        if not value:
            return False
        key = _key(value)
        if any(_key(existing) == key for existing in self.ruled_out):
            return False
        self.ruled_out.append(value)
        del self.ruled_out[:-MAX_RULED_OUT]
        self.revisions += 1
        return True

    def note_evidence(self, item: str) -> bool:
        value = clean(item)
        if not value:
            return False
        key = _key(value)
        if any(_key(existing) == key for existing in self.evidence):
            return False
        self.evidence.append(value)
        del self.evidence[:-MAX_EVIDENCE]
        self.revisions += 1
        return True

    def set_todos(self, raw: str) -> bool:
        """Replace the checklist; lines starting with '[x]' count as done."""
        items: list[str] = []
        for line in (raw or "").splitlines():
            match = _TODO_RE.match(line)
            if not match:
                continue
            body = clean(match.group("body"))
            if not body:
                continue
            mark = match.group("mark") or " "
            done = mark.lower() in {"x", "✓"}
            items.append(f"[{'x' if done else ' '}] {body}")
        if not items:
            return False
        items = items[:MAX_TODOS]
        if items == self.todos:
            return False
        self.todos = items
        self.revisions += 1
        return True

    def mark_todo_done(self, needle: str) -> bool:
        """Flip a matching todo to done (used when the model forgets to)."""
        key = _key(needle)
        if not key:
            return False
        for i, todo in enumerate(self.todos):
            body = todo[4:] if todo[:4] in ("[x] ", "[ ] ") else todo
            body_key = _key(body)
            if body_key and (key in body_key or body_key in key) and todo.startswith("[ ]"):
                self.todos[i] = "[x] " + body
                return True
        return False

    # ----------------------------------------------------------------- views

    def is_empty(self) -> bool:
        return not (self.hypothesis or self.ruled_out or self.evidence or self.todos)

    def evidence_text(self) -> str:
        """Raw evidence lines, for parsers that need OWNED/NEXT (see stage.py)."""
        return "\n".join(self.evidence)

    def ledger_text(self) -> str:
        """Every text field, for the stage ledger.

        The 2026-11-17 traces show the model often writes ``OWNED``/``NEXT`` in
        the hypothesis or in a todo and leaves ``evidence`` empty -- punishing it
        for *where* it wrote the fact would be a false positive. The gate only
        cares that the fact exists somewhere in the plan.
        """
        parts = [self.hypothesis, *self.ruled_out, *self.evidence, *self.todos]
        return "\n".join(part for part in parts if part)

    def render(self) -> str:
        """Compact block for tool results. Pads nothing, caps everything."""
        lines = ["【PLAN · update_plan】"]
        if self.hypothesis:
            lines.append(f"HYPOTHESIS: {self.hypothesis}")
        if self.ruled_out:
            shown = self.ruled_out[-8:]
            head = f"RULED OUT ({len(self.ruled_out)}, 别重试): "
            lines.append(head + " | ".join(clean(x, 120) for x in shown))
        if self.evidence:
            lines.append("EVIDENCE: " + " | ".join(clean(x, 140) for x in self.evidence[-6:]))
        if self.todos:
            lines.append("TODO:")
            lines.extend(f"  {todo}" for todo in self.todos)
        if len(lines) == 1:
            return ""
        text = "\n".join(lines)
        if len(text) > MAX_RENDER:
            text = text[: MAX_RENDER - 20] + "\n…[plan truncated]"
        return text

    def digest(self, limit: int = 600) -> str:
        """One-line summary for findings/memory (survives the solver)."""
        bits: list[str] = []
        if self.hypothesis:
            bits.append(f"假设: {self.hypothesis}")
        if self.ruled_out:
            bits.append("已排除: " + "; ".join(clean(x, 80) for x in self.ruled_out[-6:]))
        return clean("；".join(bits), limit)

    # ------------------------------------------------------- on-disk state

    def to_dict(self) -> dict[str, object]:
        """Serialisable snapshot: the plan survives compaction and restarts."""
        return {
            "hypothesis": self.hypothesis,
            "ruled_out": list(self.ruled_out),
            "evidence": list(self.evidence),
            "todos": list(self.todos),
            "revisions": self.revisions,
        }

    def load_dict(self, data: object) -> bool:
        """Restore a snapshot. Returns False when ``data`` is not a plan."""
        if not isinstance(data, dict):
            return False
        before = self.revisions
        hypothesis = clean(str(data.get("hypothesis") or ""), MAX_HYPOTHESIS)
        if hypothesis:
            self.hypothesis = hypothesis
        for bucket, cap in (
            ("ruled_out", MAX_RULED_OUT),
            ("evidence", MAX_EVIDENCE),
            ("todos", MAX_TODOS),
        ):
            raw = data.get(bucket) or []
            if not isinstance(raw, list):
                continue
            values = [clean(str(item)) for item in raw[:cap]]
            setattr(self, bucket, [value for value in values if value])
        revisions = data.get("revisions")
        if isinstance(revisions, int) and revisions > 0:
            self.revisions = revisions
        return self.revisions != before or bool(self.hypothesis)
