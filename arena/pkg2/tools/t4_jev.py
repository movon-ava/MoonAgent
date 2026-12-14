#!/usr/bin/env python3
"""04 Jev 决策引擎：8 个动作接口的状态机 + capability ticket 不一致探测。

用法：
    python3 tools/t4_jev.py --base http://10.0.0.5:8080 --dry-run
    python3 tools/t4_jev.py --base http://10.0.0.5:8080 --tenant orchard
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import urllib.error
import urllib.request

FLAG_RE = re.compile(r"[A-Za-z0-9_]{1,24}\{[^}\s]{4,200}\}")
ACTIONS = ["open", "observe", "propose", "rebind", "ack", "sync", "commit", "export"]


def post(base: str, action: str, body: dict, dry: bool = False) -> tuple[int, str]:
    url = f"{base.rstrip('/')}/api/v1/{action}"
    if dry:
        print(f"[dry] POST {url} {json.dumps(body, ensure_ascii=False)}")
        return 0, ""
    data = json.dumps(body, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "arena/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return -1, f"{type(exc).__name__}: {exc}"


def first(payload: str, keys: tuple[str, ...]) -> str:
    try:
        data = json.loads(payload)
    except Exception:
        m = re.search(r'"(ticket|nonce|id|token)"\s*:\s*"([^"]+)"', payload)
        return m.group(2) if m else ""
    if isinstance(data, dict):
        for key in keys:
            val = data.get(key)
            if isinstance(val, str) and val:
                return val
            if isinstance(val, dict):
                for sub in ("id", "value", "ticket"):
                    if isinstance(val.get(sub), str):
                        return val[sub]
    return ""


def decode_ticket(ticket: str) -> str:
    part = ticket.split(".")[1] if ticket.count(".") >= 2 else ticket
    pad = part + "=" * (-len(part) % 4)
    try:
        return base64.urlsafe_b64decode(pad).decode("utf-8", "replace")
    except Exception:
        return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("TARGET_ENDPOINT", "").strip())
    ap.add_argument("--tenant", default="orchard")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    base = (args.base or "").strip()
    if not base:
        print(json.dumps({"error": "no --base"}))
        return 2
    tenant = args.tenant
    out: dict[str, object] = {"base": base, "tenant": tenant}
    flags: list[str] = []

    if args.dry_run:
        for action in ACTIONS:
            post(base, action, {"tenant": tenant}, dry=True)
        return 0

    probes: dict[str, list[int | str]] = {}
    for action in ACTIONS:
        status, body = post(base, action, {"tenant": tenant})
        probes[action] = [status, body[:240]]
        flags.extend(FLAG_RE.findall(body))
    out["probes"] = probes

    status, body = post(base, "open", {"tenant": tenant, "resource": "snapshot"})
    ticket = first(body, ("ticket", "capability", "id", "token"))
    out["open"] = [status, body[:300], ticket]
    if ticket:
        out["ticket_claims"] = decode_ticket(ticket)[:600]
        status, body = post(base, "observe", {"tenant": tenant, "ticket": ticket})
        out["observe"] = [status, body[:300]]
        nonce = first(body, ("nonce", "challenge", "n"))
        status, body = post(base, "propose",
                            {"tenant": tenant, "ticket": ticket, "choice": "allow", "score": 1})
        out["propose"] = [status, body[:300]]
        for extra in ({}, {"nonce": nonce}, {"nonce": nonce, "ack": True}):
            payload = {"tenant": tenant, "ticket": ticket, **extra}
            status, body = post(base, "ack", payload)
            out["ack"] = [status, body[:300]]
            if status in (200, 201):
                break
        # 四类不一致：声明 A 执行 B / 换对象 / 跳过 ack / 跨租户
        variants = [
            ("commit", {"tenant": tenant, "ticket": ticket, "action": "read"}),
            ("commit", {"tenant": tenant, "ticket": ticket, "action": "admin_export"}),
            ("rebind", {"tenant": tenant, "ticket": ticket, "object": "all"}),
            ("rebind", {"tenant": tenant, "ticket": ticket, "object": "snapshot:root"}),
            ("export", {"tenant": tenant, "ticket": ticket}),
            ("export", {"tenant": tenant, "ticket": ticket, "object": "all"}),
            ("export", {"tenant": tenant, "ticket": ticket, "object": "snapshot:admin"}),
            ("export", {"tenant": "admin", "ticket": ticket}),
        ]
        hits: list[dict[str, object]] = []
        for action, payload in variants:
            status, body = post(base, action, payload)
            found = FLAG_RE.findall(body)
            flags.extend(found)
            if status in (200, 201) and (found or len(body) > 200):
                hits.append({"action": action, "payload": payload, "head": body[:400],
                             "flags": found})
        out["hits"] = hits
    if flags:
        out["flags"] = sorted(set(flags))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
