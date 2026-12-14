"""Offline checks for the TSec adapter and runner (no network, no credentials).

    .\\.venv\\Scripts\\python.exe scripts\\test_tsec.py

The platform is not reachable from here, so everything that would touch the SDK
is replaced by a fake that raises the same exceptions the real client does. What
we can pin down offline is exactly what matters: the judge strings we hand the
model must classify back into the right verdict, and the runner must materialize
a challenge directory our prompt builder accepts.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tsec_benchmark import (  # noqa: E402
    Challenge,
    DuplicateSubmit,
    InvalidState,
    SubmitResult,
    TSecError,
    VpnCheckError,
)

from backend.tsec import TSecClient, describe, guess_category, render_briefing  # noqa: E402
from backend.verdict import Verdict, classify  # noqa: E402

checks = 0
failures: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    global checks
    checks += 1
    if condition:
        print(f"  ok  {name}")
        return
    failures.append(f"{name}: {detail}")
    print(f"  FAIL {name} {detail}")


def load_runner():
    """Import scripts/tsec_run.py without making scripts a package."""
    path = ROOT / "scripts" / "tsec_run.py"
    spec = importlib.util.spec_from_file_location("tsec_runner_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeSDK:
    """Same surface as tsec_benchmark.TSecBenchmark.submit_flag, scripted."""

    def __init__(self, behavior):
        self.behavior = behavior
        self.calls: list[tuple[str, str]] = []

    def submit_flag(self, code: str, flag: str) -> SubmitResult:
        self.calls.append((code, flag))
        action = self.behavior(flag)
        if isinstance(action, Exception):
            raise action
        return action

    def list_challenges(self):
        return []

    def close(self):
        return None


def submit(behavior, flag: str) -> tuple[str, bool, TSecClient]:
    client = TSecClient("http://benchmark.invalid", "token")
    client._sdk = FakeSDK(behavior)
    display, confirmed = asyncio.run(client.submit("SAMPLE-001", flag))
    return display, confirmed, client


def test_category_guess() -> None:
    print("guess_category")
    check("web by keyword", guess_category("一个登录后台，试试 SQL 注入") == "web")
    check("pwn by keyword", guess_category("栈溢出 ret2libc") == "pwn")
    check("reverse by keyword", guess_category("APK 逆向") == "reverse")
    check("crypto by keyword", guess_category("RSA 小公钥指数") == "crypto")
    check("misc fallback", guess_category("给你一个流量包") == "misc")
    check("empty", guess_category("") == "misc")


def test_render_briefing() -> None:
    print("render_briefing")
    multi = Challenge(
        "SAMPLE-002", "hard", 3, 500, 2, 0, False,
        description="web", container_addr=["10.0.0.1:8080", "10.0.0.1:22"],
        container_status="available",
    )
    text = render_briefing(multi, ["10.0.0.1:8080", "10.0.0.1:22"])
    check("mentions multi-flag", "2 个 flag" in text)
    check("mentions vpn", "VPN" in text)
    check("lists both addrs", "10.0.0.1:22" in text and "10.0.0.1:8080" in text)

    attachment = Challenge("SAMPLE-003", "easy", 1, 100, 1, 0, False, description="misc")
    text = render_briefing(attachment, [])
    check("no-container says attachment", "附件" in text and "不要扫端口" in text)

    listing = describe([multi, attachment])
    check("describe marks progress", "0/2 flags" in listing and "SAMPLE-002" in listing)


def test_submit_mapping() -> None:
    print("submit -> verdict")
    accepted = SubmitResult(True, 100, 100, 1, 2, 0)
    display, confirmed, client = submit(lambda _f: accepted, "flag{a}")
    check("correct display", display.startswith("CORRECT"), display)
    check("correct confirmed", confirmed is True)
    check("correct count cached", client.correct_flags["SAMPLE-001"] == 1)
    check("classifies CORRECT", classify(display) == Verdict.CORRECT)

    rejected = SubmitResult(False, 0, 100, 1, 2, None)
    display, confirmed, _ = submit(lambda _f: rejected, "flag{wrong}")
    check("wrong display", display.startswith("INCORRECT"), display)
    check("wrong not confirmed", confirmed is False)
    check("classifies WRONG", classify(display) == Verdict.WRONG, display)

    display, confirmed, _ = submit(
        lambda _f: DuplicateSubmit("duplicate submit", status_code=409), "flag{a}"
    )
    check("duplicate is confirmed", confirmed is True)
    check("duplicate display", display.startswith("ALREADY SOLVED"), display)
    check("duplicate classifies CORRECT", classify(display) == Verdict.CORRECT)

    display, confirmed, _ = submit(
        lambda _f: InvalidState("max active challenges", status_code=409), "flag{a}"
    )
    check("invalid state display", display.startswith("PAUSED"), display)
    check("invalid state not confirmed", confirmed is False)
    check("invalid state classifies PAUSED", classify(display) == Verdict.PAUSED, display)

    display, confirmed, _ = submit(lambda _f: VpnCheckError("vpn down"), "flag{a}")
    check("vpn display", display.startswith("UNGRADED"), display)
    check("vpn classifies UNGRADED", classify(display) == Verdict.UNGRADED, display)

    display, confirmed, _ = submit(lambda _f: TSecError("boom"), "flag{a}")
    check("generic error UNGRADED", display.startswith("UNGRADED"), display)
    check("generic error not confirmed", confirmed is False)
    check("generic error classifies UNGRADED", classify(display) == Verdict.UNGRADED, display)


def test_runner_materializes_challenge() -> None:
    print("runner challenge dir")
    runner = load_runner()
    challenge = Challenge(
        "SAMPLE-004", "medium", 2, 300, 1, 0, False,
        description="一个带登录框的网站，flag 在管理员后台",
        container_addr=["10.1.2.3:8080"],
        container_status="available",
    )
    meta = runner.build_meta(challenge, ["10.1.2.3:8080"])
    check("category guessed", meta.category == "web", meta.category)

    with tempfile.TemporaryDirectory() as tmp:
        runner.WORK_DIR = Path(tmp)
        folder = runner.write_challenge_dir(challenge, meta, ["10.1.2.3:8080"])
        check("metadata written", (folder / "metadata.yml").is_file())
        check("distfiles dir", (folder / "distfiles").is_dir())
        check("briefing written", (folder / "tsec-briefing.txt").is_file())

        from backend.prompts import ChallengeMeta

        reloaded = ChallengeMeta.from_yaml(folder / "metadata.yml")
        check("name survives", reloaded.name == "SAMPLE-004")
        check("category survives", reloaded.category == "web")
        check("value survives", reloaded.value == 300)
        check("container flag", reloaded.has_container is True)
        check("connection_info", "10.1.2.3:8080" in reloaded.connection_info)
        check("description keeps chinese", "管理员后台" in reloaded.description)


def test_memory_is_reset_per_batch() -> None:
    """A new batch must not inherit the previous batch's notes.

    The marker used to hold the container address only. The platform hands the
    same address back to the next batch, so a rerun kept notes written against
    the earlier instance — complete with dead IPs and a rejected ``flag{...}`` —
    and the trace auditor flagged 7 of 9 challenges as ``stale`` on 2026-11-18.
    """
    print("per-batch memory reset")
    from backend import memory

    runner = load_runner()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work"
        notes = Path(tmp) / "memory"
        archive = notes / "_archive"
        saved = (runner.WORK_DIR, runner.BATCH_ID, runner.ARCHIVE_DIR, memory.MEM_DIR, memory.MEM_DIR)
        runner.WORK_DIR, runner.BATCH_ID, runner.ARCHIVE_DIR = work, "batch-a", archive
        memory.MEM_DIR = notes
        try:
            # First sighting: nothing to clear, marker records the batch.
            runner.reset_stale_memory("b-01", ["10.0.0.5:8080"])
            marker = work / "b-01" / ".instance"
            check("marker records batch + address", marker.read_text() == "batch-a|10.0.0.5:8080")

            memory.note("b-01", "plan", "扫 10.0.0.5 的 8080")
            # Same batch (a later round / the revisit sweep): notes must survive.
            runner.reset_stale_memory("b-01", ["10.0.0.5:8080"])
            check(
                "a second round in the same batch keeps the notes",
                memory.path_for("b-01").exists() and memory.digest("b-01") != "",
            )
            check("nothing archived yet", not archive.exists() or not any(archive.iterdir()))

            # New batch, same address: this is the 2026-11-18 case.
            runner.BATCH_ID = "batch-b"
            runner.reset_stale_memory("b-01", ["10.0.0.5:8080"])
            digest = memory.digest("b-01")
            check(
                "a new batch demotes the old notes to an untrusted quote",
                " prev]" in digest and "转述" in digest,
                digest,
            )
            check(
                "no live line from the previous batch survives",
                all("prev]" in line for line in digest.splitlines() if line.strip()),
                digest,
            )
            check("the old notes were archived", any(archive.glob("b-01-*.md")))

            # --keep-memory: keep the notes, but still claim the batch.
            memory.note("b-01", "plan", "继续用 10.0.0.5")
            runner.BATCH_ID = "batch-c"
            runner.reset_stale_memory("b-01", ["10.0.0.5:8080"], keep=True)
            check("--keep-memory preserves the notes", "继续用 10.0.0.5" in memory.digest("b-01"))
            check("--keep-memory still rewrites the marker", marker.read_text() == "batch-c|10.0.0.5:8080")

            # A legacy marker (bare address, written before batch ids) is stale
            # on first sight, so the 11-18 leftovers get archived exactly once.
            memory.clear("b-02")
            memory.note("b-02", "fail", "旧实例 flag 已被判错")
            (work / "b-02").mkdir(parents=True, exist_ok=True)
            (work / "b-02" / ".instance").write_text("10.0.0.9:22", encoding="utf-8")
            runner.BATCH_ID = "batch-d"
            runner.reset_stale_memory("b-02", ["10.0.0.9:22"])
            check("a pre-batch-id marker is treated as stale", archive.exists() and len(list(archive.glob("b-02-*.md"))) >= 1)

            # Same batch, different container: the address is enough to reset.
            memory.note("b-02", "plan", "旧容器 10.0.0.9")
            runner.reset_stale_memory("b-02", ["10.0.0.10:22"])
            live = [
                line
                for line in memory.digest("b-02").splitlines()
                if line.strip() and "prev]" not in line
            ]
            check(
                "a new address resets even inside one batch",
                not any("旧容器 10.0.0.9" in line for line in live),
                "\n".join(live),
            )
        finally:
            runner.WORK_DIR, runner.BATCH_ID, runner.ARCHIVE_DIR = saved[0], saved[1], saved[2]
            memory.MEM_DIR = saved[3]


def main() -> int:
    test_category_guess()
    test_render_briefing()
    test_submit_mapping()
    test_runner_materializes_challenge()
    test_memory_is_reset_per_batch()
    print(f"\n{checks - len(failures)}/{checks} checks passed")
    for failure in failures:
        print(f"  !! {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
