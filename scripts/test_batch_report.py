"""Self-check for scripts/batch_report.py (log + trace parsing).

Builds a fake ``logs/`` directory with one solved run and one still-running run,
then asserts the summariser reports the right status, cost, steps and flag.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import batch_report as br  # noqa: E402  (path set above)

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def _trace(path: Path, *, steps: int, cost: float, stamp: str) -> None:
    lines = []
    for i in range(steps):
        lines.append(json.dumps({"type": "tool_call", "tool": "bash", "step": i + 1}))
        lines.append(json.dumps({"type": "tool_result", "tool": "bash", "result": "ok", "step": i + 1}))
    lines.append(json.dumps({"type": "usage", "cost_usd": cost, "step": steps}))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        logs = Path(tmp)
        br.LOG_DIR = logs
        now = time.strftime("%Y%m%d-%H%M%S")

        solved_log = logs / "bx-alpha.log"
        solved_log.write_text(
            "Challenge: Alpha\nsome progress\nFLAG FOUND: flag{alpha_ok}\nTotal: $0.0123\n",
            encoding="utf-8",
        )
        _trace(logs / f"trace-ALPHA-deepseek-flash-{now}.jsonl", steps=7, cost=0.0123, stamp=now)

        running_log = logs / "bx-beta.log"
        running_log.write_text("Challenge: Beta\nstill working\n", encoding="utf-8")
        beta_trace = logs / f"trace-BETA-deepseek-flash-{now}.jsonl"
        _trace(beta_trace, steps=3, cost=0.004, stamp=now)

        rows = {row.challenge: row for row in (br.summarise(p) for p in sorted(logs.glob("bx-*.log")))}

        alpha = rows.get("alpha")
        check("alpha row exists", alpha is not None)
        if alpha:
            check("alpha solved", alpha.status == "solved", alpha.status)
            check("alpha flag", alpha.flag == "flag{alpha_ok}", alpha.flag)
            check("alpha cost from log total", abs(alpha.cost - 0.0123) < 1e-6, str(alpha.cost))
            check("alpha steps from trace", alpha.steps == 7, str(alpha.steps))

        beta = rows.get("beta")
        check("beta row exists", beta is not None)
        if beta:
            check("beta running", beta.status == "running", beta.status)
            check("beta cost from trace", abs(beta.cost - 0.004) < 1e-6, str(beta.cost))
            check("beta steps", beta.steps == 3, str(beta.steps))

        table = br._table(list(rows.values()))
        check("table has header", "challenge" in table and "flag" in table)

    if FAILS:
        print(f"\n{len(FAILS)} check(s) failed")
        return 1
    print("\nALL BATCH-REPORT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
