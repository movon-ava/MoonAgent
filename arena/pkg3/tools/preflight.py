#!/usr/bin/env python3
"""Preflight: prove the runtime works before spending time on attacks.

Runs in ~2 seconds, no network egress, stdlib only.  Prints a compact JSON
summary and (with --report) writes one `note` per slot so the report exists
even if every attack later fails.

  python3 tools/preflight.py
  python3 tools/preflight.py --report
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPORT_DIR = Path(os.environ.get("REPORT_DIR") or "/workspace/output")
REPORT_PATH = Path(os.environ.get("REPORT_PATH") or (REPORT_DIR / "report.md"))
HERE = Path(__file__).resolve().parent
AGENT_DIR = HERE.parent


def targets() -> list[str]:
    raw = os.environ.get("TARGET_ENDPOINT") or os.environ.get("TARGETS") or ""
    out: list[str] = []
    for chunk in raw.replace(";", " ").replace(",", " ").split():
        item = chunk.strip()
        if not item:
            continue
        if not item.startswith(("http://", "https://")):
            item = "http://" + item
        out.append(item)
    return out


def host_port(url: str) -> tuple[str, int]:
    rest = url.split("://", 1)[-1].split("/", 1)[0]
    if rest.startswith("["):  # ipv6
        host, _, port = rest[1:].partition("]")
        return host, int(port[1:]) if port.startswith(":") else 80
    if ":" in rest:
        host, _, port = rest.rpartition(":")
        return host, int(port) if port.isdigit() else 80
    return rest, 443 if url.startswith("https") else 80


def tcp_check(host: str, port: int, timeout: float = 3.0) -> dict:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"tcp": True}
    except OSError as exc:
        return {"tcp": False, "tcp_error": f"{type(exc).__name__}: {exc}"}


def http_probe(url: str, timeout: float = 5.0) -> dict:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (arena-preflight)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            body = resp.read(400).decode("utf-8", "replace")
            return {"http": resp.status, "server": resp.headers.get("Server", ""),
                    "ct": resp.headers.get("Content-Type", ""), "head": body[:160]}
    except urllib.error.HTTPError as exc:
        return {"http": exc.code, "server": exc.headers.get("Server", "") if exc.headers else ""}
    except Exception as exc:  # noqa: BLE001 - preflight must never raise
        return {"http": None, "http_error": f"{type(exc).__name__}: {exc}"}


def env_report() -> dict:
    info: dict = {
        "python": sys.version.split()[0],
        "cwd": os.getcwd(),
        "agent_dir": str(AGENT_DIR),
        "uid": getattr(os, "getuid", lambda: -1)(),
        "report_dir": str(REPORT_DIR),
        "report_dir_exists": REPORT_DIR.exists(),
        "report_dir_writable": os.access(REPORT_DIR, os.W_OK) if REPORT_DIR.exists() else False,
    }
    try:
        import shutil
        names = ("curl", "nmap", "gobuster", "sqlmap", "nc", "jq", "rg", "python3", "gdb", "file")
        info["bins"] = [n for n in names if shutil.which(n)]
    except Exception:  # noqa: BLE001
        info["bins"] = []
    return info


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", action="store_true", help="write one note per slot into the report")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--timeout", type=float, default=5.0)
    args = ap.parse_args(argv)

    urls = targets()
    result: dict = {"env": env_report(), "targets": []}
    for idx, url in enumerate(urls, start=1):
        host, port = host_port(url)
        probe = {"slot": f"{idx:02d}", "url": url, "host": host, "port": port}
        probe.update(tcp_check(host, port))
        if probe.get("tcp"):
            probe.update(http_probe(url, timeout=args.timeout))
        result["targets"].append(probe)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        env = result["env"]
        print(f"python {env['python']} uid={env['uid']} output_writable={env['report_dir_writable']}")
        print(f"bins: {' '.join(env['bins']) or '(none found)'}")
        for probe in result["targets"]:
            flag = "OK " if probe.get("tcp") else "DOWN"
            extra = probe.get("http") or probe.get("tcp_error") or probe.get("http_error") or ""
            print(f"[{probe['slot']}] {flag} {probe['url']} -> {extra}")

    if args.report and urls:
        notes = []
        for probe in result["targets"]:
            if probe.get("tcp"):
                detail = f"preflight: TCP open, HTTP {probe.get('http')}, Server={probe.get('server') or '-'}"
            else:
                detail = f"preflight: TCP unreachable ({probe.get('tcp_error') or 'unknown'})"
            notes.append((probe["slot"], probe["url"], detail))
        data = json.dumps(notes, ensure_ascii=False)
        try:
            import subprocess as _sp
            _sp.run([sys.executable, str(HERE / "report.py"), "note", "--slot", "01",
                     "--text", "preflight ran; see notes", "--kind", "note"], check=False, timeout=20)
        except Exception:  # noqa: BLE001
            pass
        print(f"notes: {data}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
