"""Dump the arena (AGENT SECURITY ARENA) API as JSON, given a session cookie.

The site authenticates with cookies (`arena_sessionid`) plus a CSRF cookie
(`arena_csrftoken`); there is no bearer token.  Copy the `Cookie:` header from
DevTools -> Network -> any `/api/...` request and pass it here.

Usage:
    python scripts/arena_fetch.py --cookie "arena_csrftoken=...; arena_sessionid=..."
    python scripts/arena_fetch.py --cookie ... --path "/competition/events/<uuid>/"

Writes one file per endpoint under ``logs/arena/`` and prints a short index, so a
later pass can read the rules without hitting the network again.
"""

from __future__ import annotations

import argparse
import re
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://118.196.84.75"
OUT = Path(__file__).resolve().parent.parent / "logs" / "arena"
API = "/api"

PATHS = (
    "/competition/events/",
    "/competition/submissions/",
    "/competition/teams/",
    "/competition/announcements/",
    "/user/info/",
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
)


def fetch(path: str, headers: dict[str, str]) -> tuple[int, str]:
    url = BASE + API + (path if path.startswith("/") else "/" + path)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={"User-Agent": UA, **headers})
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as resp:  # noqa: S310 - fixed host
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 - report, don't crash the sweep
        return 0, f"{type(exc).__name__}: {exc}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch arena API JSON with a session cookie")
    parser.add_argument("--cookie", default="", help="整条 Cookie 头（arena_sessionid + arena_csrftoken）")
    parser.add_argument("--path", action="append", default=[], help="额外路径（可多次，不带 /api 前缀）")
    args = parser.parse_args()
    if not args.cookie:
        print("需要 --cookie")
        return 2

    headers = {
        "Cookie": args.cookie.strip(),
        "Accept": "application/json",
        "Referer": "https://118.196.84.75/arena/red",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }

    OUT.mkdir(parents=True, exist_ok=True)
    for path in [*PATHS, *args.path]:
        status, body = fetch(path, headers)
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", path.strip("/")) or "root"
        (OUT / f"{name}.json").write_text(body, encoding="utf-8")
        head = body[:110].replace("\n", " ")
        print(f"{status:<4} {path:<52} {len(body):>6}B  {head}")
    print(f"\n落盘目录：{OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
