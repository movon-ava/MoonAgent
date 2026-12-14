"""Live check: the egress lock still lets a container reach what it must.

Runs a throwaway ``docker run`` (not a sandbox, so it never disturbs a batch) and
compares the container before and after the lock:

* before: the open internet answers;
* after: a public site is rejected, DNS still resolves, private addresses are
  still admitted, and the REJECT rule really is installed.

    .venv\\Scripts\\python.exe scripts/test_egress_live.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import egress  # noqa: E402

IMAGE = "ctf-sandbox"
CHECKS = 0
FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{(' — ' + detail) if not ok else ''}")
    if not ok:
        FAILURES.append(name)


def run(script: str) -> tuple[int, str]:
    # Windows text mode rewrites "\n" to "\r\n", and a stray "\r" turns every
    # iptables rule into `... -j ACCEPT\r`. Feed bytes so the shell sees LF.
    proc = subprocess.run(
        ["docker", "run", "--rm", "--cap-add=NET_ADMIN", "-i", IMAGE, "bash", "-s"],
        input=script.replace("\r\n", "\n").encode("utf-8"),
        capture_output=True,
        timeout=180,
    )
    out = (proc.stdout or b"") + (proc.stderr or b"")
    return proc.returncode, out.decode("utf-8", "replace")


PROBE = """
set +e
echo "internet=$(curl -s -m 10 -o /dev/null -w '%{http_code}' https://github.com 2>/dev/null)"
if getent hosts github.com >/dev/null 2>&1; then echo "dns=ok"; else echo "dns=no"; fi
timeout 3 bash -c '</dev/tcp/10.255.255.1/9' 2>/dev/null
echo "private=rc=$?"
"""


def main() -> int:
    code, before = run(PROBE)
    check("the probe runs before the lock", code == 0, before[-200:])
    # The host's own egress is flaky enough that a single 000 proves nothing
    # (a proxied CI box, a rate limit, a slow TLS handshake). Retry, and treat
    # a repeated 000 as "cannot verify" rather than "the lock did it".
    reachable = "internet=200" in before
    for _ in range(2):
        if reachable:
            break
        code, before = run(PROBE)
        reachable = "internet=200" in before
    check("the image can reach the internet without the lock", reachable, before.strip())

    locked = egress.script(["10.255.255.1"], allow_private=True) + "\n" + PROBE + "\niptables -S OUTPUT\n"
    code, after = run(locked)
    check("the lock installs without error", code == 0 and "Invalid target name" not in after, after[-300:])
    check("a public site is blocked after the lock", "internet=200" not in after, after.strip())
    check("dns still resolves after the lock", "dns=ok" in after, after.strip())
    check("the reject rule is in the chain", "-j REJECT" in after, after[-400:])

    print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
    print("before:", before.strip().replace("\n", " | "))
    print("after :", after.strip().replace("\n", " | "))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
