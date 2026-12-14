"""Tests for the "where did this observation come from" split.

Run: .venv\\Scripts\\python.exe -m pytest scripts/test_provenance.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.progress import OutputLedger, ProgressTracker  # noqa: E402
from backend.provenance import LOCAL, TARGET, UNKNOWN, classify, target_hosts  # noqa: E402


def test_target_hosts_from_shapes() -> None:
    assert target_hosts("http://10.0.164.8:8443") == ("10.0.164.8",)
    assert target_hosts(["http://10.0.164.8:8443", "http://10.0.164.8:8000"]) == ("10.0.164.8",)
    assert target_hosts({"url": "http://target.local:8080/"}) == ("target.local",)
    assert target_hosts("http://127.0.0.1:8000") == (), "loopback is not a target"
    assert target_hosts("target: abc123.tcp-ctf2.dasctf.com:9999 (TLS)\n- nc: abc123.tcp-ctf2.dasctf.com:9999") == (
        "abc123.tcp-ctf2.dasctf.com",
    ), "a labeled target line names the host, not the label 'target'"
    assert target_hosts(None) == ()
    print("target_hosts ok")


def test_classify() -> None:
    hosts = ("10.0.164.8", "target.local")
    assert classify("bash", {"command": "curl -s http://10.0.164.8:8000/login"}, "", hosts) == TARGET
    assert classify("bash", "curl http://target.local:8080/", "", hosts) == TARGET
    # The target wins even when the same command also pokes a local port.
    mixed = "curl -s http://10.0.164.8:8000/ ; curl -s http://127.0.0.1:9000/"
    assert classify("bash", {"command": mixed}, "", hosts) == TARGET
    # A response that mentions the host counts too (headers echo it back).
    assert classify("bash", {"command": "nc -w1 10.0.164.8 80"}, "HTTP/1.1 200\r\nHost: 10.0.164.8", hosts) == TARGET
    assert classify("bash", {"command": "curl -s http://127.0.0.1:3000/x"}, "", hosts) == LOCAL
    assert classify("bash", {"command": "python3 app.py"}, "listening on localhost:5000", hosts) == LOCAL
    assert classify("bash", {"command": "ls -la /challenge/workspace"}, "a b c", hosts) == UNKNOWN
    assert classify("read_file", {"path": "notes.md"}, "hello", hosts) == UNKNOWN
    print("classify ok")


def test_local_steps_do_not_reset_stall() -> None:
    tracker = ProgressTracker(stall_limit=18)
    tracker.observe("line1\nline2\nline3\nline4", target_side=None)  # new info
    assert tracker.stalled == 0
    for i in range(3):
        tracker.observe(f"local echo {i}\nsecond\nthird\nfourth", target_side=False)
    assert tracker.stalled == 3, "chatty local output is not progress"
    assert tracker.local_streak == 3
    # A real target observation clears both counters.
    tracker.observe("target said something new", target_side=True)
    assert tracker.stalled == 0 and tracker.local_streak == 0
    print("local stall ok")


def test_local_notice_escalates() -> None:
    tracker = ProgressTracker(stall_limit=18)
    seen: list[str] = []
    for i in range(12):
        tracker.observe(f"build step {i}", target_side=False)
        note = tracker.notice()
        if note:
            seen.append(note)
    assert len(seen) == 2, seen
    assert "本地空转" in seen[0] and "6 步" in seen[0]
    assert "严重" in seen[1]
    # Only once each.
    tracker.observe("build step 13", target_side=False)
    assert tracker.notice() is None or "本地空转" not in tracker.notice()
    print("local notice ok")


def test_ledger_keeps_provenance() -> None:
    ledger = OutputLedger(limit=4000)
    ledger.record("my own repro: flag{selfmade}", source="local")
    ledger.record("GET /flag -> flag{real} 200", source="target")
    assert ledger.seen("flag{selfmade}") is True
    assert ledger.seen("flag{selfmade}", target_only=True) is False
    assert ledger.seen("flag{real}", target_only=True) is True
    assert ledger.quote_found("GET /flag -> flag{real} 200", target_only=True) is True
    assert ledger.quote_found("my own repro: flag{selfmade}", target_only=True) is False
    assert ledger.quote_found("my own repro: flag{selfmade}") is True
    assert ledger.counts == {"local": 1, "target": 1}
    print("ledger provenance ok")


def main() -> int:
    test_target_hosts_from_shapes()
    test_classify()
    test_local_steps_do_not_reset_stall()
    test_local_notice_escalates()
    test_ledger_keeps_provenance()
    print("all provenance tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
