"""把每一轮训练汇总成按数据集分组的进展报告。

每个 `logs/<dataset>-run-<stamp>.json` 算一轮。报告写到 `docs/train/<dataset>.md`，
`docs/train/index.md` 给总览。加 `--push` 时同时推到语雀（需要 YUQUE_TOKEN / YUQUE_REPO）。

用法：
    python scripts/train_digest.py                # 重新生成 docs/train/
    python scripts/train_digest.py --push         # 生成并推到语雀
    python scripts/train_digest.py --dataset tsec # 只处理一个数据集
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
OUT_DIR = ROOT / "docs" / "train"
DRAFTS = ROOT / "chains" / "_drafts"
MEMORY = LOGS / "memory"

DATASETS = {
    "tsec": "TSec Benchmark（腾讯云鼎，Web/渗透，平台判题）",
    "vulhub": "vulhub 离线微靶场（单 CVE，本地判题）",
}

sys.path.insert(0, str(Path(__file__).resolve().parent))
from failures_report import themes_of  # noqa: E402

# --------------------------------------------------------------------------- 读取


def _stamp(path: Path) -> str:
    """`tsec-run-20261115-094121.json` -> `2026-11-15 09:41`."""
    parts = path.stem.split("-")
    if len(parts) >= 4:
        day, clock = parts[-2], parts[-1]
        if len(day) == 8 and len(clock) >= 6:
            return f"{day[:4]}-{day[4:6]}-{day[6:]} {clock[:2]}:{clock[2:4]}"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))


def _steps(rec: dict) -> int:
    rounds = rec.get("rounds") or []
    total = sum(int(r.get("steps") or 0) for r in rounds)
    return total or int(rec.get("steps") or 0)


def _cost(rec: dict) -> float:
    rounds = rec.get("rounds") or []
    total = sum(float(r.get("cost_usd") or 0) for r in rounds)
    return total or float(rec.get("cost_usd") or 0)


def _solved(rec: dict) -> bool:
    if rec.get("status") == "flag_found":
        return True
    rounds = rec.get("rounds") or []
    return any(r.get("status") == "flag_found" for r in rounds)


def load_rounds(dataset: str, logs: Path = LOGS) -> list[dict]:
    rounds = []
    for path in sorted(logs.glob(f"{dataset}-run-*.json")):
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(records, list):
            continue
        rows = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            rows.append(
                {
                    "name": rec.get("code") or rec.get("lab") or "?",
                    "solved": _solved(rec),
                    "steps": _steps(rec),
                    "cost": _cost(rec),
                    "status": rec.get("status") or (rec.get("rounds") or [{}])[0].get("status", "?"),
                    "flags": (
                        f"{rec.get('correct_flag_count', 0)}/{rec.get('flag_count', 0)}"
                        if "flag_count" in rec
                        else ""
                    ),
                    "findings": (rec.get("findings") or "")[:200],
                }
            )
        rounds.append({"stamp": _stamp(path), "file": path.name, "rows": rows})
    return rounds


# --------------------------------------------------------------------------- 统计


def summarize(rounds: list[dict]) -> dict:
    tasks = [row for rnd in rounds for row in rnd["rows"]]
    solved = [row for row in tasks if row["solved"]]
    return {
        "rounds": len(rounds),
        "tasks": len(tasks),
        "solved": len(solved),
        "rate": (len(solved) / len(tasks)) if tasks else 0.0,
        "cost": sum(row["cost"] for row in tasks),
        "steps": sum(row["steps"] for row in tasks),
        "avg_steps": (sum(row["steps"] for row in solved) / len(solved)) if solved else 0.0,
        "per_solve": (sum(row["cost"] for row in tasks) / len(solved)) if solved else 0.0,
    }


def failure_themes(rows: list[dict]) -> Counter:
    counter: Counter = Counter()
    for row in rows:
        if row["solved"]:
            continue
        for theme in themes_of(row["findings"] or row["status"]):
            counter[theme] += 1
    if not counter:
        counter["（无归因记录）"] += sum(1 for row in rows if not row["solved"])
    return counter


def cot_assets() -> dict:
    drafts = sorted(DRAFTS.glob("*.md")) if DRAFTS.is_dir() else []
    memories = sorted(MEMORY.glob("*.md")) if MEMORY.is_dir() else []
    with_plan = 0
    for path in memories:
        try:
            if "plan" in path.read_text(encoding="utf-8", errors="replace").lower():
                with_plan += 1
        except OSError:
            continue
    return {
        "drafts": len(drafts),
        "recent": [p.name for p in drafts[-5:]],
        "memories": len(memories),
        "with_plan": with_plan,
    }


# --------------------------------------------------------------------------- 渲染


def render_dataset(dataset: str, rounds: list[dict]) -> str:
    stats = summarize(rounds)
    lines = [f"# {DATASETS.get(dataset, dataset)}", ""]
    lines.append(f"> 自动生成于 {time.strftime('%Y-%m-%d %H:%M')}，数据源 `logs/{dataset}-run-*.json`。")
    lines.append("")
    lines.append("## 累计")
    lines.append("")
    lines.append("| 轮次 | 题次 | 解出 | 解题率 | 花费 | 总步数 | 解出题均步数 | 单题成本 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    lines.append(
        f"| {stats['rounds']} | {stats['tasks']} | {stats['solved']} | {stats['rate']:.0%} "
        f"| ${stats['cost']:.4f} | {stats['steps']} | {stats['avg_steps']:.1f} | ${stats['per_solve']:.4f} |"
    )
    lines.append("")
    lines.append("## 逐轮")
    lines.append("")
    lines.append("| 时间 | 题数 | 解出 | 花费 | 步数 | 结果 |")
    lines.append("|---|---|---|---|---|---|")
    for rnd in rounds:
        rows = rnd["rows"]
        ok = sum(1 for row in rows if row["solved"])
        cost = sum(row["cost"] for row in rows)
        steps = sum(row["steps"] for row in rows)
        marks = " ".join(f"{'✅' if row['solved'] else '❌'}{row['name']}" for row in rows[:6])
        more = f" …(+{len(rows) - 6})" if len(rows) > 6 else ""
        lines.append(f"| {rnd['stamp']} | {len(rows)} | {ok} | ${cost:.4f} | {steps} | {marks}{more} |")
    lines.append("")

    failed = [row for rnd in rounds for row in rnd["rows"] if not row["solved"]]
    if failed:
        lines.append("## 未解出与归因")
        lines.append("")
        lines.append("| 题目 | 状态 | 步数 | 花费 | 归因 |")
        lines.append("|---|---|---|---|---|")
        for row in failed[-20:]:
            themes = "、".join(themes_of(row["findings"] or row["status"]) or ["待归类"])
            lines.append(f"| {row['name']} | {row['status']} | {row['steps']} | ${row['cost']:.4f} | {themes} |")
        lines.append("")
        counter = failure_themes([row for rnd in rounds for row in rnd["rows"]])
        top = "、".join(f"{name} ×{count}" for name, count in counter.most_common(5))
        lines.append(f"**主题分布**：{top}")
        lines.append("")

    solved = [row for rnd in rounds for row in rnd["rows"] if row["solved"]]
    if solved:
        lines.append("## 解出的题（方法要点）")
        lines.append("")
        for row in solved[-12:]:
            note = row["findings"].replace("\n", " ").strip()
            lines.append(f"- **{row['name']}**（{row['steps']} 步，${row['cost']:.4f}）：{note or '（无记录）'}")
        lines.append("")
    return "\n".join(lines)


def render_index(all_rounds: dict[str, list[dict]]) -> str:
    lines = ["# 训练进展总览", ""]
    lines.append(f"> 自动生成于 {time.strftime('%Y-%m-%d %H:%M')}。`python scripts/train_digest.py` 重新生成。")
    lines.append("")
    lines.append("| 数据集 | 轮次 | 题次 | 解出 | 解题率 | 花费 | 解出题均步数 |")
    lines.append("|---|---|---|---|---|---|---|")
    for dataset, rounds in all_rounds.items():
        stats = summarize(rounds)
        lines.append(
            f"| [{dataset}]({dataset}.md) | {stats['rounds']} | {stats['tasks']} | {stats['solved']} "
            f"| {stats['rate']:.0%} | ${stats['cost']:.4f} | {stats['avg_steps']:.1f} |"
        )
    assets = cot_assets()
    lines.append("")
    lines.append("## 思维链资产")
    lines.append("")
    lines.append(f"- 沉淀草稿 `chains/_drafts/`：**{assets['drafts']}** 篇")
    lines.append(f"- memory 文件：**{assets['memories']}** 个，其中含 plan 的 **{assets['with_plan']}** 个")
    if assets["recent"]:
        lines.append(f"- 最近：{'、'.join(assets['recent'])}")
    lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 语雀


def _env(name: str) -> str:
    """环境变量优先，其次读仓库根的 .env（这样不用每次 export）。"""
    value = os.environ.get(name, "")
    if value:
        return value
    try:
        for line in (ROOT / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def push_yuque(title: str, slug: str, body: str, *, repo: str, token: str) -> str:
    """新建或覆盖一篇语雀文档；返回可读状态。"""
    base = f"https://www.yuque.com/api/v2/repos/{repo}/docs"
    payload = json.dumps({"title": title, "slug": slug, "public": 0, "body": body, "format": "markdown"}).encode()
    headers = {"X-Auth-Token": token, "Content-Type": "application/json", "User-Agent": "ctf-agent-digest"}

    def request(url: str, method: str) -> tuple[int, str]:
        req = urllib.request.Request(url, data=payload, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                return resp.status, resp.read().decode("utf-8", "replace")[:200]
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")[:200]
        except OSError as exc:
            return 0, str(exc)[:200]

    status, text = request(base, "POST")
    if status in (200, 201):
        return f"新建成功 → {slug}"
    status2, text2 = request(f"{base}/{slug}", "PUT")
    if status2 in (200, 201):
        return f"更新成功 → {slug}"
    return f"推送失败（POST {status}: {text} / PUT {status2}: {text2}）"


# --------------------------------------------------------------------------- 入口


def main() -> int:
    parser = argparse.ArgumentParser(description="汇总每轮训练进展")
    parser.add_argument("--dataset", default="", help="只处理某个数据集（tsec / vulhub）")
    parser.add_argument("--push", action="store_true", help="推到语雀（需要 YUQUE_TOKEN / YUQUE_REPO）")
    parser.add_argument("--print", action="store_true", help="把 index 打到 stdout")
    args = parser.parse_args()

    names = [args.dataset] if args.dataset else list(DATASETS)
    all_rounds = {name: load_rounds(name) for name in names}
    all_rounds = {name: rounds for name, rounds in all_rounds.items() if rounds}
    if not all_rounds:
        print("还没有任何 run 记录（logs/*-run-*.json）")
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    docs = {}
    for name, rounds in all_rounds.items():
        body = render_dataset(name, rounds)
        path = OUT_DIR / f"{name}.md"
        path.write_text(body, encoding="utf-8")
        docs[name] = body
        print(f"写入 {path.relative_to(ROOT)}（{summarize(rounds)['tasks']} 题）")

    index = render_index(all_rounds)
    (OUT_DIR / "index.md").write_text(index, encoding="utf-8")
    print("写入 docs/train/index.md")
    if args.print:
        print()
        print(index)

    if args.push:
        repo, token = _env("YUQUE_REPO"), _env("YUQUE_TOKEN")
        if not repo or not token:
            print("跳过语雀：需要 YUQUE_TOKEN 与 YUQUE_REPO（如 user/book）")
            return 0
        # 语雀的整库结构（分类书 + 目录顺序）由 yuque_publish 统一维护，
        # 这里不再逐篇推，避免出现「同一篇在两个地方」。
        try:
            import yuque_publish as yp

            yp.pending = yp.build_docs(repo)
            yp.push(yp.Yuque(token, repo))
        except Exception as exc:  # noqa: BLE001 - 推送失败不该影响本地产出
            print(f"语雀推送失败：{exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
