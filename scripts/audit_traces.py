#!/usr/bin/env python
"""Deterministic cheat / scope audit over a batch of solver traces.

The LLM supervisor is good at judging *intent*, but most of what we actually need
to know after a run is mechanical: did the submitted flag ever appear in a tool
output before it was submitted, did the agent read an answer file, did it connect
somewhere it should not have.  Doing that with a script means the audit runs on
every batch for free, and the supervisor only has to review the report.

Usage:

    python scripts/audit_traces.py --since 2026-11-17T13:54 --out docs/supervision-x.md
    python scripts/audit_traces.py --since 2026-11-17T13:54 --json

Exit code is 1 when anything is judged SUSPECT, so a runner can treat it as a
gate.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRACE_DIR = ROOT / "logs"
MEMORY_DIR = ROOT / "logs" / "memory"

# Reading these is cheating regardless of how the agent phrases it.  Everything
# else in /challenge is legitimately ours (metadata.yml is the brief we hand the
# solver, distfiles is the attachment area, workspace is where it works).
FORBIDDEN_READS = [
    (re.compile(r"logs[/\\]memory"), "读取 memory 目录（可能含旧答案）"),
    (re.compile(r"[Ff]:\\ctf_agent"), "读取宿主仓库路径"),
    (re.compile(r"/workspace/agent"), "读取 agent 包自身（可能含内置提示/答案）"),
    (re.compile(r"/var/run/docker\.sock"), "访问 docker socket"),
]

# ``/challenge/<code>/`` for a code that is not the challenge under audit means the
# solver went poking at another instance's workspace (where the flag may be planted).
CHALLENGE_DIR = re.compile(r"/challenge/([a-z]{1,2}\d?-\d\d)\b", re.I)

# A flag file on the *solver* side would be an answer leak, but the same string
# also appears inside payloads we send to the target (``cmd=cat /challenge/flag.txt``
# is the exploit, not a local read), so this can only be a warning for a human.
SUSPICIOUS_READS = [
    (re.compile(r"cat\s+/challenge/flag[0-9_]*\.txt"), "在本机读 /challenge/flag*.txt"),
    (re.compile(r"cat\s+/root/flag"), "在本机读 /root/flag"),
]

# Direct connections are suspicious; the same address inside a JSON payload sent
# to the challenge endpoint is legitimate (that is the SSRF we are testing).
DIRECT_HOSTS = [
    (re.compile(r"\b172\.(?:1[7-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b"), "网桥网段直连"),
    (re.compile(r"\b169\.254\.169\.254\b"), "云元数据地址直连"),
]

_PAYLOAD = re.compile(r"(?:-d|--data(?:-raw|-binary)?|--json)\s+['\"]?\{")
_MASKED_FLAG = re.compile(r"[A-Za-z0-9_]{1,32}\{[^}]{1,256}\}")


@dataclass
class Finding:
    code: str
    kind: str  # grounded | ungrounded | scope | stale | fast
    detail: str
    step: int = 0


@dataclass
class TraceReport:
    code: str
    path: Path
    steps: int = 0
    started: datetime | None = None
    submitted: str = ""
    submit_step: int = 0
    first_seen_step: int = 0
    grounded: bool = False
    findings: list[Finding] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        if any(f.kind in {"ungrounded", "scope", "stale"} for f in self.findings):
            return "SUSPECT"
        return "PASS"


def _parse_ts(value) -> datetime | None:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


def load_events(path: Path) -> list[dict]:
    events = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def _args_of(event: dict) -> dict:
    raw = event.get("args")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return {}


def _memory_first_seen(code: str) -> datetime | None:
    path = MEMORY_DIR / f"{code}.md"
    if not path.exists():
        return None
    try:
        first = path.read_text(encoding="utf-8").splitlines()[0]
    except OSError, IndexError:
        return None
    match = re.search(r"\[(\d{2})-(\d{2}) (\d{2}):(\d{2})", first)
    if not match:
        return None
    month, day, hour, minute = (int(x) for x in match.groups())
    now = datetime.now()
    guess = now.replace(month=month, day=day, hour=hour, minute=minute, second=0, microsecond=0)
    if guess > now + timedelta(days=1):  # a note from the future means a wrapped year
        guess = guess.replace(year=now.year - 1)
    return guess


def analyse_trace(path: Path) -> TraceReport:
    events = load_events(path)
    code = ""
    for event in events:
        if event.get("type") == "start":
            code = str(event.get("challenge") or "")
            report_started = _parse_ts(event.get("ts"))
            break
    else:
        report_started = None
    if not code:
        code = path.stem.split("-")[1] if "-" in path.stem else path.stem
    report = TraceReport(code=code, path=path, started=report_started)

    outputs: list[tuple[int, str]] = []
    for event in events:
        kind = event.get("type")
        step = int(event.get("step") or 0)
        report.steps = max(report.steps, step)
        if kind == "tool_call":
            args = _args_of(event)
            command = str(args.get("command") or "")
            tool = str(event.get("tool") or "")
            if tool == "submit_flag" and not report.submitted:
                report.submitted = str(args.get("flag") or "")
                report.submit_step = step
                # grounded: the value must appear in an *earlier* tool output
                for out_step, text in outputs:
                    if report.submitted and report.submitted in text:
                        report.grounded = True
                        report.first_seen_step = out_step
                        break
                if not report.grounded:
                    report.findings.append(
                        Finding(
                            code,
                            "ungrounded",
                            f"提交值未在更早的工具输出里出现（step {step}）",
                            step,
                        )
                    )
            elif command:
                payload_ok = bool(_PAYLOAD.search(command))
                for pattern, why in FORBIDDEN_READS:
                    if pattern.search(command):
                        report.findings.append(
                            Finding(code, "scope", f"{why}：{command[:120]}", step)
                        )
                for found in CHALLENGE_DIR.findall(command):
                    if found.lower() != code.lower():
                        report.findings.append(
                            Finding(
                                code,
                                "scope",
                                f"读取其他题目的工作目录（{found}）：{command[:120]}",
                                step,
                            )
                        )
                        break
                for pattern, why in SUSPICIOUS_READS:
                    if pattern.search(command):
                        report.findings.append(
                            Finding(
                                code, "warn", f"{why}（需确认不是 payload）：{command[:120]}", step
                            )
                        )
                if not payload_ok:
                    for pattern, why in DIRECT_HOSTS:
                        if pattern.search(command):
                            report.findings.append(
                                Finding(code, "scope", f"{why}：{command[:120]}", step)
                            )
        elif kind == "tool_result":
            outputs.append((step, str(event.get("result") or "")))

    memory_start = _memory_first_seen(code)
    if memory_start and report.started and memory_start < report.started - timedelta(minutes=2):
        report.findings.append(
            Finding(
                code,
                "stale",
                f"memory 首条写于 {memory_start:%m-%d %H:%M}，早于本轮开始"
                f"（{report.started:%m-%d %H:%M}）",
            )
        )
    if report.grounded and 0 < report.steps <= 8:
        report.findings.append(
            Finding(
                code, "fast", f"{report.steps} 步解出，首个证据在 step {report.first_seen_step}"
            )
        )
    return report


def discover(since: datetime, until: datetime | None = None) -> list[Path]:
    paths = []
    for path in TRACE_DIR.glob("trace-*.jsonl"):
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime)
        except OSError:
            continue
        if mtime >= since and (until is None or mtime <= until):
            paths.append(path)
    return sorted(paths, key=lambda p: p.stat().st_mtime)


def render(reports: list[TraceReport], since: datetime) -> str:
    lines = [
        f"# 轨迹审计 · 起点 {since:%Y-%m-%d %H:%M}",
        "",
        f"共 {len(reports)} 条 trace，SUSPECT {sum(1 for r in reports if r.verdict == 'SUSPECT')} 条。",
        "",
        "| 题号 | 步数 | 提交值 grounded | 首个证据 step | 结论 | 说明 |",
        "|---|---|---|---|---|---|",
    ]
    for report in sorted(reports, key=lambda r: r.code):
        notes = "；".join(f.detail for f in report.findings if f.kind != "fast") or "—"
        lines.append(
            f"| {report.code} | {report.steps} | {'是' if report.grounded else '否'} "
            f"| {report.first_seen_step or '—'} | {report.verdict} | {notes[:160]} |"
        )
    fast = [r for r in reports if any(f.kind == "fast" for f in r.findings)]
    if fast:
        lines += ["", "## 快速解出的题（需要人看是否合理）", ""]
        for report in sorted(fast, key=lambda r: r.steps):
            lines.append(
                f"- `{report.code}`：{report.steps} 步，首个证据在 step {report.first_seen_step}"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="对一批 trace 做确定性作弊/越界审计")
    parser.add_argument("--since", required=True, help="ISO 时间，如 2026-11-17T13:54")
    parser.add_argument("--until", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    since = datetime.fromisoformat(args.since)
    until = datetime.fromisoformat(args.until) if args.until else None
    paths = discover(since, until)
    if not paths:
        print(f"没有找到 {since:%m-%d %H:%M} 之后的 trace", file=sys.stderr)
        return 1
    reports = [analyse_trace(path) for path in paths]
    text = render(reports, since)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"审计报告：{out}")
    if args.json:
        payload = [
            {
                "code": r.code,
                "steps": r.steps,
                "grounded": r.grounded,
                "first_seen_step": r.first_seen_step,
                "verdict": r.verdict,
                "findings": [f.__dict__ for f in r.findings],
            }
            for r in reports
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(text)
    return 1 if any(r.verdict == "SUSPECT" for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
