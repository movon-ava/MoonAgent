#!/usr/bin/env python
"""Sub-agent registry: one live slot per role, traceable hand-over, hard budgets.

Why this exists (§1.2 of AGENTS.md): between 2026-11-16 and 11-17 the main agent
opened ten sub-agents -- four reviewers, two extractors, two researchers -- and
burned ~62M tokens, most of it re-reading the same repository.  A document did not
prevent that, so the rule now lives in a ledger that the agent has to touch
before it spawns anything.

The commands mirror the lifecycle:

    assign         --role reviewer                 # reuse: prints the live id
    spawn-request  --role reviewer --reason ...    # only when the slot is empty/retired
    retire         --role reviewer --reason ...    # close a slot, with a reason
    record         --role reviewer --tokens 180000 # charge usage, enforce budgets
    audit                                          # catch duplicates/overruns
    status                                         # one-screen overview

The ledger is ``logs/agents.json`` (override with ``AGENT_REGISTRY``).  Nothing
here can stop the host from creating an agent; it can only leave a trail that
``audit`` turns into a failing check -- which is the honest scope of a repo-level
guard.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATE = ROOT / "logs" / "agents.json"
STATE_ENV = "AGENT_REGISTRY"

ROLES = ("extractor", "reviewer", "researcher", "supervisor")

# Defaults are deliberately far below the incident: 15.6M in a single sub-agent
# is what "no ceiling" looks like.
LIMITS = {
    "task_tokens": 2_000_000,
    "supervisor_task_tokens": 4_000_000,
    "day_tokens": 8_000_000,
    "max_active": 2,
}

# 2026-11-16/17 incident snapshot.  Kept in code so ``seed`` can reproduce the
# audit that would have caught it, and so the numbers are not folklore.
INCIDENT_2026_11: list[dict[str, Any]] = [
    {"role": "researcher", "agent_id": "92d5b8a5-5194-472b-a745-3c78be2bae1d",
     "title": "Survey open-source pentest agents", "tokens": 1_800_000, "project": "survey"},
    {"role": "researcher", "agent_id": "e4905d82-3e12-4513-aaa2-9d76d8b632b0",
     "title": "Survey AI-security benchmarks", "tokens": 794_000, "project": "survey"},
    {"role": "supervisor", "agent_id": "634e33d9-9c0f-4ae2-bf38-e334ac27772b",
     "title": "Supervise CoT recording pipeline", "tokens": 14_300_000, "project": "cot"},
    {"role": "supervisor", "agent_id": "a39e9394-fac5-4373-b6e4-373a2978b8c4",
     "title": "Audit runs for cheating", "tokens": 11_800_000, "project": "cot"},
    {"role": "extractor", "agent_id": "0d648152-538c-412a-a903-e3cc677a7977",
     "title": "提炼 skills 方案", "tokens": 15_600_000, "project": "skills"},
    {"role": "extractor", "agent_id": "4f5b1350-94d4-4a5c-9b6a-180bfccd4408",
     "title": "提炼 pwn harness 方案", "tokens": 3_000_000, "project": "pwn"},
    {"role": "reviewer", "agent_id": "947730e8-7d0a-4a1e-9f0c-9f1a6e2b7c11",
     "title": "审核 skills 方案可行性", "tokens": 3_800_000, "project": "skills"},
    {"role": "reviewer", "agent_id": "af666d02-1dd4-44c9-be75-64c3feac7b60",
     "title": "审核 pwn harness 方案", "tokens": 8_600_000, "project": "pwn"},
    {"role": "reviewer", "agent_id": "a2bc073f-5131-4424-9481-128db8c6a65a",
     "title": "Review extraction doc", "tokens": 1_200_000, "project": "survey"},
    {"role": "reviewer", "agent_id": "af7b9003-1fa8-4fd5-aa1a-f3a64465d9a3",
     "title": "Review revisit-sweep design", "tokens": 1_600_000, "project": "tsec"},
]

EXIT_OK = 0
EXIT_VIOLATION = 1
EXIT_NEEDS_PERMIT = 3
EXIT_BUDGET = 4
EXIT_USAGE = 2


# --------------------------------------------------------------------------- io

def state_path() -> Path:
    raw = os.environ.get(STATE_ENV, "").strip()
    return Path(raw) if raw else DEFAULT_STATE


def load_state(path: Path | None = None) -> dict[str, Any]:
    path = path or state_path()
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"registry: cannot read {path}: {exc}") from exc
        state.setdefault("slots", [])
        state.setdefault("permits", [])
        state.setdefault("daily", {})
        state["limits"] = {**LIMITS, **(state.get("limits") or {})}
        return state
    return {"version": 1, "limits": dict(LIMITS), "slots": [], "permits": [], "daily": {}}


def save_state(state: dict[str, Any], path: Path | None = None) -> None:
    path = path or state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _today() -> str:
    return date.today().isoformat()


# ------------------------------------------------------------------- queries

def live_slots(state: dict[str, Any], role: str | None = None) -> list[dict[str, Any]]:
    """Slots that are not retired; ``active`` is only a hint, ``retired`` is final."""
    out = [
        slot
        for slot in state["slots"]
        if slot.get("status") != "retired" and (role is None or slot["role"] == role)
    ]
    out.sort(key=lambda s: s.get("generation", 0))
    return out


def current_slot(state: dict[str, Any], role: str) -> dict[str, Any] | None:
    slots = live_slots(state, role)
    return slots[-1] if slots else None


def task_limit(state: dict[str, Any], role: str) -> int:
    limits = state["limits"]
    if role == "supervisor":
        return int(limits.get("supervisor_task_tokens") or limits["task_tokens"])
    return int(limits["task_tokens"])


def day_spent(state: dict[str, Any]) -> int:
    return int(state["daily"].get(_today(), 0))


def normalize_title(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", (text or "").lower())


def trigrams(text: str) -> set[str]:
    norm = normalize_title(text)
    if len(norm) <= 3:
        return {norm} if norm else set()
    return {norm[i : i + 3] for i in range(len(norm) - 2)}


def jaccard(a: str, b: str) -> float:
    left, right = trigrams(a), trigrams(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


# ----------------------------------------------------------------- commands

def cmd_assign(state: dict[str, Any], args: argparse.Namespace) -> int:
    slot = current_slot(state, args.role)
    if slot is None:
        print(
            f"没有 {args.role} 的活跃槽位。先申请：\n"
            f"  python scripts/agent_registry.py spawn-request --role {args.role} "
            f"--reason \"<为什么必须新开>\"",
            file=sys.stderr,
        )
        return EXIT_NEEDS_PERMIT
    if args.project:
        slot["project"] = args.project
    slot["status"] = "active"
    slot["last_used"] = _now()
    save_state(state)
    print(slot["agent_id"])
    print(
        f"复用 {args.role} 第 {slot.get('generation', 1)} 代槽位"
        f"（已用 {slot.get('tokens', 0):,} / {task_limit(state, args.role):,} tokens）",
        file=sys.stderr,
    )
    return EXIT_OK


def cmd_spawn_request(state: dict[str, Any], args: argparse.Namespace) -> int:
    if not args.reason.strip():
        print("spawn-request 必须写 --reason：为什么不能复用现有槽位", file=sys.stderr)
        return EXIT_USAGE
    slot = current_slot(state, args.role)
    if slot is not None:
        print(
            f"{args.role} 仍有活跃槽位 {slot['agent_id']}（第 {slot.get('generation', 1)} 代），"
            f"必须复用它。若它确实读不动了，先：\n"
            f"  python scripts/agent_registry.py retire --role {args.role} "
            f"--agent-id {slot['agent_id']} --reason \"<读不动的证据：上下文使用率/结论被带偏>\"",
            file=sys.stderr,
        )
        return EXIT_NEEDS_PERMIT
    permit = {
        "id": f"permit-{int(time.time() * 1000)}",
        "role": args.role,
        "reason": args.reason.strip(),
        "issued": _now(),
        "used": False,
    }
    state["permits"].append(permit)
    save_state(state)
    print(permit["id"])
    print(
        f"一次性许可已签发。开完 agent 后立刻登记：\n"
        f"  python scripts/agent_registry.py adopt --role {args.role} "
        f"--agent-id <新 id> --permit {permit['id']} --title \"<任务标题>\"",
        file=sys.stderr,
    )
    return EXIT_OK


def cmd_adopt(state: dict[str, Any], args: argparse.Namespace) -> int:
    permit = next((p for p in state["permits"] if p["id"] == args.permit), None)
    if permit is None:
        print(f"找不到许可 {args.permit}", file=sys.stderr)
        return EXIT_USAGE
    if permit.get("used"):
        print(f"许可 {args.permit} 已用过，不能再用", file=sys.stderr)
        return EXIT_NEEDS_PERMIT
    if current_slot(state, args.role) is not None:
        print(f"{args.role} 已有活跃槽位，不能登记第二个", file=sys.stderr)
        return EXIT_NEEDS_PERMIT
    generation = 1 + max(
        [s.get("generation", 1) for s in state["slots"] if s["role"] == args.role] or [0]
    )
    slot = {
        "role": args.role,
        "agent_id": args.agent_id,
        "generation": generation,
        "status": "active",
        "title": args.title.strip() or args.role,
        "project": args.project or "",
        "tokens": 0,
        "started": _now(),
        "last_used": _now(),
        "permit": permit["id"],
    }
    state["slots"].append(slot)
    permit["used"] = True
    save_state(state)
    print(f"已登记 {args.role} 第 {generation} 代：{args.agent_id}")
    return EXIT_OK


def cmd_retire(state: dict[str, Any], args: argparse.Namespace) -> int:
    if not args.reason.strip():
        print("retire 必须写 --reason（读不动的证据）", file=sys.stderr)
        return EXIT_USAGE
    slot = current_slot(state, args.role)
    if slot is None:
        print(f"{args.role} 没有活跃槽位", file=sys.stderr)
        return EXIT_USAGE
    if args.agent_id and args.agent_id != slot["agent_id"]:
        print(
            f"当前槽位是 {slot['agent_id']}，不是 {args.agent_id}（拒绝误退役）",
            file=sys.stderr,
        )
        return EXIT_USAGE
    slot["status"] = "retired"
    slot["retired"] = _now()
    slot["retire_reason"] = args.reason.strip()
    save_state(state)
    print(f"已退役 {args.role} {slot['agent_id']}：{args.reason.strip()}")
    return EXIT_OK


def cmd_record(state: dict[str, Any], args: argparse.Namespace) -> int:
    slot = current_slot(state, args.role)
    if slot is None:
        print(f"{args.role} 没有活跃槽位，无法记账", file=sys.stderr)
        return EXIT_USAGE
    tokens = max(int(args.tokens), 0)
    limit = task_limit(state, args.role)
    if slot.get("tokens", 0) + tokens > limit:
        print(
            f"拒绝继续使用 {args.role}：本任务将达 {slot.get('tokens', 0) + tokens:,} "
            f"tokens，超过单任务上限 {limit:,}。请收尾并交接。",
            file=sys.stderr,
        )
        return EXIT_BUDGET
    spent = day_spent(state)
    if spent + tokens > int(state["limits"]["day_tokens"]):
        print(
            f"拒绝继续使用 {args.role}：今日累计将达 {spent + tokens:,} tokens，"
            f"超过单日上限 {state['limits']['day_tokens']:,}。今天只剩交接/审核/关闭。",
            file=sys.stderr,
        )
        return EXIT_BUDGET
    slot["tokens"] = slot.get("tokens", 0) + tokens
    state["daily"][_today()] = spent + tokens
    save_state(state)
    print(
        f"{args.role} {slot['agent_id']} 记账 {tokens:,}，本任务 "
        f"{slot['tokens']:,}/{limit:,}，今日 {state['daily'][_today()]:,}"
        f"/{state['limits']['day_tokens']:,}"
    )
    return EXIT_OK


def cmd_status(state: dict[str, Any], args: argparse.Namespace) -> int:
    live = live_slots(state)
    active = [slot for slot in live if slot.get("status") == "active"]
    print(f"台账：{state_path()}")
    print(f"今日已用 {day_spent(state):,} / {state['limits']['day_tokens']:,} tokens")
    print(f"槽位 {len(live)} 个，活跃 {len(active)} 个（上限 {state['limits']['max_active']}）")
    for role in ROLES:
        slot = current_slot(state, role)
        if slot is None:
            print(f"  {role:<11} ——（无槽位，需 spawn-request）")
        else:
            print(
                f"  {role:<11} 第 {slot.get('generation', 1)} 代 {slot['agent_id'][:8]}… "
                f"{slot.get('tokens', 0):,} tok  {slot.get('status')}  "
                f"{slot.get('title', '')[:40]}"
            )
    return EXIT_OK


def audit_findings(state: dict[str, Any], *, window_hours: float = 72.0) -> list[str]:
    findings: list[str] = []
    # 1. one live slot per role
    for role in ROLES:
        slots = live_slots(state, role)
        if len(slots) > 1:
            ids = "、".join(s["agent_id"][:8] for s in slots)
            findings.append(f"[error] {role} 有 {len(slots)} 个未退役槽位：{ids}（应只留 1 个）")
    # 2. concurrency
    active = [s for s in live_slots(state) if s.get("status") == "active"]
    if len(active) > int(state["limits"]["max_active"]):
        findings.append(
            f"[error] 同时活跃 {len(active)} 个子 agent，超过上限 {state['limits']['max_active']}"
        )
    # 3. per-task budget (retired slots still count: they are the post-mortem)
    for slot in state["slots"]:
        limit = task_limit(state, slot["role"])
        if slot.get("tokens", 0) > limit:
            tag = "error" if slot.get("status") != "retired" else "warn"
            suffix = "" if tag == "error" else "（历史记录）"
            findings.append(
                f"[{tag}] {slot['role']} {slot['agent_id'][:8]} 本任务 "
                f"{slot['tokens']:,} tokens 超过上限 {limit:,}{suffix}"
            )
    # 4. daily budget
    spent = day_spent(state)
    if spent > int(state["limits"]["day_tokens"]):
        findings.append(f"[error] 今日累计 {spent:,} 超过上限 {state['limits']['day_tokens']:,}")
    # 5. near-duplicate tasks within the window
    cutoff = datetime.now() - timedelta(hours=window_hours)
    recent = []
    for slot in state["slots"]:
        try:
            started = datetime.fromisoformat(slot.get("started") or "")
        except ValueError:
            continue
        if started >= cutoff:
            recent.append(slot)
    for i, left in enumerate(recent):
        for right in recent[i + 1 :]:
            if left["role"] != right["role"]:
                continue
            if (left.get("project") or "") != (right.get("project") or ""):
                continue
            score = jaccard(left.get("title", ""), right.get("title", ""))
            if score >= 0.45:
                findings.append(
                    f"[warn] {left['role']} 任务疑似重复（Jaccard {score:.2f}）："
                    f"「{left.get('title', '')[:28]}」vs「{right.get('title', '')[:28]}」"
                )
    return findings


def cmd_audit(state: dict[str, Any], args: argparse.Namespace) -> int:
    findings = audit_findings(state)
    if args.json:
        print(json.dumps({"findings": findings}, ensure_ascii=False, indent=2))
    elif not findings:
        print("audit: 无异常（每角色一个槽位、未超预算、无重复任务）")
    else:
        for line in findings:
            print(line)
    errors = [f for f in findings if f.startswith("[error]")]
    if errors:
        print(f"audit: {len(errors)} 项 error，{len(findings) - len(errors)} 项 warn", file=sys.stderr)
        return EXIT_VIOLATION
    return EXIT_OK


ROSTER = {
    "extractor": ("0d648152-538c-412a-a903-e3cc677a7977", "提炼者"),
    "reviewer": ("af7b9003-1fa8-4fd5-aa1a-f3a64465d9a3", "审核者"),
    "researcher": ("92d5b8a5-5194-472b-a745-3c78be2bae1d", "调研员"),
    "supervisor": ("634e33d9-9c0f-4ae2-bf38-e334ac27772b", "监督员"),
}


def cmd_bootstrap(state: dict[str, Any], args: argparse.Namespace) -> int:
    """Register the four long-lived agents that already exist (§1.2 of AGENTS.md)."""
    added = 0
    for role, (agent_id, label) in ROSTER.items():
        if current_slot(state, role) is not None:
            continue
        state["slots"].append(
            {
                "role": role,
                "agent_id": agent_id,
                "generation": 1,
                "status": "inactive",
                "title": label,
                "project": "",
                "tokens": 0,
                "started": _now(),
                "last_used": _now(),
                "permit": "bootstrap",
            }
        )
        added += 1
    save_state(state)
    print(f"已登记 {added} 个常驻角色槽位（其余已存在，跳过）")
    return EXIT_OK


def cmd_seed(state: dict[str, Any], args: argparse.Namespace) -> int:
    """Import the 2026-11 incident so ``audit`` can show what it would have caught."""
    if any(s.get("project") == "incident-2026-11" for s in state["slots"]):
        print("已经导入过事故快照", file=sys.stderr)
        return EXIT_OK
    base = datetime.now() - timedelta(days=1)
    for index, row in enumerate(INCIDENT_2026_11):
        state["slots"].append(
            {
                **row,
                "generation": 1 + sum(
                    1 for s in state["slots"] if s.get("role") == row["role"]
                ),
                "status": "retired",
                "started": (base + timedelta(minutes=index * 7)).isoformat(timespec="seconds"),
                "retired": _now(),
                "retire_reason": "事故快照导入",
            }
        )
    save_state(state)
    print(f"已导入 {len(INCIDENT_2026_11)} 条历史记录；跑 audit 看重复检测")
    return EXIT_OK


# --------------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent_registry",
        description="子 agent 台账：每角色一个槽位、可追溯换届、硬预算、重复检测",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    assign = sub.add_parser("assign", help="复用该角色的现有槽位（不会新建）")
    assign.add_argument("--role", required=True, choices=ROLES)
    assign.add_argument("--project", default="")
    assign.set_defaults(func=cmd_assign)

    spawn = sub.add_parser("spawn-request", help="申请一次性许可（槽位空/已退役时才给）")
    spawn.add_argument("--role", required=True, choices=ROLES)
    spawn.add_argument("--reason", required=True)
    spawn.set_defaults(func=cmd_spawn_request)

    adopt = sub.add_parser("adopt", help="用许可登记新 agent")
    adopt.add_argument("--role", required=True, choices=ROLES)
    adopt.add_argument("--agent-id", required=True)
    adopt.add_argument("--permit", required=True)
    adopt.add_argument("--title", default="")
    adopt.add_argument("--project", default="")
    adopt.set_defaults(func=cmd_adopt)

    retire = sub.add_parser("retire", help="退役当前槽位（必须写原因）")
    retire.add_argument("--role", required=True, choices=ROLES)
    retire.add_argument("--agent-id", default="")
    retire.add_argument("--reason", required=True)
    retire.set_defaults(func=cmd_retire)

    record = sub.add_parser("record", help="记账并检查单任务/单日上限")
    record.add_argument("--role", required=True, choices=ROLES)
    record.add_argument("--tokens", required=True, type=int)
    record.set_defaults(func=cmd_record)

    status = sub.add_parser("status", help="一屏总览")
    status.set_defaults(func=cmd_status)

    audit = sub.add_parser("audit", help="检查重复槽位/并发/预算/近似任务")
    audit.add_argument("--json", action="store_true")
    audit.set_defaults(func=cmd_audit)

    seed = sub.add_parser("seed", help="导入 2026-11 事故快照")
    seed.set_defaults(func=cmd_seed)

    bootstrap = sub.add_parser("bootstrap", help="登记四个已在运行的常驻角色")
    bootstrap.set_defaults(func=cmd_bootstrap)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    state = load_state()
    return int(args.func(state, args))


if __name__ == "__main__":
    sys.exit(main())
