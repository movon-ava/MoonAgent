"""Checks for the two operating profiles and their prompt rendering."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.profiles import get_profile, profile_names, render_profile  # noqa: E402
from backend.prompts import ChallengeMeta, build_prompt  # noqa: E402

PASS = 0
FAIL = 0


def check(ok: bool, what: str) -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS {what}")
    else:
        FAIL += 1
        print(f"  FAIL {what}")


def main() -> int:
    check(profile_names() == ["ctf", "pentest", "audit"], "three profiles registered")
    check(get_profile(None).key == "ctf", "missing name falls back to ctf")
    check(get_profile("").key == "ctf", "empty name falls back to ctf")
    check(get_profile("PENTEST").key == "pentest", "aliases are case-insensitive")
    check(get_profile("渗透").key == "pentest", "chinese alias resolves")
    check(get_profile("awd").key == "pentest", "awd maps to pentest")
    check(get_profile("nonsense").key == "ctf", "unknown name falls back to ctf")

    ctf = "\n".join(render_profile("ctf"))
    pentest = "\n".join(render_profile("pentest"))
    check("授权边界" in ctf and "授权边界" in pentest, "both profiles state the scope")
    check("思维链积累" in ctf and "思维链积累" in pentest, "both profiles keep accumulation")
    check(
        "没有 `update_plan`" in ctf,
        "tool-less rendering says the plan tool is absent",
    )
    check("NOTES.md" in ctf, "tool-less rendering points at NOTES.md")
    with_plan = "\n".join(render_profile("ctf", has_plan_tool=True))
    check("update_plan" in with_plan, "plan-aware rendering names update_plan")
    check("NOTES.md" not in with_plan, "plan-aware rendering drops the file fallback")
    check("flag" in ctf.lower(), "ctf profile talks about flags")
    check("证据" in pentest and "范围" in pentest, "pentest profile demands evidence and scope")
    check("不做破坏" in pentest or "不做破坏性" in pentest, "pentest profile forbids damage")

    meta = ChallengeMeta(name="e1-01", category="web")
    ctf_prompt = build_prompt(meta, [])
    pentest_prompt = build_prompt(meta, [], profile="pentest")
    check("CTF 解题" in ctf_prompt, "default prompt uses the ctf profile")
    check("授权攻防渗透" in pentest_prompt, "pentest prompt uses the pentest profile")
    check("红队渗透测试专家" in pentest_prompt, "pentest persona is used")
    check("资深 CTF 解题专家" in ctf_prompt, "ctf persona is preserved")
    check("OPERATING PROFILE" in ctf_prompt, "profile section rendered")
    check(
        ctf_prompt.index("OPERATING PROFILE") < ctf_prompt.index("## Instructions"),
        "profile comes before the instructions",
    )
    check("思维链积累" in pentest_prompt, "pentest prompt keeps accumulation")
    check(
        "update_plan" in build_prompt(meta, [], has_plan_tool=True),
        "plan tool is advertised when available",
    )

    print(f"\n{PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
