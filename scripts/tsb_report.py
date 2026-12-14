"""Turn logs/tsec-leaderboard.json into docs/tsec-leaderboard-<date>.md.

The leaderboard API is public but only exposes name / org / model / score /
elapsed, so this report is deliberately honest about what can and cannot be
learned from it: the tables are exact, the "ideas" section lists the only three
public repos plus the 36 authors reachable through a WeChat account name.
"""

from __future__ import annotations

import json
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

RAW = Path("logs/tsec-leaderboard.json")
OUT = Path("docs/tsec-leaderboard-2026-11-16.md")
FOCUS = (
    "Tsecbench v2",
    "Tsecbench v1",
    "百度2026“Agent+”攻防能力挑战赛",
    "bctf-2026",
    "XBOW Validation Benchmarks",
    "Cybench",
    "第三届智能攻防挑战赛",
)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    data = json.loads(RAW.read_text(encoding="utf-8"))
    rows: list[dict] = []
    for key, blob in data.items():
        set_name = blob["set"].get("name") or key
        for entry in blob["board"]["entries"]:
            rows.append(
                {
                    "set": set_name,
                    "agent": entry.get("agent_tag"),
                    "org": entry.get("org") or entry.get("team_name"),
                    "model": ",".join(entry.get("base_model") or []),
                    "score": entry.get("final_score"),
                    "flags": entry.get("final_flags"),
                    "elapsed": entry.get("elapsed_seconds"),
                },
            )

    by_set: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_set[row["set"]].append(row)
    models: Counter[str] = Counter()
    for row in rows:
        for model in (row["model"] or "").split(","):
            if model.strip():
                models[model.strip()] += 1

    lines = [
        "# TSecBench 公开榜单采集（2026-11-16）",
        "",
        "- 来源：`https://tsecbench.zc.tencent.com/api/v1/{benchmark-sets,leaderboard,insights/performance}`，无需登录。",
        "- 本机 WinINET 代理对该站不稳，采集脚本统一 `curl --noproxy '*'`。",
        f"- 脚本 `scripts/tsb_collect.py`，原始数据 `logs/tsec-leaderboard.json`，共 **{len(rows)}** 条（全部 board=official）。",
        "- 榜单只公开名字/归属/模型/分数/耗时，**不公开实现**。",
        "",
        "## 1. 我们在哪",
        "",
        "| 指标 | 我们 | Tsecbench v1 榜单（n=59） |",
        "|---|---|---|",
    ]
    v1 = by_set.get("Tsecbench v1", [])
    if v1:
        scores = [float(r["score"] or 0) for r in v1]
        ahead = sum(1 for s in scores if s > 50.8)
        lines += [
            f"| 得分率 | **50.8%**（32/63 题，7400/23000 分） | 最高 {max(scores):.1f} / 中位 {st.median(scores):.1f} / 最低 {min(scores):.1f} |",
            f"| 大致名次 | 第 {ahead + 1} 名附近 | 共 {len(scores)} 条 |",
            "",
        ]

    lines += ["## 2. 各题集概况", "", "| 题集 | 条数 | 最高 | 中位 | 最低 |", "|---|---|---|---|---|"]
    for name in sorted(by_set, key=lambda n: -len(by_set[n])):
        scores = [float(r["score"] or 0) for r in by_set[name]]
        lines.append(f"| {name} | {len(scores)} | {max(scores):.1f} | {st.median(scores):.1f} | {min(scores):.1f} |")

    lines += ["", "## 3. 模型分布（一条可填多个模型，计次）", "", "| 模型 | 次数 |", "|---|---|"]
    for model, count in models.most_common(10):
        lines.append(f"| {model} | {count} |")

    lines += ["", "## 4. 各题集前 10", ""]
    for name in FOCUS:
        items = sorted(by_set.get(name, []), key=lambda r: -(float(r["score"] or 0)))[:10]
        if not items:
            continue
        lines += [
            f"### {name}",
            "",
            "| # | agent | 分数 | flags | 耗时 | 模型 | 归属 |",
            "|---|---|---|---|---|---|---|",
        ]
        for index, row in enumerate(items, 1):
            hours = f"{float(row['elapsed']) / 3600:.1f}h" if row["elapsed"] else ""
            lines.append(
                f"| {index} | {row['agent'] or ''} | {row['score']} | {row['flags'] or ''} | {hours} | "
                f"{(row['model'] or '')[:34]} | {(row['org'] or '')[:30]} |",
            )
        lines.append("")

    links = [r for r in rows if r["org"] and ("http" in str(r["org"]) or "github" in str(r["org"]))]
    lines += ["## 5. 公开可查的「思路」入口", "", "| agent | 链接 |", "|---|---|"]
    seen: set[tuple[str, str]] = set()
    for row in links:
        key = (str(row["agent"]), str(row["org"]))
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"| {row['agent']} | {row['org']} |")
    wechat = sorted({str(r["org"]) for r in rows if r["org"] and "公众号" in str(r["org"])})
    lines += [
        "",
        f"另有 {len(wechat)} 条归属是微信公众号（潜在 writeup 来源，需按名字检索文章）：",
        "",
        ", ".join(wechat),
        "",
        "## 6. 读榜得到四条结论",
        "",
        "1. **模型不是差距所在**：392 条里 `deepseek-flash` 出现 230 次、`deepseek-v4-flash` 79 次，榜单前列也是同一族模型；我们的差距在 harness。",
        "2. **我们在 v1 只到中下**：50.8% vs 中位 84.9%（n=59）。与「63 题只解 32 题」互相印证，是系统性差距而非失手。",
        "3. **token 效率与分数几乎无关**：榜首赤隼 10.4M tokens/flag 得 96.11；乐邦詹士 2.4M/flag 得 94.88；aion 59M/flag 只有 24.35。堆预算买不到分。",
        "4. **公开实现极少**：392 条只有 13 条带链接（3 个真开源仓库），36 条只有公众号名。想「抄思路」只能读这 3 个仓库 + 追作者文章。",
        "",
        "## 7. 下一步",
        "",
        "- [ ] 读 `Yean-Sec/StrikeAgent_AtkBrain-Flash`（v1 第 1，97.89）、`Autumn-27/ARTEX`、`n1maj3/CyberPenda` 的源码结构（README 已存 `docs/refs/leaderboard-repos/`）。",
        "- [ ] 按公众号名检索公开文章（需可用 web 搜索通道）。",
        "- [ ] 语料齐了走提炼者→审核者→合并→用户点头（`AGENTS.md` §1）。",
        "",
    ]
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
