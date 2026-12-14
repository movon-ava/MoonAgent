"""Diagnose long/hard runs: hypothesis churn, dead-end recording, action repetition."""

from __future__ import annotations

import glob
import json
import re
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")

WANT = ("b-02", "c-02", "c-03", "f2-01", "a-05", "c-04", "e3-04", "c-09", "b-01", "b-03")
_CD = re.compile(r"^\s*cd\s+\S+\s*(?:&&|;)\s*")


def action_of(cmd: str) -> str:
    """First real verb+object of a shell command, ignoring the cd preamble."""
    text = cmd.strip()
    while True:
        stripped = _CD.sub("", text)
        if stripped == text:
            break
        text = stripped
    for sep in ("&&", "||", ";", "|"):
        if sep in text:
            text = text.split(sep, 1)[0]
            break
    words = text.split()
    return " ".join(words[:2]) if words else ""


def summarize(path: str) -> dict:
    steps = 0
    plan_calls = 0
    hypothesis_writes = 0
    ruled = 0
    todo_writes = 0
    actions: list[str] = []
    events = Counter()
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = rec.get("type")
        events[kind] += 1
        if kind != "tool_call":
            continue
        steps += 1
        name = rec.get("tool")
        raw = rec.get("args")
        if isinstance(raw, str):
            try:
                args = json.loads(raw)
            except json.JSONDecodeError:
                args = {}
        else:
            args = raw or {}
        if not isinstance(args, dict):
            args = {}
        if name == "update_plan":
            plan_calls += 1
            if args.get("hypothesis"):
                hypothesis_writes += 1
            if args.get("todos"):
                todo_writes += 1
            body = str(args.get("rule_out") or "")
            parts = [p for p in re.split(r"[;\n；]", body) if p.strip()]
            ruled = max(ruled, len(parts))
        elif name == "bash":
            act = action_of(str(args.get("command") or ""))
            if act:
                actions.append(act)
    top = Counter(actions).most_common(1)
    return {
        "steps": steps,
        "plan_calls": plan_calls,
        "hypotheses": hypothesis_writes,
        "todos": todo_writes,
        "rule_out_max": ruled,
        "actions": len(actions),
        "distinct_actions": len(set(actions)),
        "top_action": top[0] if top else ("", 0),
        "stale": events.get("stalled", 0),
        "budget": events.get("budget_checkpoint", 0),
    }


rows = []
for path in sorted(glob.glob("logs/trace-*.jsonl")):
    name = path.split("trace-")[-1]
    code = name.split("-deepseek")[0]
    if code not in WANT:
        continue
    s = summarize(path)
    if s["steps"] < 30:
        continue
    rows.append((code, name[-30:-6], s))

rows.sort(key=lambda r: -r[2]["steps"])
print(f"{'code':<7}{'run':<26}{'steps':>6}{'acts':>6}{'uniq':>6}{'plan':>6}{'hyp':>5}{'rule':>5}{'rep':>5}  top action")
for code, stamp, s in rows:
    rep = s["top_action"][1]
    print(
        f"{code:<7}{stamp:<26}{s['steps']:>6}{s['actions']:>6}{s['distinct_actions']:>6}"
        f"{s['plan_calls']:>6}{s['hypotheses']:>5}{s['rule_out_max']:>5}{rep:>5}  {s['top_action'][0]}"
    )
