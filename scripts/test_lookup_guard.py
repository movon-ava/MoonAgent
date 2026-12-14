"""Self-check for the training-rule guard: writeups are blocked, knowledge lookups are allowed."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.tools.core import _FORBIDDEN_MESSAGE, _is_forbidden_lookup  # noqa: E402

BLOCKED = [
    "https://ctftime.org/writeup/12345",
    "https://github.com/search?q=moectf+writeup",
    "https://example.com/writeups/2026/misc",
    "https://medium.com/@x/how-i-solved-this-ctf-writeup",
    "https://www.google.com/search?q=moectf+signin+writeup",
    "https://blog.csdn.net/qq/article/details/%E9%A2%98%E8%A7%A3",
    "https://example.com/wp/2026/misc",
    "https://github.com/foo/bar-ctf-writeup",
    "https://example.org/walkthrough/misc-01",
    "https://example.net/ctf-writeup-2026",
]

ALLOWED = [
    "https://www.google.com/search?q=rsa+common+modulus+attack",
    "https://en.wikipedia.org/wiki/Vigen%C3%A8re_cipher",
    "https://ctf-wiki.org/crypto/asymmetric/rsa/introduction/",
    "https://blog.csdn.net/qq/article/details/123456",
    "https://api.hashify.net/hash/md5/hex?value=abc",
    "https://gchq.github.io/CyberChef/",
    "https://www.dcode.fr/vigenere-cipher",
    "https://www.python.org/doc/",
    "https://ctftime.org/event/list/",
    "http://127.0.0.1:8080/index.php",
    "http://host.docker.internal:9000/",
    "https://ctf.xidian.edu.cn/api/game/37/challenges",
]


def main() -> int:
    failures: list[str] = []

    for url in BLOCKED:
        if not _is_forbidden_lookup(url):
            failures.append(f"should block: {url}")
    print(f"blocked ok: {len(BLOCKED)} urls")

    for url in ALLOWED:
        if _is_forbidden_lookup(url):
            failures.append(f"should allow: {url}")
    print(f"allowed ok: {len(ALLOWED)} urls")

    if "BLOCKED by the training rules" not in _FORBIDDEN_MESSAGE:
        failures.append("message does not explain the rule")
    if "Research is allowed" not in _FORBIDDEN_MESSAGE:
        failures.append("message does not point at allowed online tools")
    if "remember()" not in _FORBIDDEN_MESSAGE:
        failures.append("message does not ask for the lesson to be remembered")
    print("message ok")

    for failure in failures:
        print("FAIL:", failure)
    if failures:
        return 1
    print("ALL LOOKUP-GUARD CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
