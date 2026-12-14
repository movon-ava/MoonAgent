"""Rotate API keys for one relay so a dead or drained key cannot end a batch.

A relay such as ai.noxbin.com hands out several keys for the same model, and each
one dies in its own way: 401 (revoked), 402/429 (out of balance), 503
``NO_AVAILABLE_API_KEY_GROUP`` (its group is empty right now).  All of those mean
"this key is useless for a while, another one is probably fine", which is exactly
what this module encodes.

State lives in ``logs/keypool.json`` (gitignored) so that a restart does not march
back onto the key we just found dead.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "logs" / "keypool.json"

# How long a key stays out of rotation, by reason.  Auth failures are settled
# facts (a revoked key does not recover by waiting), but we still retry them
# eventually - operators do top up balances.
COOLDOWS = {
    "auth": 6 * 3600.0,
    "quota": 30 * 60.0,
    "group": 10 * 60.0,
    "rate": 5 * 60.0,
    "other": 10 * 60.0,
}

_LOCK = threading.Lock()


def _read_state() -> dict:
    if not STATE.exists():
        return {}
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(data: dict) -> None:
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError:
        pass  # rotation still works in memory for this process


def _tail(key: str) -> str:
    return key[-6:] if len(key) > 6 else key


def classify(status: int, body: str) -> str:
    """Map a failed call onto one of the cooldown reasons."""
    text = (body or "").lower()
    if status == 402 or any(word in text for word in ("insufficient", "balance", "quota", "余额", "欠费")):
        return "quota"
    if "no_available_api_key_group" in text or "no available api key group" in text:
        return "group"
    if status == 429 or "rate limit" in text:
        return "rate"
    if status in (401, 403) or "invalid_api_key" in text or "unauthorized" in text:
        return "auth"
    return "other"


def keys_for(provider: dict) -> list[str]:
    """All usable keys for a provider entry, primary first, deduplicated."""
    keys: list[str] = []
    raw = provider.get("api_keys")
    if isinstance(raw, list):
        keys.extend(str(item).strip() for item in raw if str(item).strip())
    primary = str(provider.get("api_key") or "").strip()
    if primary and primary not in keys:
        keys.insert(0, primary)
    return keys


def current_key(provider: dict, *, now: float | None = None) -> str:
    """The first key that is not cooling down (falls back to the first key)."""
    keys = keys_for(provider)
    if not keys:
        return ""
    name = str(provider.get("name") or "")
    stamp = time.time() if now is None else now
    with _LOCK:
        state = _read_state()
        entry = state.get(name) or {}
        for key in keys:
            if float((entry.get(key) or {}).get("until", 0.0) or 0.0) <= stamp:
                return key
    return keys[0]


def rotate(provider: dict, reason: str = "other", *, now: float | None = None) -> str:
    """Cool the failing key down and return the next healthy one ('' if none)."""
    keys = keys_for(provider)
    if not keys:
        return ""
    name = str(provider.get("name") or "")
    stamp = time.time() if now is None else now
    failed = current_key(provider, now=stamp)
    ttl = COOLDOWS.get(reason, COOLDOWS["other"])
    with _LOCK:
        state = _read_state()
        entry = state.setdefault(name, {})
        record = entry.setdefault(failed, {"fails": 0})
        record["fails"] = int(record.get("fails", 0)) + 1
        record["until"] = stamp + ttl
        record["reason"] = reason
        record["at"] = stamp
        _write_state(state)
    return current_key(provider, now=stamp)


def note_success(provider: dict, key: str) -> None:
    """A working key should not keep a stale failure record."""
    name = str(provider.get("name") or "")
    with _LOCK:
        state = _read_state()
        entry = state.get(name) or {}
        if key in entry:
            entry[key] = {"fails": 0, "until": 0.0, "reason": "ok", "at": time.time()}
            state[name] = entry
            _write_state(state)


def snapshot(provider: dict, *, now: float | None = None) -> list[dict]:
    """Read-only view for logs and the CLI."""
    stamp = time.time() if now is None else now
    state = _read_state().get(str(provider.get("name") or "")) or {}
    out = []
    for key in keys_for(provider):
        record = state.get(key) or {}
        until = float(record.get("until", 0.0) or 0.0)
        out.append(
            {
                "key": "…" + _tail(key),
                "healthy": until <= stamp,
                "reason": record.get("reason", ""),
                "fails": int(record.get("fails", 0) or 0),
                "cooldown_s": max(0, int(until - stamp)),
            }
        )
    return out


def reset(provider_name: str) -> None:
    with _LOCK:
        state = _read_state()
        state.pop(provider_name, None)
        _write_state(state)


def main() -> int:
    import argparse

    from backend.providers import load_store

    parser = argparse.ArgumentParser(description="inspect or reset the API key pool")
    parser.add_argument("provider", nargs="?")
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()

    store = load_store()
    providers = [p for p in store.get("providers", []) if isinstance(p, dict)]
    if args.provider:
        providers = [p for p in providers if p.get("name") == args.provider]
    if not providers:
        print("no such provider")
        return 2
    for provider in providers:
        if args.reset:
            reset(str(provider.get("name") or ""))
            print(f"{provider.get('name')}: state cleared")
            continue
        print(f"{provider.get('name')}:")
        for row in snapshot(provider):
            flag = "ok  " if row["healthy"] else "cool"
            print(f"  {flag} {row['key']:<10} fails={row['fails']:<2} {row['reason'] or '-'} {row['cooldown_s']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
