"""Summarise the chain of thought a run actually recorded.

Every solver run leaves three artefacts behind:

* ``logs/trace-<name>-<model>-<ts>.jsonl`` -- one JSON event per line:
  ``thinking`` (the model's reasoning), ``tool_call`` (command + args),
  ``tool_result`` (output), ``plan_injected`` (the working plan echoed back
  into the context), ``stalled`` / ``budget_checkpoint`` (harness nudges).
* ``logs/memory/<name>.md`` -- the notes the solver wrote for itself
  (``note`` / ``findings`` / ``flag`` / ``plan`` sections).
* ``chains/_drafts/<name>.md`` -- staged playbook compiled from the trace
  once the challenge is solved.

This script reads those artefacts and prints a markdown table so a progress
report can state, concretely, what chain of thought was kept: how many
reasoning steps, how many tool calls, how many plan revisions, how many dead
ends ruled out, and where the playbook draft lives.

Usage::

    python scripts/cot_report.py --latest
    python scripts/cot_report.py --run logs/vulhub-run-20261115-125143.json
    python scripts/cot_report.py --run logs/tsec-run-....json --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
DRAFTS = ROOT / "chains" / "_drafts"

PLAN_KEYS = ("hypothesis", "rule_out", "evidence", "todos")


def latest_run() -> Path:
    runs = [p for p in LOGS.glob("*-run-*.json") if p.name.startswith(("vulhub-", "tsec-"))]
    if not runs:
        raise SystemExit("no run json under logs/ yet")
    return max(runs, key=lambda p: p.stat().st_mtime)


def load_records(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("results", [data])
    return [r for r in data if isinstance(r, dict)]


def record_name(rec: dict) -> str:
    return str(rec.get("lab") or rec.get("code") or rec.get("name") or "?")


def trace_path(rec: dict) -> Path | None:
    raw = rec.get("trace")
    if raw:
        p = Path(raw)
        if not p.is_absolute():
            p = ROOT / p
        if p.exists():
            return p
    name = record_name(rec).replace("/", "-").lower()
    hits = sorted(LOGS.glob(f"trace-{name}-*.jsonl"), key=lambda p: p.stat().st_mtime)
    # Newest wins: a challenge rerun after a harness change must report the run
    # that just happened, not the first attempt from two days ago.
    return hits[-1] if hits else None


def read_trace(path: Path) -> dict:
    counts: dict[str, int] = {}
    challenge = ""
    plan = {"hypothesis": "", "ruled_out": [], "evidence": [], "todos": [], "revisions": 0}
    tools: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            evt = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = str(evt.get("type") or "?")
        counts[kind] = counts.get(kind, 0) + 1
        if kind == "start" and evt.get("challenge"):
            # A blind vulhub run records the artifact under the blind name
            # (``web-acc710``), not under the lab directory name.  The trace's
            # start event is the only place that mapping is always present.
            challenge = str(evt["challenge"])
        if kind != "tool_call":
            continue
        tool = str(evt.get("tool") or "?")
        tools[tool] = tools.get(tool, 0) + 1
        if tool != "update_plan":
            continue
        try:
            args = evt.get("args")
            args = json.loads(args) if isinstance(args, str) else (args or {})
        except json.JSONDecodeError:
            continue
        before = (plan["hypothesis"], tuple(plan["ruled_out"]), tuple(plan["evidence"]))
        if args.get("hypothesis"):
            plan["hypothesis"] = str(args["hypothesis"]).strip()
        for key, bucket in (("rule_out", "ruled_out"), ("evidence", "evidence")):
            val = args.get(key)
            if val:
                items = val if isinstance(val, list) else [val]
                for item in items:
                    text = str(item).strip()
                    if text and text not in plan[bucket]:
                        plan[bucket].append(text)
        if args.get("todos"):
            todos = args["todos"]
            plan["todos"] = [todos] if isinstance(todos, str) else [str(t) for t in todos]
        after = (plan["hypothesis"], tuple(plan["ruled_out"]), tuple(plan["evidence"]))
        if before != after:
            plan["revisions"] += 1
    return {"counts": counts, "plan": plan, "tools": tools, "challenge": challenge}


def _artifact_names(name: str, trace_challenge: str = "") -> list[str]:
    """Candidate files on disk for one record.

    A blind vulhub run names everything after the blind challenge
    (``web-acc710``) while the run record names the lab
    (``tomcat/CVE-2017-12615``); checking both fixes the report pointing at a
    stale notebook from an earlier, differently-named run.
    """
    names: list[str] = []
    for raw in (trace_challenge, name):
        if not raw:
            continue
        for cand in (raw, raw.replace("/", "-").lower(), raw.replace("/", "_")):
            if cand not in names:
                names.append(cand)
    return names


def memory_lines(name: str, trace_challenge: str = "") -> int:
    for cand in _artifact_names(name, trace_challenge):
        p = LOGS / "memory" / f"{cand}.md"
        if p.exists():
            return len([ln for ln in p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()])
    return 0


def draft_info(name: str, trace_challenge: str = "") -> tuple[str, int]:
    for cand in _artifact_names(name, trace_challenge):
        p = DRAFTS / f"{cand}.md"
        if p.exists():
            stages = len([ln for ln in p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.startswith("## ")])
            return f"chains/_drafts/{cand}.md", stages
    return "", 0


def summarise(rec: dict) -> dict:
    name = record_name(rec)
    tp = trace_path(rec)
    info = read_trace(tp) if tp else {"counts": {}, "plan": {"hypothesis": "", "ruled_out": [], "evidence": [], "todos": [], "revisions": 0}, "tools": {}, "challenge": ""}
    artifact = info.get("challenge") or ""
    draft, stages = draft_info(name, artifact)
    return {
        "name": name,
        "challenge": artifact,
        "status": rec.get("status", "?"),
        "steps": rec.get("steps", sum(int(r.get("steps") or 0) for r in rec.get("rounds") or [])),
        "cost": float(rec.get("cost_usd") or 0.0),
        "thinking": info["counts"].get("thinking", 0),
        "tool_calls": info["counts"].get("tool_call", 0),
        "plan_updates": info["tools"].get("update_plan", 0),
        "revisions": info["plan"]["revisions"],
        "hypothesis": info["plan"]["hypothesis"],
        "ruled_out": len(info["plan"]["ruled_out"]),
        "evidence": len(info["plan"]["evidence"]),
        "todos": len(info["plan"]["todos"]),
        "stalled": info["counts"].get("stalled", 0),
        "checkpoints": info["counts"].get("budget_checkpoint", 0),
        "memory_lines": memory_lines(name, artifact),
        "draft": draft,
        "draft_stages": stages,
        "trace": (str(tp.relative_to(ROOT)) if ROOT in tp.parents else str(tp)) if tp else "",
    }


def render(rows: list[dict]) -> str:
    head = (
        "| 题目 | 结果 | 步数 | 思考 | 工具调用 | 改计划 | 死路 | 证据 | todo | 停滞/预算提醒 | memory 行 | 草稿 |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|"
    )
    lines = [head]
    for r in rows:
        status = {"flag_found": "✅解出", "solved": "✅解出", "cancelled": "⏱超时", "error": "💥出错"}.get(
            r["status"], r["status"]
        )
        draft = f"`{Path(r['draft']).name}`（{r['draft_stages']} 段）" if r["draft"] else "—"
        lines.append(
            f"| `{r['name']}` | {status} | {r['steps']} | {r['thinking']} | {r['tool_calls']} | "
            f"{r['plan_updates']}（净 {r['revisions']} 次变化） | {r['ruled_out']} | {r['evidence']} | {r['todos']} | "
            f"{r['stalled']}/{r['checkpoints']} | {r['memory_lines']} | {draft} |"
        )
    solved = sum(1 for r in rows if r["status"] in ("flag_found", "solved"))
    cost = sum(r["cost"] for r in rows)
    lines.append("")
    lines.append(f"合计：{solved}/{len(rows)} 解出，${cost:.4f}，{sum(r['steps'] for r in rows)} 步。")
    hyp = [r for r in rows if r["hypothesis"]]
    if hyp:
        lines.append("")
        lines.append("最后一版计划里的假设（模型自己写的）：")
        for r in hyp:
            lines.append(f"- `{r['name']}`：{r['hypothesis'][:160]}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="summarise recorded chain of thought")
    ap.add_argument("--run", help="path to a vulhub-run-*.json / tsec-run-*.json")
    ap.add_argument("--latest", action="store_true", help="newest run json under logs/")
    ap.add_argument("--json", action="store_true", help="machine readable output")
    args = ap.parse_args(argv)

    path = Path(args.run) if args.run else latest_run()
    if not path.is_absolute():
        path = ROOT / path
    if not path.exists():
        print(f"run json not found: {path}", file=sys.stderr)
        return 2

    rows = [summarise(r) for r in load_records(path)]
    if args.json:
        print(json.dumps({"run": str(path.relative_to(ROOT)), "rows": rows}, ensure_ascii=False, indent=2))
        return 0
    print(f"run: `{path.relative_to(ROOT)}`\n")
    print(render(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
