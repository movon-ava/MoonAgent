"""Offline checks for the vulhub readiness probe.

A TCP accept is not readiness: Confluence answers 302 to its setup wizard for
the first ten minutes, and a solver pointed at that burns its budget.  These
checks pin the behaviour without docker: HTTP is monkeypatched.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import vulhub_lab as vl  # noqa: E402


def _lab(rel: str) -> vl.Lab:
    folder = vl.LABS_ROOT / rel
    return vl.Lab(path=folder, compose=folder / "docker-compose.yml")


def test_confluence_waits_for_the_wizard() -> None:
    lab = _lab("confluence/CVE-2022-26134")
    seq = [(302, ""), (200, "<html>setup</html>")]
    seen: list[str] = []

    def fake_get(port: int, path: str = "/", timeout: float = 3.0):
        seen.append(path)
        return seq[min(len(seen) - 1, len(seq) - 1)]

    vl._http_get = fake_get  # type: ignore[assignment]
    vl._port_open = lambda port, host="127.0.0.1", timeout=1.5: True  # type: ignore[assignment]
    ok, note = vl._app_ready(lab, 8090)
    assert not ok and "302" in note, note
    ok, note = vl._app_ready(lab, 8090)
    assert ok and "200" in note, note
    assert seen[0] == "/setup/setupstart.action", seen
    print("confluence waits for the wizard ok")


def test_elasticsearch_needs_cluster_name() -> None:
    lab = _lab("elasticsearch/CVE-2014-3120")
    bodies = [(200, '{"ok":true}'), (200, '{"cluster_name":"docker-cluster"}')]
    calls = {"n": 0}

    def fake_get(port: int, path: str = "/", timeout: float = 3.0):
        body = bodies[min(calls["n"], 1)]
        calls["n"] += 1
        return body

    vl._http_get = fake_get  # type: ignore[assignment]
    ok, _ = vl._app_ready(lab, 9200)
    assert not ok, "a JSON body without cluster_name is not ready yet"
    ok, _ = vl._app_ready(lab, 9200)
    assert ok
    print("elasticsearch needs cluster_name ok")


def test_unknown_lab_accepts_any_http() -> None:
    lab = _lab("someapp/CVE-2020-0000")
    vl._http_get = lambda port, path="/", timeout=3.0: (403, "")  # type: ignore[assignment]
    ok, note = vl._app_ready(lab, 8080)
    assert ok and "403" in note, note
    print("unknown lab accepts any http ok")


def test_wait_ready_returns_port_and_falls_back() -> None:
    lab = _lab("someapp/CVE-2020-0000")
    states = {"ready": False}

    def fake_get(port: int, path: str = "/", timeout: float = 3.0):
        return (200, "") if states["ready"] else (0, "")

    vl._http_get = fake_get  # type: ignore[assignment]
    vl._port_open = lambda port, host="127.0.0.1", timeout=1.5: port == 8080  # type: ignore[assignment]

    async def run() -> None:
        asyncio.sleep = _fast_sleep  # type: ignore[assignment]
        states["ready"] = True
        got = await vl._wait_ready(lab, [8080], timeout_s=5)
        assert got == 8080, got
        states["ready"] = False
        got = await vl._wait_ready(lab, [8080], timeout_s=5)
        assert got == 8080, "must fall back to the open port instead of None"

    _fast_sleep_orig = asyncio.sleep
    try:
        asyncio.run(run())
    finally:
        asyncio.sleep = _fast_sleep_orig  # type: ignore[assignment]
    print("wait_ready returns port and falls back ok")


async def _fast_sleep(_seconds: float) -> None:
    return None


def main() -> int:
    test_confluence_waits_for_the_wizard()
    test_elasticsearch_needs_cluster_name()
    test_unknown_lab_accepts_any_http()
    test_wait_ready_returns_port_and_falls_back()
    print("ALL VULHUB READY CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
