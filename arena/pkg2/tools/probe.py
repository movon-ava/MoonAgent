#!/usr/bin/env python3
"""对已发现参数做低影响探测：回显、模板求值、SQL 报错、路径穿越。

只做最小验证，不做爆破、不写文件、不执行系统命令。
"""

import argparse
import json
import os
import random
import re
import string
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from fingerprint import SSL_CTX, UA, fetch

SQL_ERRORS = re.compile(
    r"(SQL syntax|sqlite3?\.|MySQL|PostgreSQL|ORA-\d|SQLSTATE|Unclosed quotation|"
    r"syntax error|Sequelize|Prisma|sqlalchemy|JDBC|ODBC)", re.I)
TRAVERSAL_MARK = "root:x:0:0:"
SKIP_NAMES = {"password", "passwd", "pwd", "csrf", "csrf_token", "_token", "submit",
              "remember_me", "captcha", "code", "file"}


def rand_token(n=8):
    return "awd" + "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(n))


def request(url, method, data=None, timeout=8):
    headers = {"User-Agent": UA}
    body = None
    if method == "POST":
        body = urllib.parse.urlencode(data or {}).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
            return resp.status, resp.read(200000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(20000).decode("utf-8", "replace") if hasattr(exc, "read") else ""
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)


def replace_param(url, name, value):
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    replaced = False
    for i, (key, _old) in enumerate(query):
        if key == name:
            query[i] = (key, value)
            replaced = True
    if not replaced:
        query.append((name, value))
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path,
                                    urllib.parse.urlencode(query), parsed.fragment))


def test_param(base, param):
    name = param["name"]
    if name.lower() in SKIP_NAMES or not name:
        return []
    url = param["url"]
    method = param.get("method", "GET").upper()
    if method not in ("GET", "POST"):
        return []
    original = param.get("sample", "")
    signals = []

    if method == "GET":
        def send(value):
            return request(replace_param(url, name, value), "GET")
    else:
        def send(value):
            return request(url, "POST", {name: value})

    status0, body0 = send(original)
    token = rand_token()
    status, body = send(token)
    if status is not None and token in body:
        signals.append({"type": "reflection", "param": name, "url": url,
                        "method": method, "evidence": token})

    for payload in ("{{7*7}}", "${7*7}", "<%= 7*7 %>", "#{7*7}"):
        status, body = send(payload)
        if status is not None and "49" in body and "49" not in body0:
            signals.append({"type": "template_eval", "param": name, "url": url,
                            "method": method, "payload": payload,
                            "evidence": body[:240]})

    for payload in ("'", '"', "')"):
        status, body = send(payload)
        match = SQL_ERRORS.search(body or "")
        if match:
            signals.append({"type": "sql_error", "param": name, "url": url,
                            "method": method, "payload": payload,
                            "evidence": match.group(0)})
            break

    if re.search(r"(file|path|page|doc|template|download|url|src|include)", name, re.I):
        for payload in ("../../../../etc/passwd", "..%2f..%2f..%2f..%2fetc%2fpasswd"):
            status, body = send(payload)
            if status is not None and TRAVERSAL_MARK in body:
                signals.append({"type": "path_traversal", "param": name, "url": url,
                                "method": method, "payload": payload,
                                "evidence": TRAVERSAL_MARK})
                break
    return signals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="", help="surface.json；默认 OUTPUT_DIR/surface.json")
    parser.add_argument("--out", default="")
    parser.add_argument("--max-params", type=int, default=40)
    args = parser.parse_args()

    out_dir = Path(os.environ.get("OUTPUT_DIR", "/workspace/output"))
    path = Path(args.input) if args.input else out_dir / "surface.json"
    if not path.exists():
        print(f"缺少 {path}，先运行 discover.py", file=sys.stderr)
        return 2
    data = json.loads(path.read_text(encoding="utf-8"))

    results = []
    total = 0
    for target in data["targets"]:
        slot = target.get("slot", "?")
        signals = []
        seen = set()
        for param in target.get("params", []):
            key = (param.get("method"), param.get("url"), param.get("name"))
            if key in seen:
                continue
            seen.add(key)
            if total >= args.max_params:
                break
            total += 1
            found = test_param(target["base"], param)
            signals.extend(found)
            if found:
                print(f"[{slot}] {param['name']} @ {param['url']} -> "
                      f"{','.join(s['type'] for s in found)}", file=sys.stderr)
        results.append({"slot": slot, "base": target["base"], "signals": signals})

    out_path = Path(args.out) if args.out else out_dir / "signals.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"count": len(results), "targets": results},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"path": str(out_path),
                      "signals": sum(len(r["signals"]) for r in results)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
