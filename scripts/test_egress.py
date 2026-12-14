"""Checks the egress rule set without Docker.

The dangerous failure mode is a rule set that looks restrictive but is not: a
forgotten ``-j REJECT``, or an allow rule for the whole internet (``0.0.0.0/0``)
added "just to make the target work".  The 2026-11-19 audit showed the container
reaching apt, PyPI and github from a plain shell, which is a writeup away from
trivially cheating, so these checks pin both the allow list and the lock.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import egress  # noqa: E402

CHECKS = 0
FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{(' — ' + detail) if detail and not ok else ''}")
    if not ok:
        FAILURES.append(name)


def main() -> int:
    rules = egress.build_rules(["203.0.113.7"])
    text = "\n".join(rules)

    check("the lock rule is present", rules[-1].endswith("-j REJECT"), rules[-1])
    check("the lock is the last rule", "REJECT" not in "\n".join(rules[:-1]))
    check("no blanket allow", "0.0.0.0/0 -j ACCEPT" not in text and "anywhere" not in text)
    check("loopback allowed", any("-o lo -j ACCEPT" in r for r in rules))
    check("established allowed", any("ESTABLISHED,RELATED" in r for r in rules))
    check("dns allowed", any("--dport 53" in r for r in rules))
    check("the target is allowed", any("-d 203.0.113.7 -j ACCEPT" in r for r in rules))
    check(
        "a public target keeps private ranges blocked",
        not any("-d 10.0.0.0/8 -j ACCEPT" in r for r in rules),
    )
    lab = egress.build_rules(["10.1.2.3"], allow_private=True)
    check("a lab target may allow private ranges", any("-d 10.0.0.0/8 -j ACCEPT" in r for r in lab))
    check("rules start clean", "iptables -F OUTPUT" in rules[0])

    no_target = egress.build_rules([])
    check("a run without a target still rejects everything", no_target[-1].endswith("-j REJECT"))
    check("a run without a target allows no public address", not any("203.0.113" in r for r in no_target))

    script = egress.script(["203.0.113.7"])
    check("the script verifies the lock instead of trusting exit codes", "iptables -C OUTPUT -j REJECT" in script)
    check("the script fails fast", script.startswith("set -e"))

    check("an ip literal resolves to itself", egress.resolve(["203.0.113.9"]) == ["203.0.113.9"])
    check("localhost is private", egress.is_private("127.0.0.1"))
    check("a lab range is private", egress.is_private("10.1.2.3"))
    check("a public address is not private", not egress.is_private("203.0.113.7"))
    check("a hostname is not an address", not egress.is_private("example.com"))
    check("a bad host does not raise", egress.resolve(["no-such-host.invalid"]) == [])

    check(
        "a repeated literal resolves once",
        egress.resolve(["203.0.113.9", "203.0.113.9"]) == ["203.0.113.9"],
        str(egress.resolve(["203.0.113.9", "203.0.113.9"])),
    )

    from backend.sandbox import _egress_lock_enabled  # noqa: E402
    import os

    old = os.environ.get("CTF_SANDBOX_EGRESS")
    try:
        os.environ.pop("CTF_SANDBOX_EGRESS", None)
        check("the lock is on by default", _egress_lock_enabled())
        for value in ("0", "off", "false", "no"):
            os.environ["CTF_SANDBOX_EGRESS"] = value
            check(f"CTF_SANDBOX_EGRESS={value} turns it off", not _egress_lock_enabled())
        os.environ["CTF_SANDBOX_EGRESS"] = "1"
        check("CTF_SANDBOX_EGRESS=1 keeps it on", _egress_lock_enabled())
    finally:
        if old is None:
            os.environ.pop("CTF_SANDBOX_EGRESS", None)
        else:
            os.environ["CTF_SANDBOX_EGRESS"] = old

    print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
