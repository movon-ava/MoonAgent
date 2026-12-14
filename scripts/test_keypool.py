"""Contract tests for the API key pool and its solver integration.

No network: the pool is pure bookkeeping, and the solver side is checked by
feeding real ``ModelHTTPError`` objects through ``_run_watched_with_retry`` with
the actual agent run replaced by a scripted stub.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pydantic_ai.exceptions import ModelHTTPError  # noqa: E402

from backend import keypool  # noqa: E402
from backend.agents import solver as solver_module  # noqa: E402

CHECKS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append(f"{'PASS' if ok else 'FAIL'} {name}{(' — ' + detail) if detail and not ok else ''}")
    if not ok:
        raise AssertionError(f"{name}: {detail}")


def provider(keys: list[str], name: str = "relay") -> dict[str, Any]:
    return {"name": name, "base_url": "https://relay.example/v1", "api_key": keys[0], "api_keys": keys}


def test_classify() -> None:
    check("401 is auth", keypool.classify(401, "") == "auth")
    check("402 is quota", keypool.classify(402, "") == "quota")
    check("429 balance text is quota", keypool.classify(429, "insufficient balance") == "quota")
    check("429 is rate", keypool.classify(429, "slow down") == "rate")
    check("group code", keypool.classify(503, '{"code":"NO_AVAILABLE_API_KEY_GROUP"}') == "group")
    check("403 json is auth", keypool.classify(403, '{"message":"invalid api key"}') == "auth")
    check("500 other", keypool.classify(500, "boom") == "other")


def test_rotation() -> None:
    tmp = Path(tempfile.mkdtemp()) / "keypool.json"
    with patch.object(keypool, "STATE", tmp):
        pool = provider(["sk-aaaaaaaaaa1", "sk-bbbbbbbbbb2"])
        check("first key is current", keypool.current_key(pool) == "sk-aaaaaaaaaa1")
        nxt = keypool.rotate(pool, "quota", now=1000.0)
        check("rotation moves to second", nxt == "sk-bbbbbbbbbb2", nxt)
        check("state persisted", tmp.exists())
        saved = json.loads(tmp.read_text(encoding="utf-8"))["relay"]
        check("cooling record", saved["sk-aaaaaaaaaa1"]["reason"] == "quota")
        check(
            "cooldown length",
            saved["sk-aaaaaaaaaa1"]["until"] == 1000.0 + keypool.COOLDOWS["quota"],
            str(saved),
        )
        check("still cooling -> second", keypool.current_key(pool, now=1001.0) == "sk-bbbbbbbbbb2")
        nxt2 = keypool.rotate(pool, "auth", now=1002.0)
        check("all cooling falls back to first", nxt2 == "sk-aaaaaaaaaa1", nxt2)
        keypool.note_success(pool, "sk-aaaaaaaaaa1")
        check("success clears cooldown", keypool.current_key(pool, now=1003.0) == "sk-aaaaaaaaaa1")
        rows = keypool.snapshot(pool, now=1003.0)
        check("snapshot length", len(rows) == 2, str(rows))
        check("snapshot masks keys", all(len(row["key"]) <= 7 for row in rows), str(rows))


def test_single_key() -> None:
    tmp = Path(tempfile.mkdtemp()) / "keypool.json"
    with patch.object(keypool, "STATE", tmp):
        pool = provider(["sk-only000001"])
        nxt = keypool.rotate(pool, "auth", now=5.0)
        check("single key rotates onto itself", nxt == "sk-only000001", nxt)
        nxt2 = keypool.rotate(pool, "auth", now=6.0)
        check("never empty", nxt2 == "sk-only000001", nxt2)


class FakeSolver:
    """Only the attributes ``_run_watched_with_retry`` actually touches."""

    agent_name = "lab/model"
    model_spec = "relay/deepseek-v4.1-flash"
    meta = type("Meta", (), {"name": "lab"})()

    def __init__(self, failures: list[Exception]) -> None:
        self.failures = list(failures)
        self.rotated: list[str] = []
        self.events: list[str] = []
        self.tracer = self

    # tracer stub
    def event(self, name: str, **_: Any) -> None:
        self.events.append(name)

    # stubs bound as methods below
    def _touch(self) -> None:
        """Silence watchdog heartbeat (the real solver's is a monotonic stamp)."""
        self.heartbeats = getattr(self, "heartbeats", 0) + 1

    def _rotate_key(self, reason: str) -> bool:
        self.rotated.append(reason)
        return True

    async def _run_watched(self, run_once: Any) -> Any:
        return await run_once(), None


class _FastAsyncio:
    """Stand-in so retry delays do not cost real seconds in the test."""

    @staticmethod
    async def sleep(_seconds: float) -> None:
        await asyncio.sleep(0)


async def _drive(failures: list[Exception], rotate_ok: bool = True) -> FakeSolver:
    fake = FakeSolver(failures)
    if not rotate_ok:

        def no_rotate(reason: str) -> bool:
            fake.rotated.append(reason)
            return False

        fake._rotate_key = no_rotate  # type: ignore[method-assign]

    async def run_once() -> str:
        if fake.failures:
            raise fake.failures.pop(0)
        return "done"

    with patch.object(solver_module, "asyncio", _FastAsyncio):
        result, _reason = await solver_module.Solver._run_watched_with_retry(fake, run_once)
    fake.final = result[0] if isinstance(result, tuple) else result  # type: ignore[attr-defined]
    return fake


def test_solver_rotation() -> None:
    dead = ModelHTTPError(402, "deepseek-v4.1-flash", "insufficient balance")
    fake = asyncio.run(_drive([dead]))
    check("402 rotates instead of retrying", fake.rotated == ["quota"], str(fake.rotated))
    check("run continued after rotation", getattr(fake, "final", None) == "done")

    unauth = ModelHTTPError(401, "deepseek-v4.1-flash", '{"code":"INVALID_API_KEY"}')
    fake = asyncio.run(_drive([unauth]))
    check("401 rotates", fake.rotated == ["auth"], str(fake.rotated))

    flaky = ModelHTTPError(503, "deepseek-v4.1-flash", "upstream hiccup")
    fake = asyncio.run(_drive([flaky], rotate_ok=False))
    check("plain 503 is not a key failure", fake.rotated == [], str(fake.rotated))
    check("plain 503 still finishes via retry", getattr(fake, "final", None) == "done")


def main() -> int:
    test_classify()
    test_rotation()
    test_single_key()
    test_solver_rotation()
    for line in CHECKS:
        print(line)
    print(f"\n{len(CHECKS)} checks, all passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
