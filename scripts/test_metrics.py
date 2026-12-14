"""Offline test for action fingerprinting (backend/metrics.py).

Run with:  uv run python scripts/test_metrics.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.metrics import action_key  # noqa: E402

checks = 0


def check(name: str, condition: bool, detail: object = "") -> None:
    global checks
    checks += 1
    if not condition:
        raise SystemExit(f"FAIL: {name} ({detail})")


def main() -> int:
    # A redirect on the cd must not swallow the real command: this is the exact
    # shape that made every workspace step share one fingerprint on 2026-11-18.
    key = action_key("bash", {"command": "cd /challenge/workspace 2>/dev/null; python3 solve.py --in a"})
    check("redirect after cd is stripped", key == "bash:python3 solve.py", key)

    check(
        "plain cd still strips",
        action_key("bash", {"command": "cd /tmp && ls -la"}) == "bash:nav",
        action_key("bash", {"command": "cd /tmp && ls -la"}),
    )
    check(
        "2>&1 on the cd is stripped",
        action_key("bash", {"command": "cd /app 2>&1; ./run"}) == "bash:./run",
        action_key("bash", {"command": "cd /app 2>&1; ./run"}),
    )
    check(
        "chained cds collapse to the work command",
        action_key("bash", {"command": "cd /a; cd /b 2>/dev/null; cat flag.txt x"})
        == "bash:cat flag.txt",
        action_key("bash", {"command": "cd /a; cd /b 2>/dev/null; cat flag.txt x"}),
    )
    check(
        "different work commands stay different",
        action_key("bash", {"command": "cd /w 2>/dev/null; python3 a.py"})
        != action_key("bash", {"command": "cd /w 2>/dev/null; python3 b.py"}),
        "same cd must not collapse distinct commands",
    )
    check("non-bash tools keep their name", action_key("read_file", "x") == "read_file")

    print(f"{checks} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())