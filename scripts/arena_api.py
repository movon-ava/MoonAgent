#!/usr/bin/env python3
"""赛场 API 小工具：带 cookie + CSRF 的 GET/POST，避开 PowerShell 的引号地狱。

用法：
    python scripts/arena_api.py get /api/competition/submissions/mine/
    python scripts/arena_api.py post /api/competition/submissions/ --json '{"a":1}'
    python scripts/arena_api.py post /api/competition/artifacts/ --file zip=path/to.zip --file team=<uuid>
    python scripts/arena_api.py raw /api/competition/artifacts/135e.../download/ --out logs/arena/dl.zip
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import ssl
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = os.environ.get("ARENA_BASE", "https://118.196.84.75")
COOKIE = os.environ.get(
    "ARENA_COOKIE",
    "arena_csrftoken=sqfq4OHNa52okJQMId03TDEC37GbATPE4burABW99oD6fAWMXGf8iaW3BDbOB4RX; "
    "arena_sessionid=v2cw4tdx13jvifw4ugiti7kz6l43hgt5",
)
CSRF = os.environ.get(
    "ARENA_CSRF", "sqfq4OHNa52okJQMId03TDEC37GbATPE4burABW99oD6fAWMXGf8iaW3BDbOB4RX"
)
TEAM = "298513585912239677087145932368050924878"

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def _headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    hdrs = {
        "Cookie": COOKIE,
        "X-CSRFToken": CSRF,
        "Origin": BASE,
        "Referer": f"{BASE}/arena/red",
        "User-Agent": "arena-cli/1.0",
        "Accept": "application/json",
    }
    if extra:
        hdrs.update(extra)
    return hdrs


def _send(req: urllib.request.Request, timeout: float = 30.0) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as resp:  # noqa: S310
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:  # noqa: BLE001
        return -1, f"{type(exc).__name__}: {exc}".encode()


def get(path: str, out: Path | None = None) -> int:
    req = urllib.request.Request(BASE.rstrip("/") + path, headers=_headers())
    status, body = _send(req)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(body)
        print(json.dumps({"status": status, "bytes": len(body), "out": str(out)}, ensure_ascii=False))
        return 0 if status == 200 else 1
    print(status, body.decode("utf-8", "replace")[:4000])
    return 0 if status == 200 else 1


def post_json(path: str, payload: dict) -> int:
    data = json.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(BASE.rstrip("/") + path, data=data, method="POST",
                                 headers=_headers({"Content-Type": "application/json"}))
    status, body = _send(req)
    print(status, body.decode("utf-8", "replace")[:4000])
    return 0 if status in (200, 201) else 1


def post_multipart(path: str, fields: dict[str, str], files: dict[str, Path]) -> int:
    boundary = "----arena" + uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    for name, path_ in files.items():
        ctype = mimetypes.guess_type(str(path_))[0] or "application/octet-stream"
        head = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; "
            f"filename=\"{path_.name}\"\r\nContent-Type: {ctype}\r\n\r\n"
        ).encode()
        chunks.append(head + path_.read_bytes() + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    body = b"".join(chunks)
    req = urllib.request.Request(
        BASE.rstrip("/") + path, data=body, method="POST",
        headers=_headers({"Content-Type": f"multipart/form-data; boundary={boundary}"}),
    )
    status, resp = _send(req, timeout=300.0)
    print(status, resp.decode("utf-8", "replace")[:4000])
    return 0 if status in (200, 201) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_get = sub.add_parser("get")
    p_get.add_argument("path")
    p_get.add_argument("--out", default="")
    p_post = sub.add_parser("post")
    p_post.add_argument("path")
    p_post.add_argument("--json", default="")
    p_post.add_argument("--json-file", default="")
    p_post.add_argument("--field", action="append", default=[])
    p_post.add_argument("--file", action="append", default=[])
    p_submit = sub.add_parser("submit")
    p_submit.add_argument("artifact_id")
    p_submit.add_argument("--model", default="GLM-5.3-Flash")
    p_submit.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.cmd == "get":
        return get(args.path, Path(args.out) if args.out else None)
    if args.cmd == "post":
        files: dict[str, Path] = {}
        for spec in args.file:
            key, _, value = spec.partition("=")
            files[key] = Path(value)
        if files:
            fields = {k: v for k, v in (f.partition("=")[::2] for f in args.field)}
            return post_multipart(args.path, fields, files)
        payload: dict = {}
        if args.json_file:
            payload = json.loads(Path(args.json_file).read_text(encoding="utf-8"))
        elif args.json:
            payload = json.loads(args.json)
        for spec in args.field:
            key, _, value = spec.partition("=")
            payload[key] = value
        return post_json(args.path, payload)
    if args.cmd == "submit":
        payload = {
            "team": TEAM,
            "artifact_id": args.artifact_id,
            "model_name": args.model,
            "request_id": str(uuid.uuid4()),
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        return post_json("/api/competition/submissions/", payload)
    return 2


if __name__ == "__main__":
    sys.exit(main())
