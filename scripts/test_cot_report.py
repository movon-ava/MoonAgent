"""Offline checks for scripts/cot_report.py."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import cot_report as cr  # noqa: E402


def _trace(tmp: Path) -> Path:
    events = [
        {"type": "start", "challenge": "Demo"},
        {"type": "thinking", "text": "look at the banner"},
        {"type": "tool_call", "tool": "bash", "args": json.dumps({"command": "curl -sv http://x/"}), "step": 1},
        {"type": "thinking", "text": "it is tomcat"},
        {"type": "tool_call", "tool": "update_plan", "step": 2, "args": json.dumps({
            "hypothesis": "CVE-2017-12615 PUT",
            "rule_out": "port 8080 is closed",
            "evidence": "Server: Apache-Coyote/1.5",
            "todos": "[ ] put a jsp",
        })},
        {"type": "plan_injected", "step": 3},
        {"type": "tool_call", "tool": "update_plan", "step": 4, "args": json.dumps({
            "rule_out": "upload via /manager blocked",
            "todos": "[x] put a jsp",
        })},
        {"type": "tool_call", "tool": "submit_flag", "step": 5, "args": json.dumps({"flag": "flag{x}", "evidence": "cat"})},
        {"type": "stalled", "step": 6},
    ]
    path = tmp / "trace-demo-x.jsonl"
    path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events), encoding="utf-8")
    return path


def main() -> int:
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        tp = _trace(tmp)
        info = cr.read_trace(tp)
        assert info["counts"]["thinking"] == 2, info["counts"]
        assert info["counts"]["tool_call"] == 4, info["counts"]
        assert info["counts"]["stalled"] == 1
        plan = info["plan"]
        assert plan["hypothesis"] == "CVE-2017-12615 PUT", plan
        assert len(plan["ruled_out"]) == 2, plan["ruled_out"]
        assert plan["evidence"] == ["Server: Apache-Coyote/1.5"], plan["evidence"]
        assert plan["todos"] == ["[x] put a jsp"], plan["todos"]
        # first call sets hypothesis + one dead end; second only adds a dead end
        assert plan["revisions"] == 2, plan["revisions"]

        rec = {"lab": "demo", "status": "flag_found", "steps": 5, "cost_usd": 0.01, "trace": str(tp)}
        row = cr.summarise(rec)
        assert row["thinking"] == 2 and row["tool_calls"] == 4 and row["plan_updates"] == 2, row
        assert row["ruled_out"] == 2 and row["evidence"] == 1
        table = cr.render([row])
        assert "| `demo` | ✅解出 | 5 |" in table, table
        assert "合计：1/1 解出" in table
        assert "CVE-2017-12615 PUT" in table

        # missing trace must not explode the report
        row2 = cr.summarise({"lab": "ghost", "status": "error", "steps": 0, "cost_usd": 0})
        assert row2["thinking"] == 0 and row2["draft"] == ""
        assert "💥出错" in cr.render([row2])

        # Blind vulhub runs name their artifacts after the trace's challenge
        # handle while the run record names the lab.  The report must follow the
        # trace name and prefer it over a stale, lab-named notebook.
        logs = tmp / "logs"
        drafts = tmp / "chains" / "_drafts"
        (logs / "memory").mkdir(parents=True)
        drafts.mkdir(parents=True)
        (logs / "memory" / "web-acc710.md").write_text(
            "- [11-15 12:50 evidence] PUT 201\n- [11-15 12:50 flag] flag{x}\n- [11-15 12:51 plan] HYPOTHESIS: PUT\n",
            encoding="utf-8",
        )
        (logs / "memory" / "tomcat_CVE-2017-12615.md").write_text(
            "\n".join(f"- stale {i}" for i in range(5)), encoding="utf-8"
        )
        (drafts / "web-acc710.md").write_text("## 1. 侦察\n## 2. 利用\n", encoding="utf-8")
        blind = tmp / "trace-web-acc710-model-2.jsonl"
        blind.write_text(
            "\n".join(
                json.dumps(e, ensure_ascii=False)
                for e in [
                    {"type": "start", "challenge": "web-acc710"},
                    {"type": "thinking", "text": "fingerprint"},
                    {"type": "tool_call", "tool": "bash", "args": json.dumps({"command": "curl -s -D- http://h:8080/"})},
                    {"type": "tool_result", "tool": "bash", "result": "Server: Apache-Coyote/1.1"},
                    {"type": "tool_call", "tool": "submit_flag", "args": json.dumps({"flag": "flag{x}", "evidence": "PUT 201"})},
                ]
            ),
            encoding="utf-8",
        )
        old_logs, old_drafts = cr.LOGS, cr.DRAFTS
        cr.LOGS, cr.DRAFTS = logs, drafts
        try:
            row3 = cr.summarise(
                {"lab": "tomcat/CVE-2017-12615", "status": "flag_found", "steps": 9, "trace": str(blind)}
            )
        finally:
            cr.LOGS, cr.DRAFTS = old_logs, old_drafts
        assert row3["challenge"] == "web-acc710", row3
        assert row3["memory_lines"] == 3, row3["memory_lines"]
        assert row3["draft"].endswith("web-acc710.md") and row3["draft_stages"] == 2, row3

    print("ALL COT REPORT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
