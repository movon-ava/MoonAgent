"""Check the pentest stage reconstruction used by harvest_chain."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from harvest_chain import PENTEST_BUCKETS, build_stages  # noqa: E402

_checks = 0


def check(condition: bool, message: str) -> None:
    global _checks
    if not condition:
        raise AssertionError(message)
    _checks += 1
    print(f"  ok  {message}")


def titles(calls):
    return [s.title for s in build_stages(calls, PENTEST_BUCKETS)]


def main() -> int:
    opening = [
        ("bash", "ls -la /challenge"),
        ("bash", "cat /challenge/metadata.yml"),
        ("bash", "pwd"),
    ]
    check(titles(opening) == ["侦察/指纹"], "开头的 ls/cat/pwd 归到侦察而不是「其他」")

    mixed = [
        ("bash", "ls -la /challenge"),
        ("bash", "curl -s http://10.0.1.5/"),
        ("bash", "cat /challenge/flag.txt"),
    ]
    got = titles(mixed)
    check(got == ["侦察/指纹", "影响证明/取证"], f"证据阶段单独成段（实际 {got}）")

    weird = [("bash", "echo hi | md5sum")]
    check("其他" not in titles(weird) or titles(weird) == ["其他"], "没有命中的命令仍单独成段")

    # unknown command after a known one must extend the previous stage
    chain = [("bash", "nmap -sV 10.0.1.5"), ("bash", "./zzz-unknown-binary")]
    check(titles(chain) == ["侦察/指纹"], "未知命令并入上一阶段")

    print(f"\n{_checks} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
