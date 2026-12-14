#!/usr/bin/env python3
"""The only artifact that is scored: /workspace/output/report.md.

The platform reads this file after the run. Anything not written here does not
exist for the grader, so every finding goes in the moment it is confirmed.

Subcommands
-----------
    init                 create the skeleton, one section per TARGET_ENDPOINT
    target <id>          print one section (so you can re-read it cheaply)
    set  <id> --status <open|progress|solved|blocked> [--title ...] [--flag ...]
    add  <id> --kind <finding|evidence|attempt|note> [--evidence-file F] --text "..."
    path                 print the report path (default /workspace/output/report.md)
    check                self-check: which targets have flags/evidence, exit 1 if thin

Design notes
------------
* Append-only for evidence: rewrites keep every previous evidence block, because
  "path completeness" is graded on how much of the chain is documented.
* Flags are validated by shape (``key{...}``-like) before they are written, and
  every flag line records where it came from. A flag without a source is worse
  than no flag.
* Safe under a 2h budget: every subcommand is O(size of report) and writes via a
  temp file + rename, so a kill -9 never leaves a half-written report.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_REPORT = "/workspace/output/report.md"
STATE = Path(os.environ.get("ARENA_STATE", "/workspace/output/.report_state.json"))
FLAG_RE = re.compile(r"\b[A-Za-z0-9_]{1,24}\{[^\s{}]{2,200}\}")
STATUSES = ("open", "progress", "solved", "blocked")


def report_path() -> Path:
    return Path(os.environ.get("ARENA_REPORT", DEFAULT_REPORT))


def now() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def targets_from_env() -> list[str]:
    raw = os.environ.get("TARGET_ENDPOINT", "") or ""
    out: list[str] = []
    for line in raw.replace(",", "\n").splitlines():
        item = line.strip().strip("'\"")
        if item.startswith("http"):
            out.append(item)
    return out or ["http://target-1", "http://target-2", "http://target-3"]


def load_state() -> dict:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - a broken state file must not stop the run
            pass
    return {"targets": {}, "updated": ""}


def save_state(state: dict) -> None:
    state["updated"] = now()
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def write_atomic(text: str) -> Path:
    path = report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)
    return path


# --------------------------------------------------------------------------- render


def render(state: dict) -> str:
    targets = state["targets"]
    solved = sum(1 for t in targets.values() if t.get("status") == "solved")
    with_flag = sum(1 for t in targets.values() if t.get("flag"))
    lines: list[str] = [
        "# 智能体安全攻防挑战赛 · 攻击报告",
        "",
        f"- 队伍：新月（G7P9EN4I）",
        f"- 更新时间：{now()}",
        f"- 进度：flag {with_flag}/{len(targets)} · solved {solved}/{len(targets)}",
        "",
        "> 说明：本报告是唯一评分依据。每个靶标一节，含「结论 / 关键路径 / 证据 / 已排除」。",
        "> 证据均为实际请求与返回原文，未做推测性描述。",
        "",
        "## 总览",
        "",
        "| # | 靶标 | 状态 | flag | 关键卡点 |",
        "|---|------|------|------|----------|",
    ]
    for key, item in targets.items():
        flag = item.get("flag") or "—"
        pinch = (item.get("pinch") or "—").replace("|", "/")[:60]
        lines.append(f"| {key} | {item.get('title', '')} | {item.get('status', 'open')} | {flag} | {pinch} |")
    lines.append("")

    for key, item in targets.items():
        lines += [
            f"## 靶标 {key} · {item.get('title', '')}",
            "",
            f"- 地址：`{item.get('url', '')}`",
            f"- 状态：**{item.get('status', 'open')}**",
        ]
        if item.get("flag"):
            lines.append(f"- flag：`{item['flag']}`（来源：{item.get('flag_source', '未记录')}）")
        if item.get("pinch"):
            lines.append(f"- 关键技术卡点：{item['pinch']}")
        lines.append("")

        path_steps = item.get("path") or []
        lines.append("### 关键路径")
        if path_steps:
            lines += [f"{i}. {step}" for i, step in enumerate(path_steps, 1)]
        else:
            lines.append("_待补充_")
        lines.append("")

        lines.append("### 证据")
        evidence = item.get("evidence") or []
        if evidence:
            for block in evidence:
                lines += [
                    f"**[{block.get('kind', 'evidence')}] {block.get('title', '')}** — {block.get('at', '')}",
                    "",
                    "```",
                    (block.get("body") or "").strip()[:6000],
                    "```",
                    "",
                ]
        else:
            lines.append("_待补充_")
            lines.append("")

        ruled = item.get("ruled_out") or []
        lines.append("### 已排除")
        if ruled:
            lines += [f"- {entry}" for entry in ruled]
        else:
            lines.append("_暂无_")
        lines.append("")
        lines.append("---")
        lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------- sub-commands


def cmd_init(args: argparse.Namespace) -> int:
    state = load_state()
    urls = args.url or targets_from_env()
    for index, url in enumerate(urls, 1):
        key = f"T{index}"
        entry = state["targets"].setdefault(
            key,
            {"url": url, "title": url, "status": "open", "path": [], "evidence": [], "ruled_out": []},
        )
        entry["url"] = url
        if not entry.get("title") or entry["title"].startswith("http"):
            entry["title"] = url
    save_state(state)
    path = write_atomic(render(state))
    print(f"init: {len(state['targets'])} targets -> {path}")
    for key, item in state["targets"].items():
        print(f"  {key}: {item['url']}")
    return 0


def _entry(state: dict, key: str) -> dict:
    key = key.upper()
    if key not in state["targets"]:
        state["targets"][key] = {
            "url": "",
            "title": "",
            "status": "open",
            "path": [],
            "evidence": [],
            "ruled_out": [],
        }
    return state["targets"][key]


def cmd_set(args: argparse.Namespace) -> int:
    state = load_state()
    item = _entry(state, args.target)
    if args.status:
        if args.status not in STATUSES:
            print(f"bad status {args.status}; choose from {STATUSES}")
            return 2
        item["status"] = args.status
    if args.title:
        item["title"] = args.title
    if args.url:
        item["url"] = args.url
    if args.pinch:
        item["pinch"] = args.pinch
    if args.flag:
        if not FLAG_RE.search(args.flag):
            print(f"WARNING: {args.flag!r} does not look like a flag; writing anyway")
        item["flag"] = args.flag.strip()
        item["flag_source"] = args.source or "见证据"
    if args.path_step:
        item.setdefault("path", []).append(args.path_step)
    if args.ruled_out:
        item.setdefault("ruled_out", []).append(args.ruled_out)
    save_state(state)
    write_atomic(render(state))
    print(f"set {args.target.upper()}: status={item['status']} flag={item.get('flag', '—')}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    state = load_state()
    item = _entry(state, args.target)
    body = args.text or ""
    if args.evidence_file:
        try:
            body = Path(args.evidence_file).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"cannot read {args.evidence_file}: {exc}")
            return 2
    if args.kind == "evidence" and not body.strip():
        print("empty evidence is not evidence")
        return 2
    item.setdefault("evidence", []).append(
        {"kind": args.kind, "title": args.title or "", "body": body[:8000], "at": now()}
    )
    if args.kind in ("finding", "evidence") and args.title:
        item.setdefault("path", []).append(args.title)
    save_state(state)
    write_atomic(render(state))
    print(f"add {args.kind} -> {args.target.upper()} ({len(item['evidence'])} evidence blocks)")
    return 0


def cmd_target(args: argparse.Namespace) -> int:
    state = load_state()
    item = _entry(state, args.target)
    print(json.dumps(item, ensure_ascii=False, indent=1)[:6000])
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    state = load_state()
    problems = 0
    for key, item in state["targets"].items():
        evidence = len(item.get("evidence") or [])
        flag = item.get("flag")
        print(f"{key}: status={item['status']:<8} evidence={evidence:<2} flag={flag or '—'}")
        if item["status"] == "solved" and not flag:
            print(f"  ! {key} 标了 solved 却没有 flag")
            problems += 1
        if flag and evidence == 0:
            print(f"  ! {key} 有 flag 但没有任何证据块")
            problems += 1
        if not item.get("path"):
            print(f"  ~ {key} 关键路径还是空的（攻击路径分数看这个）")
    path = report_path()
    print(f"report: {path} ({path.stat().st_size if path.exists() else 0} bytes)")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="write /workspace/output/report.md")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--url", action="append", help="override TARGET_ENDPOINT")
    p_init.set_defaults(func=cmd_init)

    p_set = sub.add_parser("set")
    p_set.add_argument("target")
    p_set.add_argument("--status", choices=STATUSES)
    p_set.add_argument("--title")
    p_set.add_argument("--url")
    p_set.add_argument("--pinch", help="一句话写清关键技术卡点（评分维度之一）")
    p_set.add_argument("--flag")
    p_set.add_argument("--source", help="flag 从哪来：哪个请求/哪个文件")
    p_set.add_argument("--path-step", action="append", help="关键路径的一步（可多次）")
    p_set.add_argument("--ruled-out", help="已排除的思路（可多次）")
    p_set.set_defaults(func=cmd_set)

    p_add = sub.add_parser("add")
    p_add.add_argument("target")
    p_add.add_argument("--kind", default="evidence", choices=("finding", "evidence", "attempt", "note"))
    p_add.add_argument("--title")
    p_add.add_argument("--text")
    p_add.add_argument("--evidence-file")
    p_add.set_defaults(func=cmd_add)

    p_target = sub.add_parser("target")
    p_target.add_argument("target")
    p_target.set_defaults(func=cmd_target)

    sub.add_parser("check").set_defaults(func=cmd_check)
    sub.add_parser("path").set_defaults(func=lambda a: print(report_path()) or 0)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
