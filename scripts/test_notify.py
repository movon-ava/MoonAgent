"""Checks for the operator notification layer (no network, no credentials)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import notify  # noqa: E402

passed = 0
failed: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    global passed
    if condition:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed.append(name)
        print(f"  FAIL {name} {detail}")


def test_channels() -> None:
    print("channels")
    check("none", notify.channels({}) == [])
    check("pushplus", notify.channels({"PUSHPLUS_TOKEN": "t"}) == ["pushplus"])
    env = {"PUSHPLUS_TOKEN": "t", "FEISHU_WEBHOOK": "https://x/hook/1", "WECOM_WEBHOOK": "https://q/?key=1"}
    check("all three in order", notify.channels(env) == ["pushplus", "feishu", "wecom"])
    check("blank token ignored", notify.channels({"PUSHPLUS_TOKEN": "   "}) == [])


def test_payloads() -> None:
    print("payloads")
    jobs = notify._payloads("T", "B", {"PUSHPLUS_TOKEN": "tok"})
    check("one job", len(jobs) == 1)
    name, url, payload = jobs[0]
    check("pushplus url", name == "pushplus" and url.endswith("/send"))
    check("markdown template", payload["template"] == "markdown")
    check("wechat channel", payload["channel"] == "wechat")
    check("title carried", payload["title"] == "T")
    check("body carried", payload["content"] == "B")
    check("empty body falls back to title", notify._payloads("T", "", {"PUSHPLUS_TOKEN": "x"})[0][2]["content"] == "T")
    feishu = notify._payloads("T", "B", {"FEISHU_WEBHOOK": "https://h"})[0][2]
    check("feishu card", feishu["msg_type"] == "interactive" and feishu["card"]["header"]["title"]["content"] == "T")
    wecom = notify._payloads("T", "B", {"WECOM_WEBHOOK": "https://w"})[0][2]
    check("wecom markdown", wecom["msgtype"] == "markdown" and "**T**" in wecom["markdown"]["content"])


def test_results_body() -> None:
    print("results_body")
    rows = [
        {"task": "a", "status": "solved", "cost_usd": 0.01, "steps": 5},
        {"task": "b", "status": "timeout", "cost_usd": 0.02, "steps": 7},
        {"task": "c", "status": "solved", "cost_usd": 0.03, "steps": 9},
    ]
    body = notify.results_body(rows)
    check("solved count", "2/3 solved" in body)
    check("cost summed", "0.0600" in body)
    check("steps summed", "21" in body)
    check("solved names", "a" in body and "c" in body)
    check("missed named with status", "b(timeout)" in body)
    empty = notify.results_body([])
    check("empty batch", "0/0 solved" in empty)


def test_send_paths() -> None:
    print("send")
    check("no channel -> nothing sent", asyncio.run(notify.send("t", "b", env={})) == [])
    check("disabled -> nothing sent", asyncio.run(notify.send("t", "b", env={"NOTIFY_ENABLED": "0", "PUSHPLUS_TOKEN": "x"})) == [])
    names = asyncio.run(notify.send("t", "b", env={"PUSHPLUS_TOKEN": "x", "FEISHU_WEBHOOK": "https://h"}, dry_run=True))
    check("dry run reports every channel", names == ["pushplus", "feishu"])
    check("flag variants", asyncio.run(notify.send("t", "b", env={"NOTIFY_ENABLED": "false", "PUSHPLUS_TOKEN": "x"})) == [])


def main() -> int:
    for test in (test_channels, test_payloads, test_results_body, test_send_paths):
        test()
    print(f"\n{passed} passed, {len(failed)} failed")
    for name in failed:
        print(f"  - {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
