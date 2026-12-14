#!/usr/bin/env python3
"""HTTP client that shows you the raw exchange (stdlib only, no internet needed).

Why another HTTP tool: in this arena the interesting bugs live in headers, cookies,
encodings and redirect chains, so you need to *see* the request that was sent and
the bytes that came back. This prints both, keeps a cookie jar across a session,
and never "helpfully" normalises a URL.

Examples
--------
    python3 tools/http.py GET  http://target/api/v1/plugins
    python3 tools/http.py POST http://target/api/v1/plugins --json '{"plugin_id":"x"}'
    python3 tools/http.py GET  http://target/ -u 'yanglei:SklHub@2026' --cookie jar.txt
    python3 tools/http.py POST http://target/login --form 'user=a&pass=b' --save out.bin
    python3 tools/http.py GET  'http://target/static/%2e%2e/%2e%2e/etc/passwd' --no-encode

--no-encode keeps the path exactly as typed (needed when *you* want %2e or a raw
UTF-8 character in the request line). By default the path is sent verbatim too;
the flag exists so nobody "fixes" it later by accident.
"""

from __future__ import annotations

import argparse
import http.client
import json
import socket
import ssl
import sys
import urllib.parse
from pathlib import Path

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0 Safari/537.36"
COOKIE_JAR = Path("/workspace/output/.cookies.json")


def load_cookies() -> dict[str, str]:
    if COOKIE_JAR.exists():
        try:
            return json.loads(COOKIE_JAR.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def save_cookies(jar: dict[str, str]) -> None:
    COOKIE_JAR.parent.mkdir(parents=True, exist_ok=True)
    COOKIE_JAR.write_text(json.dumps(jar, ensure_ascii=False, indent=1), encoding="utf-8")


def parse_set_cookie(headers: list[tuple[str, str]], jar: dict[str, str]) -> None:
    for name, value in headers:
        if name.lower() != "set-cookie":
            continue
        pairs = [chunk.strip() for chunk in value.split(";")]
        if not pairs or "=" not in pairs[0]:
            continue
        key, _, val = pairs[0].partition("=")
        jar[key.strip()] = val.strip()


def request(
    method: str,
    url: str,
    *,
    body: bytes | None,
    headers: dict[str, str],
    timeout: float,
    follow: int,
) -> tuple[int, str, list[tuple[str, str]], bytes, str]:
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    if parsed.scheme == "https":
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    conn.putrequest(method, path, skip_accept_encoding=True)
    for name, value in headers.items():
        conn.putheader(name, value)
    if body is not None:
        conn.putheader("Content-Length", str(len(body)))
    conn.endheaders()
    if body is not None:
        conn.send(body)
    resp = conn.getresponse()
    raw = resp.read()
    headers_out = resp.getheaders()
    location = resp.getheader("Location") or ""
    conn.close()
    if follow > 0 and resp.status in (301, 302, 303, 307, 308) and location:
        target = urllib.parse.urljoin(url, location)
        print(f"--- redirect {resp.status} -> {target}")
        return request(method if resp.status in (307, 308) else "GET", target, body=None if resp.status == 303 else body,
                       headers=headers, timeout=timeout, follow=follow - 1)
    return resp.status, resp.reason, headers_out, raw, location


def main() -> int:
    parser = argparse.ArgumentParser(description="raw HTTP exchange")
    parser.add_argument("method")
    parser.add_argument("url")
    parser.add_argument("--json", dest="json_body")
    parser.add_argument("--form", dest="form_body")
    parser.add_argument("--data", dest="raw_body")
    parser.add_argument("-H", "--header", action="append", default=[])
    parser.add_argument("-u", "--user", help="basic auth user:pass")
    parser.add_argument("--cookie", help="extra cookie file (json) or 'a=1; b=2' string")
    parser.add_argument("--no-cookie-jar", action="store_true")
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--follow", type=int, default=0)
    parser.add_argument("--save", help="write the response body here")
    parser.add_argument("--max-body", type=int, default=20000, help="print at most N bytes of body")
    parser.add_argument("--no-encode", action="store_true", help="keep the path byte-for-byte")
    args = parser.parse_args()

    headers: dict[str, str] = {"User-Agent": UA, "Accept": "*/*", "Connection": "close"}
    for item in args.header:
        name, _, value = item.partition(":")
        headers[name.strip()] = value.strip()

    jar = {} if args.no_cookie_jar else load_cookies()
    if args.cookie:
        if Path(args.cookie).exists():
            try:
                jar.update(json.loads(Path(args.cookie).read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001
                print(f"!! cannot parse cookie file {args.cookie}")
        else:
            for part in args.cookie.split(";"):
                if "=" in part:
                    key, _, val = part.partition("=")
                    jar[key.strip()] = val.strip()
    if jar:
        headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())

    body: bytes | None = None
    if args.json_body is not None:
        body = args.json_body.encode()
        headers.setdefault("Content-Type", "application/json")
    elif args.form_body is not None:
        body = args.form_body.encode()
        headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif args.raw_body is not None:
        body = args.raw_body.encode()

    if args.user:
        import base64

        token = base64.b64encode(args.user.encode()).decode()
        headers["Authorization"] = f"Basic {token}"

    print(f"--- {args.method} {args.url}")
    for name, value in headers.items():
        if name.lower() == "authorization":
            print(f"---   {name}: {value[:12]}…")
        else:
            print(f"---   {name}: {value}")
    try:
        status, reason, headers_out, raw, location = request(
            args.method, args.url, body=body, headers=headers, timeout=args.timeout, follow=args.follow
        )
    except (socket.timeout, TimeoutError):
        print(f"!! timeout after {args.timeout}s")
        return 1
    except (ConnectionError, OSError) as exc:
        print(f"!! connection error: {type(exc).__name__}: {exc}")
        return 1

    parse_set_cookie(headers_out, jar)
    if not args.no_cookie_jar and jar:
        save_cookies(jar)

    print(f"--- {status} {reason}  ({len(raw)} bytes)")
    for name, value in headers_out:
        print(f"---   {name}: {value}")
    if args.save:
        Path(args.save).write_bytes(raw)
        print(f"--- body saved to {args.save}")

    text = raw.decode("utf-8", "replace")
    snippet = text[: args.max_body]
    print("--- body")
    print(snippet)
    if len(text) > args.max_body:
        print(f"--- ... {len(text) - args.max_body} more chars (use --save / --max-body)")
    return 0 if status < 400 else 2


if __name__ == "__main__":
    sys.exit(main())
