"""Checks for scripts/agent_registry.py (the anti-re-spawn ledger).

Run: python -m pytest scripts/test_agent_registry.py -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import agent_registry as reg  # noqa: E402


@pytest.fixture()
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "agents.json"
    monkeypatch.setenv(reg.STATE_ENV, str(path))
    return path


def run(*argv) -> int:
    return reg.main([str(item) for item in argv])


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def adopt_reviewer(path: Path, agent_id: str = "rev-1", title: str = "审核方案") -> None:
    assert run("spawn-request", "--role", "reviewer", "--reason", "槽位为空") == 0
    permit = read(path)["permits"][-1]["id"]
    assert (
        run(
            "adopt",
            "--role",
            "reviewer",
            "--agent-id",
            agent_id,
            "--permit",
            permit,
            "--title",
            title,
        )
        == 0
    )


# 1. assign 两次返回同一 id -------------------------------------------------
def test_assign_reuses_the_same_slot(ledger):
    adopt_reviewer(ledger, "rev-1")
    assert run("assign", "--role", "reviewer") == 0
    assert run("assign", "--role", "reviewer") == 0
    slots = read(ledger)["slots"]
    assert len([s for s in slots if s["role"] == "reviewer"]) == 1


def test_assign_without_slot_asks_for_a_permit(ledger, capsys):
    assert run("assign", "--role", "extractor") == reg.EXIT_NEEDS_PERMIT
    assert "spawn-request" in capsys.readouterr().err


# 2. 没有退役证据不能申请新槽位 ---------------------------------------------
def test_spawn_request_is_refused_while_a_slot_is_live(ledger):
    adopt_reviewer(ledger, "rev-1")
    assert (
        run("spawn-request", "--role", "reviewer", "--reason", "想开一个新的")
        == reg.EXIT_NEEDS_PERMIT
    )
    assert len(read(ledger)["permits"]) == 1  # only the first one


def test_spawn_request_requires_a_reason(ledger):
    assert run("spawn-request", "--role", "reviewer", "--reason", "  ") == reg.EXIT_USAGE


def test_permit_is_single_use(ledger):
    adopt_reviewer(ledger, "rev-1")
    assert run("retire", "--role", "reviewer", "--reason", "上下文已满 92%") == 0
    assert run("spawn-request", "--role", "reviewer", "--reason", "上一代读不动") == 0
    permits = read(ledger)["permits"]
    new, old = permits[-1]["id"], permits[0]["id"]
    assert (
        run("adopt", "--role", "reviewer", "--agent-id", "rev-2", "--permit", new) == 0
    )
    assert (
        run("adopt", "--role", "reviewer", "--agent-id", "rev-3", "--permit", new)
        == reg.EXIT_NEEDS_PERMIT
    )
    assert old != new
    generations = [s["generation"] for s in read(ledger)["slots"] if s["role"] == "reviewer"]
    assert generations == [1, 2]


def test_retire_needs_a_reason_and_the_right_id(ledger):
    adopt_reviewer(ledger, "rev-1")
    assert run("retire", "--role", "reviewer", "--reason", " ") == reg.EXIT_USAGE
    assert (
        run("retire", "--role", "reviewer", "--agent-id", "someone-else", "--reason", "x")
        == reg.EXIT_USAGE
    )
    assert run("retire", "--role", "reviewer", "--reason", "读不动") == 0


# 3. 三个活跃槽位 -> audit 报并发超限 --------------------------------------
def test_audit_flags_concurrency_over_the_cap(ledger):
    for role in ("reviewer", "extractor", "researcher"):
        assert run("spawn-request", "--role", role, "--reason", "空槽位") == 0
        permit = read(ledger)["permits"][-1]["id"]
        assert (
            run(
                "adopt", "--role", role, "--agent-id", f"{role}-1", "--permit", permit,
                "--title", f"{role} 任务",
            )
            == 0
        )
    assert run("audit") == reg.EXIT_VIOLATION
    findings = reg.audit_findings(read(ledger))
    assert any("同时活跃 3" in f for f in findings)


def test_audit_flags_two_live_slots_for_one_role(ledger):
    state = read(ledger) if ledger.exists() else {
        "version": 1, "limits": dict(reg.LIMITS), "slots": [], "permits": [], "daily": {},
    }
    state["slots"] = [
        {"role": "reviewer", "agent_id": "a", "generation": 1, "status": "inactive",
         "title": "审核 pwn", "project": "pwn", "tokens": 0},
        {"role": "reviewer", "agent_id": "b", "generation": 1, "status": "inactive",
         "title": "审核 skills", "project": "skills", "tokens": 0},
    ]
    reg.save_state(state)
    findings = reg.audit_findings(read(ledger))
    assert any("2 个未退役槽位" in f for f in findings)


# 4. 预算上限 ---------------------------------------------------------------
def test_task_budget_is_enforced(ledger):
    adopt_reviewer(ledger, "rev-1")
    assert run("record", "--role", "reviewer", "--tokens", 1_500_000) == 0
    assert run("record", "--role", "reviewer", "--tokens", 900_000) == reg.EXIT_BUDGET
    assert read(ledger)["slots"][0]["tokens"] == 1_500_000


def test_supervisor_gets_the_wider_ceiling(ledger):
    assert run("spawn-request", "--role", "supervisor", "--reason", "空槽位") == 0
    permit = read(ledger)["permits"][-1]["id"]
    assert (
        run("adopt", "--role", "supervisor", "--agent-id", "sup-1", "--permit", permit,
            "--title", "监督跑批") == 0
    )
    assert run("record", "--role", "supervisor", "--tokens", 3_000_000) == 0
    assert run("record", "--role", "supervisor", "--tokens", 1_100_000) == reg.EXIT_BUDGET


def test_daily_budget_is_enforced(ledger):
    adopt_reviewer(ledger, "rev-1")
    assert run("record", "--role", "reviewer", "--tokens", 1_900_000) == 0
    assert run("retire", "--role", "reviewer", "--reason", "满") == 0
    assert run("spawn-request", "--role", "reviewer", "--reason", "换人") == 0
    permit = read(ledger)["permits"][-1]["id"]
    assert (
        run("adopt", "--role", "reviewer", "--agent-id", "rev-2", "--permit", permit,
            "--title", "第二轮") == 0
    )
    assert run("record", "--role", "reviewer", "--tokens", 1_500_000) == 0
    # 1.9M + 1.5M = 3.4M ok; a further 4.7M would cross the 8M day cap
    assert run("record", "--role", "reviewer", "--tokens", 4_700_000) == reg.EXIT_BUDGET


# 5. 近似任务检测 -----------------------------------------------------------
def test_audit_flags_near_duplicate_titles(ledger):
    state = {
        "version": 1, "limits": dict(reg.LIMITS), "permits": [], "daily": {},
        "slots": [
            {"role": "reviewer", "agent_id": "r1", "generation": 1, "status": "retired",
             "title": "审核 pwn harness 方案", "project": "pwn", "tokens": 0,
             "started": reg._now()},
            {"role": "reviewer", "agent_id": "r2", "generation": 1, "status": "inactive",
             "title": "审核 pwn harness 方案 v2", "project": "pwn", "tokens": 0,
             "started": reg._now()},
        ],
    }
    reg.save_state(state)
    findings = reg.audit_findings(read(ledger))
    assert any("疑似重复" in f for f in findings)


def test_normal_rotation_passes_audit(ledger):
    for role in ("reviewer", "extractor"):
        assert run("spawn-request", "--role", role, "--reason", "空槽位") == 0
        permit = read(ledger)["permits"][-1]["id"]
        assert (
            run("adopt", "--role", role, "--agent-id", f"{role}-1", "--permit", permit,
                "--title", f"{role} 的任务", "--project", role) == 0
        )
    assert run("record", "--role", "reviewer", "--tokens", 120_000) == 0
    assert run("audit") == 0
    assert run("audit", "--json") == 0


def test_seed_replays_the_incident(ledger):
    assert run("seed") == 0
    state = read(ledger)
    assert len(state["slots"]) == len(reg.INCIDENT_2026_11)
    tokens = sum(s["tokens"] for s in state["slots"])
    assert tokens > 60_000_000
    findings = reg.audit_findings(state)
    assert any("超过上限" in f for f in findings)
