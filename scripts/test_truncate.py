"""Offline checks for tool-output truncation (head + tail + spill pointer).

Run: python scripts/test_truncate.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.sandbox import ExecResult  # noqa: E402
from backend.tools.core import (  # noqa: E402
    MAX_OUTPUT,
    _spill_output,
    _truncate,
    do_bash,
    do_read_file,
)


def _long(prefix: str = "", suffix: str = "") -> str:
    body = "".join(f"line {i:05d} " + "x" * 60 + "\n" for i in range(600))
    return prefix + body + suffix


def test_short_text_untouched() -> None:
    assert _truncate("hello") == "hello"
    assert _truncate("a" * 10) == "a" * 10


def test_head_and_tail_survive() -> None:
    text = _long(prefix="HEAD-MARKER\n", suffix="TAIL-MARKER\n")
    out = _truncate(text)
    assert "HEAD-MARKER" in out, "head must survive"
    assert "TAIL-MARKER" in out, "tail must survive (errors/results live there)"
    assert "truncated" in out
    # The note must not blow the budget: output stays in the same order of size.
    assert len(out) <= int(MAX_OUTPUT * 1.05) + 400


def test_spill_pointer_rendered() -> None:
    out = _truncate(_long(), spill="/challenge/workspace/.tool-output/out-1.txt")
    assert "/challenge/workspace/.tool-output/out-1.txt" in out
    assert "read_file" in out


def test_read_file_points_at_itself() -> None:
    out = _truncate(_long(suffix="LAST-LINE\n"), spill="/challenge/distfiles/big.log")
    assert "/challenge/distfiles/big.log" in out
    assert "LAST-LINE" in out


class FakeSandbox:
    """Minimal Sandbox stand-in: records exec/write calls."""

    def __init__(self, stdout: str = "", exit_code: int = 0, fail_write: bool = False) -> None:
        self.stdout = stdout
        self.exit_code = exit_code
        self.fail_write = fail_write
        self.execs: list[str] = []
        self.files: dict[str, str] = {}

    async def exec(self, command: str, timeout_s: int = 120) -> ExecResult:
        self.execs.append(command)
        return ExecResult(exit_code=self.exit_code, stdout=self.stdout, stderr="")

    async def write_file(self, path: str, content) -> None:
        if self.fail_write:
            raise OSError("read-only workspace")
        self.files[path] = content if isinstance(content, str) else content.decode()

    async def read_file(self, path: str):
        return self.files.get(path, "")


def test_spill_creates_dir_once() -> None:
    sandbox = FakeSandbox()

    async def go() -> None:
        p1 = await _spill_output(sandbox, "one")
        p2 = await _spill_output(sandbox, "two")
        assert p1 and p2 and p1 != p2
        assert sandbox.execs == ["mkdir -p /challenge/workspace/.tool-output"], (
            "the dir must be created once, not per call"
        )
        assert len(sandbox.files) == 2

    asyncio.run(go())


def test_spill_failure_is_silent() -> None:
    sandbox = FakeSandbox(fail_write=True)

    async def go() -> None:
        assert await _spill_output(sandbox, "data") == ""

    asyncio.run(go())


def test_do_bash_spills_then_truncates() -> None:
    body = _long(prefix="HEAD\n", suffix="ERROR: boom\n")
    sandbox = FakeSandbox(stdout=body)

    async def go() -> str:
        return await do_bash(sandbox, "make")

    out = asyncio.run(go())
    assert "ERROR: boom" in out, "tail must reach the model"
    assert ".tool-output/out-" in out, "must point at the spilled file"
    assert len(sandbox.files) == 1
    spilled = next(iter(sandbox.files.values()))
    assert spilled == body.strip(), "the spill must hold the complete output"


def test_do_bash_small_output_not_spilled() -> None:
    sandbox = FakeSandbox(stdout="ok\n")

    async def go() -> str:
        return await do_bash(sandbox, "true")

    assert asyncio.run(go()) == "ok"
    assert sandbox.files == {}


def test_do_bash_keeps_exit_code() -> None:
    sandbox = FakeSandbox(stdout="partial\n", exit_code=2)

    async def go() -> str:
        return await do_bash(sandbox, "false")

    assert "[exit 2]" in asyncio.run(go())


def test_do_read_file_truncates_with_path() -> None:
    text = _long(suffix="THE-END\n")
    sandbox = FakeSandbox()
    sandbox.files["/challenge/distfiles/big.txt"] = text

    async def go() -> str:
        return await do_read_file(sandbox, "/challenge/distfiles/big.txt")

    out = asyncio.run(go())
    assert "THE-END" in out
    assert "/challenge/distfiles/big.txt" in out


def main() -> None:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in tests:
        fn()
    print(f"ok — {len(tests)} truncation checks passed")


if __name__ == "__main__":
    main()
