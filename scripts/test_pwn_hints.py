"""Checks for the crash reach-proof hints (P4 of the pwn harness plan)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import pwn_hints  # noqa: E402
from backend.agents.solver import TracingToolset  # noqa: E402

passed = 0
failed: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    global passed
    if condition:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed.append(name)
        print(f"  FAIL {name} {detail}")


def test_kinds() -> None:
    print("crash_kind")
    check("segv from python", pwn_hints.crash_kind("Segmentation fault (core dumped)") == "segv")
    check("segv from exit code", pwn_hints.crash_kind("[exit code: 139]") == "segv")
    check("nmap output ignored", pwn_hints.crash_kind("Nmap scan report for target") == "")
    check("canary", pwn_hints.crash_kind("*** stack smashing detected ***: terminated") == "canary")
    check("heap", pwn_hints.crash_kind("free(): invalid next size (fast)") == "heap")
    check("abort", pwn_hints.crash_kind("SIGABRT") == "abort")
    check("canary wins over segv", pwn_hints.crash_kind("SIGSEGV after stack smashing detected") == "canary")
    check("empty", pwn_hints.crash_kind("") == "")


def test_hint_body() -> None:
    print("hint")
    body = pwn_hints.hint("segv")
    check("names the crash", "segv" in body)
    check("asks for gdb", "gdb --batch" in body)
    check("asks for pattern offset", "cyclic" in body)
    check("asks for checksec", "checksec" in body)
    check("mentions evidence", "EVIDENCE" in body)
    check("no i386 tail by default", "add esp" not in body)
    i386 = pwn_hints.hint("segv", arch="i386")
    check("i386 tail added", "add esp, 0x34" in i386)
    check("i386 explains layout", "[ret][arg1]" in i386)
    check("pic tail added", "PIE 开着" in pwn_hints.hint("segv", pic=True))
    check("empty kind -> empty", pwn_hints.hint("") == "")


def test_notice_autodetect() -> None:
    print("notice")
    text = "ELF 32-bit LSB executable, Intel 80386\n[exit code: 139]"
    body = pwn_hints.notice(text)
    check("detects i386 from output", "add esp, 0x34" in body)
    check("still explains first step", "gdb --batch" in body)
    check("clean output -> empty", pwn_hints.notice("all good") == "")
    check("explicit arch wins", "add esp" in pwn_hints.notice("[exit code: 139]", arch="i386"))


def _toolset(**kwargs) -> TracingToolset:
    """A TracingToolset needs the wrapper plumbing; the hint path uses none of it."""
    return TracingToolset(
        wrapped=None,  # type: ignore[arg-type]
        tracer=None,  # type: ignore[arg-type]
        loop_detector=None,  # type: ignore[arg-type]
        step_counter=[0],
        **kwargs,
    )


def test_toolset_hook() -> None:
    print("toolset")
    toolset = _toolset()
    first = toolset.crash_hint("Segmentation fault (core dumped)", 3)
    check("fires on crash", "reach-proof" in first)
    check("does not repeat the same kind", toolset.crash_hint("SIGSEGV again", 5) == "")
    check("different kind fires", "canary" in toolset.crash_hint("stack smashing detected", 7))
    check("non-pwn category silent", _toolset(skill_category="web").crash_hint("SIGSEGV", 3) == "")
    quiet = _toolset()
    check("clean output silent", quiet.crash_hint("HTTP/1.1 200 OK", 3) == "")
    for i in range(6):
        quiet.crash_hint(["SIGSEGV", "SIGABRT", "stack smashing detected"][i % 3], i)
    check("capped at three kinds", len(quiet._crash_hinted) == 3)


def main() -> int:
    for test in (test_kinds, test_hint_body, test_notice_autodetect, test_toolset_hook):
        test()
    print(f"\n{passed} passed, {len(failed)} failed")
    for name in failed:
        print(f"  - {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
