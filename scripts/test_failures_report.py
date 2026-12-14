"""Offline checks for scripts/failures_report.py (no network, no docker)."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_checks = 0


def check(condition: bool, message: str) -> None:
    global _checks
    if not condition:
        raise AssertionError(message)
    _checks += 1
    print(f"  ok  {message}")


def _load():
    spec = importlib.util.spec_from_file_location("failures_report", ROOT / "scripts" / "failures_report.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_themes() -> None:
    mod = _load()
    check(mod.themes_of("ModSecurity 403 blocked the payload") == ["WAF/过滤器绕过"], "WAF 关键词")
    check(mod.themes_of("反向代理过滤") == ["WAF/过滤器绕过"], "中文过滤关键词")
    check(mod.themes_of("nothing here") == ["未归类"], "无关键词落在未归类")
    check("注入" in mod.themes_of("admin' -- SQL injection")[0], "SQL 注入归类")


def test_build_report() -> None:
    mod = _load()
    with tempfile.TemporaryDirectory() as tmp:
        logs = Path(tmp) / "logs"
        (logs / "failures").mkdir(parents=True)
        (logs / "failures" / "x-01.json").write_text(
            json.dumps(
                {
                    "code": "x-01",
                    "difficulty": "hard",
                    "category": "web",
                    "status": "cancelled",
                    "steps": 40,
                    "cost_usd": 0.05,
                    "hypothesis": "JDWP 断点劫持",
                    "ruled_out": ["dirb 无结果", "jdb print 无输出"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (logs / "tsec-run-1.json").write_text(
            json.dumps(
                [
                    {
                        "code": "x-01",
                        "difficulty": "hard",
                        "verified": [],
                        "status": "unsolved",
                        "rounds": [{"steps": 40, "cost_usd": 0.05}],
                    },
                    {
                        "code": "x-02",
                        "difficulty": "easy",
                        "verified": ["flag{a}"],
                        "rounds": [{"steps": 12, "cost_usd": 0.01}],
                    },
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        mod.ROOT = Path(tmp)
        mod.FAILURE_DIR = logs / "failures"
        report = mod.build_report()
    check(report["totals"]["challenges_run"] == 2, "批次里两道题")
    check(report["totals"]["solved"] == 1, "只有一道解出")
    check(report["totals"]["cost_solved"] == 0.01, "解出成本只算解出的题")
    check(report["failures"][0]["dead_ends"][-1].startswith("jdb print"), "保留最后一条死路")
    text = mod.render(report)
    check("x-01" in text and "失败明细" in text, "渲染包含失败明细")
    check("x-02" in text and "SOLVED" in text, "渲染包含批次记录")


def main() -> int:
    test_themes()
    test_build_report()
    print(f"\n{_checks} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
