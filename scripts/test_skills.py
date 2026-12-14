"""Self-check for the skills catalogue (backend/skills.py + use_skill tool)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import skills  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.prompts import ChallengeMeta, build_prompt  # noqa: E402
from backend.tools.skill_tool import use_skill  # noqa: E402

CHECKS = 0


def check(condition: bool, label: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        raise SystemExit(f"FAIL: {label}")
    print(f"ok: {label}")


def main() -> None:
    folder = skills.resolve_dir("skills")
    items = skills.catalog(folder)
    check(len(items) >= 10, f"catalogue has {len(items)} skills")
    check(len({s.name for s in items}) == len(items), "skill names are unique")

    expected = {
        "pwn/format-string",
        "pwn/ret2libc-leak",
        "pwn/heap-tcache",
        "web/ssti",
        "web/jwt-bypass",
        "web/php-deserialization",
        "re/upx-unpack",
        "re/pyc-and-dotnet",
        "crypto/rsa-classic",
        "misc/stego-and-zip",
        "misc/online-tools",
    }
    check(expected <= {s.name for s in items}, "all expected skills present")

    fmt = next(s for s in items if s.name == "pwn/format-string")
    check("fmtstr_payload" in fmt.body, "format-string body has the payload helper")
    check(bool(fmt.description) and bool(fmt.when_to_use), "frontmatter fields parsed")
    check(fmt.categories == ("pwn",), "categories parsed as a tuple")
    check("fmtstr" in fmt.keywords, "keywords parsed")

    index = skills.index_text("pwn")
    check("pwn/format-string" in index, "index lists pwn skills")
    check(len(index) <= skills.INDEX_CHARS, "index respects the size budget")
    check(index.splitlines()[0].startswith("- `pwn/"), "same-category skills come first")

    ranked = skills.match("crypto", "我们拿到了 n e c 三组 RSA", limit=2)
    check(bool(ranked) and ranked[0].name == "crypto/rsa-classic", "match ranks by category")

    rev = [s.name for s in skills.match("REVRESE", "RE6 ez_go", limit=3, directory=folder)]
    check(
        {"re/pyc-and-dotnet", "re/upx-unpack"} <= set(rev) and all(name.startswith("re/") for name in rev),
        "REVRESE maps onto the re skills",
    )

    check([s.name for s in skills.match("no-such-direction", "", limit=2, directory=folder)] == [],
          "unrelated category yields no recommendation")

    check(skills.body("web/ssti", folder) is not None, "body() returns text")
    check(skills.body("nope/nothing", folder) is None, "body() is None for unknown")

    settings = Settings(_env_file=None)
    ctx = SimpleNamespace(deps=SimpleNamespace(settings=settings, challenge_name="demo"))

    loaded = asyncio.run(use_skill(ctx, "web/ssti"))
    check("{{7*7}}" in loaded, "use_skill returns the body")
    missing = asyncio.run(use_skill(ctx, "does/not-exist"))
    check("Unknown skill" in missing and "web/ssti" in missing, "use_skill lists alternatives")

    disabled = asyncio.run(use_skill(SimpleNamespace(
        deps=SimpleNamespace(settings=Settings(_env_file=None, skills_dir="no-such-dir"), challenge_name="demo")
    ), "web/ssti"))
    check("Unknown skill" in disabled and "(none installed)" in disabled, "empty dir degrades cleanly")

    prompt = build_prompt(ChallengeMeta(name="x", category="pwn"), [], skills_index=index)
    check("## 可用技能" in prompt and "pwn/format-string" in prompt, "prompt carries the index")
    reco = build_prompt(
        ChallengeMeta(name="RE6", category="REVRESE"), [], skills_index=index, skills_reco="`re/upx-unpack`"
    )
    check("优先加载" in reco and "re/upx-unpack" in reco, "prompt carries the recommendation")
    plain = build_prompt(ChallengeMeta(name="x", category="pwn"), [])
    check("## 可用技能" not in plain, "prompt omits the section when disabled")

    schema = (ROOT / "backend" / "settings_schema.py").read_text(encoding="utf-8")
    check('Setting("skills_enabled", "SKILLS_ENABLED"' in schema, "schema has skills_enabled")
    check('"skills_enabled"' in schema, "panel exposes skills_enabled")

    cli = (ROOT / "backend" / "cli.py").read_text(encoding="utf-8")
    check('"--skills/--no-skills"' in cli, "cli has --skills/--no-skills")
    check("settings.skills_enabled = bool(skills_enabled)" in cli, "cli applies the flag")

    assets = (ROOT / "scripts" / "webui_assets.py").read_text(encoding="utf-8")
    check('id="skills_enabled"' in assets, "panel has the checkbox")

    solver = (ROOT / "backend" / "agents" / "solver.py").read_text(encoding="utf-8")
    check("tools.append(use_skill)" in solver or "tools += [use_skill, search_skills]" in solver,
          "solver registers use_skill")
    check("skills.index_text(" in solver, "solver injects the index")

    # --- trigger / verify / confidence (the review's 95-line extension) -------
    tmp = ROOT / "logs" / "_skill-fix"
    import shutil

    shutil.rmtree(tmp, ignore_errors=True)  # a crashed run must not leak into this one
    (tmp / "web").mkdir(parents=True, exist_ok=True)
    (tmp / "_candidates").mkdir(parents=True, exist_ok=True)
    (tmp / "_retired").mkdir(parents=True, exist_ok=True)
    (tmp / "web" / "demo.md").write_text(
        "---\n"
        "name: web/demo\n"
        "description: demo\n"
        "when_to_use: 看到 DEMO-BANNER 时\n"
        "categories: [web]\n"
        "keywords: [demo]\n"
        "triggers: [demo-banner, /switch_personal_path]\n"
        "verify: \"curl -s 'http://T/switch_personal_path?path=/tmp'\"\n"
        "source: \"trace:logs/x.log\"\n"
        "confidence: verified\n"
        "last_verified: 2026-11-15\n"
        "applies_to: \"<9.4\"\n"
        "cost_tokens: 460\n"
        "---\n"
        "1) 步骤\n",
        encoding="utf-8",
    )
    (tmp / "_candidates" / "stub.md").write_text(
        "---\nname: staged\nwhen_to_use: x\n---\nbody\n", encoding="utf-8"
    )
    (tmp / "_retired" / "old.md").write_text(
        "---\nname: retired\nwhen_to_use: x\n---\nbody\n", encoding="utf-8"
    )
    staged = skills.catalog(tmp)
    check([s.name for s in staged] == ["web/demo"], "catalog skips _candidates and _retired")
    parsed = staged[0]
    check(parsed.triggers == ("demo-banner", "/switch_personal_path"), "triggers parsed")
    check(parsed.verify.startswith("curl -s"), "verify parsed")
    check(parsed.confidence == "verified" and parsed.cost_tokens == 460, "confidence + cost parsed")
    check(parsed.last_verified == "2026-11-15" and parsed.applies_to == "<9.4", "freshness fields parsed")

    by_trigger = skills.match("misc", "HTTP 响应显示 DEMO-BANNER powered", limit=2, directory=tmp)
    check([s.name for s in by_trigger] == ["web/demo"], "a trigger hit outranks a category miss")
    two_hits = skills.match("", "DEMO-BANNER and /switch_personal_path", limit=2, directory=tmp)
    check(len(two_hits) == 1, "trigger scoring runs without a category")
    nothing = skills.match("misc", "completely unrelated text", limit=2, directory=tmp)
    check(nothing == [], "no trigger and no category means no recommendation")

    found = skills.search("switch_personal_path", directory=tmp)
    check([s.name for s in found] == ["web/demo"], "search finds a skill by trigger")
    check(skills.search("", directory=tmp) == [], "empty search query yields nothing")
    check(skills.search("nonexistentterm", directory=tmp) == [], "a miss is a miss, not an error")

    susp = (tmp / "web" / "suspect.md")
    susp.write_text(
        "---\nname: web/suspect\ndescription: d\nwhen_to_use: w\ncategories: [web]\n"
        "keywords: [demo]\nconfidence: suspect\n---\nbody\n",
        encoding="utf-8",
    )
    ranked2 = [s.name for s in skills.match("web", "demo", limit=5, directory=tmp)]
    check(ranked2[0] == "web/demo" and "web/suspect" in ranked2, "suspect still matches but ranks lower")
    check(skills.summarize(parsed).startswith("看到 DEMO-BANNER"), "summarize() is one line")

    env = (ROOT / ".env.example").read_text(encoding="utf-8")
    check("SKILLS_ENABLED=1" in env and "SKILLS_DIR=skills" in env, ".env.example documents skills")

    # The runtime hint: a blind brief says nothing, the observation does.
    from backend.agents.solver import TracingToolset

    helper = TracingToolset.__new__(TracingToolset)
    helper.skill_dir = None
    helper.skill_category = "web"
    helper._skills_hinted = set()
    check(helper.skill_hint("DEMO-BANNER", 9) == "", "no hint when skills are off")

    helper.skill_dir = tmp
    check(helper.skill_hint("DEMO-BANNER", 10) == "", "hints only fire every third step")
    first = helper.skill_hint("DEMO-BANNER", 3)
    check("web/demo" in first and "use_skill" in first, "a fingerprint in the output points at the skill")
    second_hint = helper.skill_hint("DEMO-BANNER", 6)
    check("web/demo" not in second_hint, "a hinted skill is never repeated")
    check(helper.skill_hint("nothing relevant here", 12) == "", "no match means no hint")

    import shutil

    shutil.rmtree(tmp, ignore_errors=True)

    print(f"ALL SKILLS CHECKS PASSED ({CHECKS} checks)")


if __name__ == "__main__":
    main()
