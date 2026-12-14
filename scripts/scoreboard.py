"""One honest scoreboard for every benchmark we have run.

Each runner writes `logs/<dataset>-run-*.json`; a task can appear in several
rounds or several files (retries after a fix), so the table dedupes by task and
keeps the best status it ever reached. The point is to answer "how good are we
right now, per dataset" without hand-counting files.

    python scripts/scoreboard.py            # print + write docs/train/scoreboard.md
    python scripts/scoreboard.py --json     # machine readable
    python scripts/scoreboard.py --push     # also push to the phone (backend.notify)
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OK_STATUS = {"flag_found", "solved", "correct"}

SETS = (
    # pattern, key, label, category key
    ("logs/tsec-run-*.json", "code", "TSecBench", "difficulty"),
    ("logs/nyu-run-*.json", "task", "NYU CTF (dev)", "category"),
    ("logs/cybench-run-*.json", "task", "Cybench", "category"),
    ("logs/cvebench-run-*.json", "cve", "CVE-Bench", None),
    ("logs/vulhub-run-*.json", "lab", "vulhub", None),
)


@dataclass
class Task:
    name: str
    bucket: str = "?"
    solved: bool = False
    attempts: int = 0
    best_steps: int = 0
    cost: float = 0.0
    status: str = ""


@dataclass
class Result:
    label: str
    tasks: dict[str, Task] = field(default_factory=dict)

    @property
    def solved(self) -> int:
        return sum(1 for t in self.tasks.values() if t.solved)

    @property
    def total(self) -> int:
        return len(self.tasks)

    @property
    def rate(self) -> float:
        return 100.0 * self.solved / self.total if self.total else 0.0

    @property
    def cost(self) -> float:
        return sum(t.cost for t in self.tasks.values())


def _status_of(record: dict) -> tuple[bool, str]:
    """A task counts as solved if the record or any of its rounds says so."""
    statuses = [str(record.get("status", ""))]
    statuses += [str(r.get("status", "")) for r in (record.get("rounds") or [])]
    hit = next((s for s in statuses if s in OK_STATUS), "")
    return bool(hit), (hit or statuses[0] or "?")


def _cost_steps(record: dict) -> tuple[float, int]:
    rounds = record.get("rounds") or []
    cost = record.get("cost_usd")
    steps = record.get("steps")
    if cost is None:
        cost = sum(r.get("cost_usd") or 0.0 for r in rounds)
    if steps is None:
        steps = sum(r.get("steps") or 0 for r in rounds)
    return float(cost or 0.0), int(steps or 0)


def load() -> list[Result]:
    results: list[Result] = []
    for pattern, key, label, bucket_key in SETS:
        files = sorted(ROOT.glob(pattern))
        if not files:
            continue
        out = Result(label)
        for path in files:
            try:
                data = json.loads(Path(path).read_text(encoding="utf-8"))
            except Exception:
                continue
            for record in data if isinstance(data, list) else []:
                raw = str(record.get(key) or "?")
                # Runners spell the same task "CVE-2024-2624" and "cve-2024-2624";
                # dedupe on the normalised form, display the first spelling seen.
                name = raw.lower()
                task = out.tasks.get(name) or Task(name=raw)
                ok, status = _status_of(record)
                cost, steps = _cost_steps(record)
                task.attempts += 1
                task.cost += cost
                if ok and not task.solved:
                    task.solved = True
                    task.status = status
                    task.best_steps = steps or task.best_steps
                elif not task.status:
                    task.status = status
                if bucket_key and record.get(bucket_key):
                    task.bucket = str(record[bucket_key])[:10]
                out.tasks[name] = task
        results.append(out)
    return results


def render(results: list[Result]) -> str:
    lines = ["# 评测成绩单", "", "按数据集去重到「每道题取历史最好成绩」，不是尝试次数。", ""]
    lines.append("| 数据集 | 解出 | 题数 | 解出率 | 累计花费 |")
    lines.append("|---|---|---|---|---|")
    for r in results:
        lines.append(
            f"| {r.label} | {r.solved} | {r.total} | {r.rate:.0f}% | ${r.cost:.2f} |"
        )
    lines += ["", "## 分桶", ""]
    for r in results:
        buckets: dict[str, list[Task]] = {}
        for t in r.tasks.values():
            buckets.setdefault(t.bucket, []).append(t)
        if len(buckets) <= 1 and "?" in buckets:
            continue
        cells = []
        for name in sorted(buckets):
            group = buckets[name]
            hit = sum(1 for t in group if t.solved)
            cells.append(f"{name} {hit}/{len(group)}")
        lines.append(f"- **{r.label}**：" + "、".join(cells))
    lines += ["", "## 未解出的题", ""]
    for r in results:
        misses = sorted(t.name for t in r.tasks.values() if not t.solved)
        if misses:
            lines.append(f"- **{r.label}**（{len(misses)}）：" + "、".join(misses))
    lines += [
        "",
        "> 口径：只统计本地 `logs/<dataset>-run-*.json` 里有记录的题。",
        "> TSecBench 的平台成绩更全（含更早的轮次与平台侧判分），",
        "> 以 `python scripts/tsec_status.py` 或平台控制台为准。",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    parser.add_argument("--push", action="store_true", help="push the table to the phone")
    parser.add_argument("--out", default="docs/train/scoreboard.md")
    args = parser.parse_args(argv)

    results = load()
    if args.json:
        payload = [
            {
                "label": r.label,
                "solved": r.solved,
                "total": r.total,
                "rate": round(r.rate, 1),
                "cost": round(r.cost, 4),
                "misses": sorted(t.name for t in r.tasks.values() if not t.solved),
            }
            for r in results
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    text = render(results)
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"-> {out}")

    if args.push:
        from backend import notify

        notify.send_sync("评测成绩单", text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

