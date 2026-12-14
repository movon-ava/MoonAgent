"""Replay a trace through the provenance-aware tracker (offline acceptance check).

Acceptance for the 1.1 change: on the `e2-04` trace from the networked batch, a
model that spent 128 steps and 62% of its bash commands away from the target used
to produce zero `stalled` events.  Replayed through `ProgressTracker` with source
classification it should now climb and fire the notices.

Usage:  python scripts/_replay_progress.py logs/trace-e2-04-*.jsonl
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import provenance  # noqa: E402
from backend.progress import ProgressTracker  # noqa: E402

IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: _replay_progress.py <trace.jsonl>")
        return 2
    hot: dict[str, int] = {}
    calls: list[tuple[str, dict]] = []
    results: list[tuple[str, str]] = []
    for line in Path(argv[1]).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("type")
        if kind == "tool_call":
            # The briefing handed the model its target, so the host it keeps
            # addressing in commands is the target.  A trace's `start` event does
            # not carry connection_info, which is why this replay reads commands.
            args = event.get("args") or {}
            blob = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
            for ip in IPV4.findall(blob):
                if not ip.startswith(("127.", "0.")):
                    hot[ip] = hot.get(ip, 0) + 1
            calls.append((str(event.get("tool") or ""), args))
        elif kind == "tool_result":
            results.append((str(event.get("tool") or ""), str(event.get("result") or "")))
    hosts = tuple(ip for ip, _ in sorted(hot.items(), key=lambda kv: -kv[1]))
    tracker = ProgressTracker()
    rows = [
        (name, args, text)
        for (name, args), (_name2, text) in zip(calls, results, strict=False)
    ]
    target_steps = local_steps = unknown_steps = 0
    notices: list[str] = []
    for tool, args, text in rows:
        source = provenance.classify(tool, args, text, hosts)
        if source == provenance.TARGET:
            target_steps += 1
        elif source == provenance.LOCAL:
            local_steps += 1
        else:
            unknown_steps += 1
        # UNKNOWN is the honest third state: a step whose output neither names the
        # target nor is provably local.  A shell step in that state is "away" -- it
        # cannot reset the stall counter, which is the whole point of the replay.
        tracker.observe(
            text,
            target_side=None if source == provenance.UNKNOWN else source == provenance.TARGET,
            away=source != provenance.TARGET and tool == "bash",
        )
        note = tracker.notice()
        if note:
            notices.append(f"step {tracker.steps}: {note.splitlines()[0][:80]}")
    print(f"hosts from commands: {hosts[:4]}")
    print(
        f"{len(rows)} observations -> target {target_steps} / local {local_steps} / "
        f"unknown {unknown_steps}"
    )
    print(
        f"stalled: peak {tracker.best}, away streak {tracker.away_streak}, "
        f"local streak {tracker.local_streak}, notices {len(notices)}"
    )
    for line in notices[:6]:
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
