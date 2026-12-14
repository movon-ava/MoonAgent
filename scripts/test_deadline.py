"""Self-check for backend/deadline.py and the bash clamp that uses it."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import deadline  # noqa: E402  (path set above)

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


class FakeSandbox:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    async def exec(self, command: str, timeout_s: int = 120):
        self.calls.append((command, timeout_s))

        class R:
            stdout = "ok"
            stderr = ""
            exit_code = 0

        return R()


class Ctx:
    def __init__(self, sandbox) -> None:
        self.deps = type(
            "D",
            (),
            {
                "sandbox": sandbox,
                "connection_info": "",
                "needs_target": False,
                "target_down_hits": 0,
                "target_down_reason": "",
                "challenge_name": "deadline-test",
                "notify_coordinator": None,
            },
        )()


def main() -> int:
    check("no budget by default", deadline.remaining() is None)

    deadline.set_budget(120)
    left = deadline.remaining()
    check("budget counts down", left is not None and 100 <= left <= 121, str(left))

    deadline.set_budget(0)
    check("zero clears", deadline.remaining() is None)

    from backend.tools.sandbox import bash

    async def run() -> None:
        sandbox = FakeSandbox()
        ctx = Ctx(sandbox)

        deadline.set_budget(30)
        await bash(ctx, "sleep 5", timeout_seconds=3600)
        check(
            "clamped to the budget",
            sandbox.calls and sandbox.calls[-1][1] <= 30,
            str(sandbox.calls),
        )

        sandbox.calls.clear()
        deadline.set_budget(2)
        out = await bash(ctx, "sleep 5", timeout_seconds=120)
        check("stops when the budget is gone", "STOP" in out, out[:80])
        check("does not run when the budget is gone", not sandbox.calls, str(sandbox.calls))

        sandbox.calls.clear()
        deadline.clear()
        await bash(ctx, "sleep 1", timeout_seconds=99)
        check("no budget keeps the requested timeout", sandbox.calls[-1][1] == 99, str(sandbox.calls))

    asyncio.run(run())
    deadline.clear()

    if FAILS:
        print(f"\n{len(FAILS)} check(s) failed")
        return 1
    print("\nALL DEADLINE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
