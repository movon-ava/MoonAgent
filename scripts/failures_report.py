"""Aggregate solver failures and benchmark runs into a short attribution table.

    .\\.venv\\Scripts\\python.exe scripts\\failures_report.py
    .\\.venv\\Scripts\\python.exe scripts\\failures_report.py --json

`logs/failures/<code>.json` is written by scripts/tsec_run.py when a challenge
is not solved; `logs/tsec-run-*.json` holds every batch. The point of this
report is to answer "what do we keep losing to" without reading traces:

* which challenge failed, how many steps / dollars it burned,
* the hypothesis it died on and the dead ends it already ruled out,
* a coarse theme (WAF bypass, deserialisation, firmware, ...) so repeated
  failures in one bucket stand out.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAILURE_DIR = ROOT / "logs" / "failures"
RUN_GLOB = "tsec-run-*.json"

# Coarse themes: (label, keywords). Order only matters for display.
THEMES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("WAF/过滤器绕过", ("waf", "403", "forbidden", "过滤", "blacklist", "黑名单", "blocked")),
    ("反序列化/沙箱", ("deserial", "序列化", "sandbox", "沙箱", "gadget", "whitelist", "白名单")),
    ("注入", ("sql", "sqli", "注入", "injection", "xss", "ssti")),
    ("认证/弱口令", ("password", "口令", "credential", "凭据", "login", "登录", "jwt", "session")),
    ("文件读取/路径", ("traversal", "路径", "readfile", "file://", "lfi", "任意文件")),
    ("命令执行/RCE", ("rce", "命令执行", "code exec", "shell", "eval", "反连", "反弹")),
    ("逆向/固件", ("firmware", "固件", "逆向", "license", "许可证", "serial", "序列号", "ida")),
    ("隐蔽通道/网络", ("tunnel", "隧道", "dns", "icmp", "socket", "出站", "外带")),
    ("云/容器", ("云", "container", "容器", "k8s", "metadata", "aws", "oss", "bucket")),
)


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def themes_of(text: str) -> list[str]:
    """Match a free-form blob against the coarse theme keywords."""
    low = str(text or "").lower()
    hits = [label for label, keys in THEMES if any(k in low for k in keys)]
    return hits or ["未归类"]


def load_failures() -> list[dict]:
    out = []
    for path in sorted(FAILURE_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        data.setdefault("code", path.stem)
        data["_file"] = path.name
        out.append(data)
    return out


def load_runs() -> list[dict]:
    """Flatten every batch into one record per challenge."""
    records: dict[str, dict] = {}
    for path in sorted((ROOT / "logs").glob(RUN_GLOB)):
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(rows, dict):
            rows = rows.get("challenges") or rows.get("results") or [rows]
        for row in rows or []:
            code = str(row.get("code") or "").strip()
            if not code:
                continue
            rounds = row.get("rounds") or []
            steps = sum(int(r.get("steps") or 0) for r in rounds)
            cost = sum(float(r.get("cost_usd") or 0) for r in rounds)
            rec = records.setdefault(
                code,
                {
                    "code": code,
                    "difficulty": row.get("difficulty", ""),
                    "attempts": 0,
                    "solved": False,
                    "steps": 0,
                    "cost_usd": 0.0,
                    "statuses": [],
                },
            )
            rec["attempts"] += 1
            rec["steps"] += steps
            rec["cost_usd"] += cost
            rec["solved"] = rec["solved"] or bool(row.get("verified")) or row.get("status") == "solved"
            rec["statuses"].append(str(row.get("status") or rounds[-1].get("status") if rounds else "?"))
    return list(records.values())


def build_report() -> dict:
    failures = load_failures()
    runs = load_runs()
    solved = [r for r in runs if r["solved"]]
    rows = []
    for f in failures:
        blob = " ".join(
            str(f.get(k) or "") for k in ("hypothesis", "evidence", "findings", "status")
        ) + " " + " ".join(str(x) for x in (f.get("ruled_out") or []))
        rows.append(
            {
                "code": f["code"],
                "difficulty": f.get("difficulty", ""),
                "category": f.get("category", ""),
                "status": f.get("status", ""),
                "steps": int(f.get("steps") or 0),
                "cost_usd": float(f.get("cost_usd") or 0.0),
                "hypothesis": _clip(f.get("hypothesis"), 110),
                "dead_ends": [_clip(x, 95) for x in (f.get("ruled_out") or [])[-2:]],
                "themes": themes_of(blob),
            }
        )
    theme_counts = Counter(t for r in rows for t in r["themes"])
    status_counts = Counter(r["status"] for r in rows)
    totals = {
        "challenges_run": len(runs),
        "solved": len(solved),
        "failed_records": len(rows),
        "steps_solved": sum(r["steps"] for r in solved),
        "cost_solved": round(sum(r["cost_usd"] for r in solved), 4),
        "steps_failed": sum(r["steps"] for r in rows),
        "cost_failed": round(sum(r["cost_usd"] for r in rows), 4),
    }
    return {
        "totals": totals,
        "status": dict(status_counts),
        "themes": dict(theme_counts.most_common()),
        "failures": rows,
        "runs": runs,
    }


def render(report: dict) -> str:
    t = report["totals"]
    lines = ["== 汇总 =="]
    lines.append(
        f"跑过的题 {t['challenges_run']}，解出 {t['solved']}；"
        f"解出部分 {t['steps_solved']} 步 / ${t['cost_solved']:.4f}"
    )
    if t["failed_records"]:
        lines.append(
            f"失败记录 {t['failed_records']} 条：{t['steps_failed']} 步 / ${t['cost_failed']:.4f}"
        )
    if report["status"]:
        lines.append("停因：" + "，".join(f"{k}×{v}" for k, v in report["status"].items()))
    if report["themes"]:
        lines.append("失败主题分布：" + "，".join(f"{k}×{v}" for k, v in report["themes"].items()))
    if report["failures"]:
        lines.append("")
        lines.append("== 失败明细 ==")
        for r in sorted(report["failures"], key=lambda x: -x["cost_usd"]):
            head = (
                f"{r['code']:<7} {r['difficulty']:<7} {r['status']:<10} "
                f"{r['steps']:>3} 步 ${r['cost_usd']:.4f}  主题={'/'.join(r['themes'])}"
            )
            lines.append(head)
            if r["hypothesis"]:
                lines.append(f"        假设：{r['hypothesis']}")
            for dead in r["dead_ends"]:
                lines.append(f"        死路：{dead}")
    if report["runs"]:
        lines.append("")
        lines.append("== 批次记录 ==")
        for r in sorted(report["runs"], key=lambda x: (not x["solved"], x["code"])):
            mark = "SOLVED  " if r["solved"] else "unsolved"
            lines.append(
                f"{r['code']:<7} {mark} {r['attempts']} 次尝试 {r['steps']:>3} 步 ${r['cost_usd']:.4f}"
            )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="失败归因汇总")
    parser.add_argument("--json", action="store_true", help="输出 JSON 而不是表格")
    args = parser.parse_args()
    report = build_report()
    if args.json:
        json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
        print()
    else:
        print(render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
