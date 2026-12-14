"""Checks for the tool facts we publish to the solver (not the tool facts we wish).

2026-11-19: ``backend/prompts.py`` told every RE/pwn run that pyghidra is
installed and showed an ``open_program`` snippet.  The image ships the pyghidra
wrapper but no Ghidra core, so every call raised ``GHIDRA_INSTALL_DIR`` and 34
traces spent steps discovering it.  ``knowledge/re.md`` and
``skills/re/upx-unpack.md`` carried the same claim.

These checks are cheap and static on purpose: they run without Docker, so they
can gate every commit, and they fail loudly when someone re-adds a tool that the
image does not have.  ``TestImageProbe`` (tests/test_selfchecks.py) is the
counterpart that actually inspects the built image.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import knowledge, skills  # noqa: E402
from backend.memory import mask_flags  # noqa: E402
from backend.prompts import ChallengeMeta, build_prompt  # noqa: E402

# 「赛事 + 年份」标题坐标 = 题解体例（docs/offensive-skills-review.md T6）。
COORD_RE = re.compile(r"\((?:[A-Za-z0-9]+)CTF 20\d\d\)")
SOLUTION_MARKERS = ("分线机制", "查表置换", "约束求解")
CONTENT_DIRS = ("skills", "chains", "knowledge")

CHECKS = 0
FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{(' — ' + detail) if detail and not ok else ''}")
    if not ok:
        FAILURES.append(name)


def _prompt_for(category: str) -> str:
    meta = ChallengeMeta(name="probe", category=category, description="probe")
    return build_prompt(meta, [])


def check_prompt_drops_the_ghidra_claim() -> None:
    text = _prompt_for("reverse")
    check("the RE prompt mentions the x86_64 sandbox", "x86_64" in text)
    check("the RE prompt no longer advertises pyghidra", "pyghidra** is installed" not in text)
    check(
        "the RE prompt drops the 'installed for decompilation' claim",
        "is installed for decompilation" not in text,
    )
    check("the RE prompt warns pyghidra will fail", "GHIDRA_INSTALL_DIR" in text)
    check("the RE prompt names the working decompiler path", "pdc" in text)


def check_prompt_has_the_exec_gate() -> None:
    text = _prompt_for("reverse")
    check("the RE prompt carries the exec gate", "Exec gate" in text)
    check("the exec gate says chmod +x early", "chmod +x" in text)
    check("the exec gate reads file/readelf before deciding", "readelf -h" in text)
    check("the exec gate keeps qemu as the last resort", "qemu-<arch>" in text)
    check(
        "the exec gate does not equate Permission denied with an arch mismatch",
        "mode bit" in text,
    )
    pwn_text = _prompt_for("pwn")
    check("a pwn challenge also gets the exec gate", "Exec gate" in pwn_text)



def check_prompt_is_absent_for_web() -> None:
    text = _prompt_for("web")
    check("a web challenge gets no binary-analysis section", "## Binary Analysis" not in text)


def check_knowledge_says_the_same() -> None:
    text = (ROOT / "knowledge" / "re.md").read_text(encoding="utf-8")
    check("knowledge/re.md records the real architecture", "x86_64" in text)
    check("knowledge/re.md states Ghidra is absent", "没有 Ghidra 本体" in text)
    check("knowledge/re.md records the wordlist gap", "ffuf" in text and "不存在" in text)


def check_re_digest_is_clean() -> None:
    text = knowledge.digest("re")
    check("the re digest no longer claims pyghidra is scriptable", "pyghidra 可用脚本化" not in text)
    check("the re digest keeps the GHIDRA_INSTALL_DIR failure", "GHIDRA_INSTALL_DIR" in text)
    check("the re digest fits the digest budget", len(text) <= 2600, f"{len(text)} chars")
    web = knowledge.digest("web")
    check("the web digest carries no re-only tool facts", "pyghidra" not in web.lower())


def check_probe_card_is_loadable() -> None:
    card = next((s for s in skills.catalog() if s.name == "re/toolchain-truth"), None)
    check("the probe card parses through skills.py inline-list frontmatter", card is not None)
    if card is None:
        return
    check(
        "the probe card is scoped to re/pwn",
        card.categories == ("re", "pwn") and bool(card.triggers),
        f"categories={card.categories} triggers={card.triggers}",
    )
    check(
        "the probe card is marked verified today",
        card.last_verified == "2026-11-19" and card.confidence == "verified",
        f"{card.last_verified} / {card.confidence}",
    )
    check("the probe card fits the fact budget", len(card.body) <= 1400, f"{len(card.body)} chars")
    check(
        "the probe card carries both probe commands",
        "'pdg'" in card.body and "iname '*ghidra*'" in card.body,
    )
    check("the probe card states the fallback rule", "兜底" in card.body)
    check(
        "the probe card hardcodes no version number",
        not re.search(r"\b\d+\.\d+\.\d+\b", card.body),
    )
    for section in ("## 适用", "## 步骤", "## 判据", "## 失败分支"):
        check(f"the probe card has {section.strip('# ')}", section in card.body)


def check_skill_index_budget() -> None:
    index = skills.index_text()
    check("the skill index stays inside INDEX_CHARS", len(index) <= 1600, f"{len(index)} chars")
    check(
        "the probe card appears in the index",
        "re/toolchain-truth" in index,
    )



def check_skill_says_the_same() -> None:
    text = (ROOT / "skills" / "re" / "upx-unpack.md").read_text(encoding="utf-8")
    check("the unpack skill points at r2 instead of Ghidra", "没有 Ghidra" in text)
    check("the unpack skill keeps a usable OEP command", "pdf @ entry0" in text)


def check_tools_note_matches_the_image() -> None:
    text = (ROOT / "sandbox" / "sandbox-tools.txt").read_text(encoding="utf-8")
    check("the tools note says x86_64", "runs x86_64" in text)
    check("the tools note says ARM64 is gone", "ARM64." not in text)
    check("the tools note says Ghidra is missing", "Ghidra is NOT installed" in text)
    check("the tools note says ffuf is missing", "ffuf`/`gobuster" in text)
    check(
        "the tools note drops the incident narrative",
        "2026-11-19" not in text and "40 steps" not in text,
    )
    check(
        "the tools note points at uname/file as authoritative",
        "`uname -m` and `file ./bin` are authoritative" in text,
    )


def _content_files():
    for name in CONTENT_DIRS:
        base = ROOT / name
        pattern = "*.md" if name == "knowledge" else "**/*.md"
        yield from sorted(base.glob(pattern))


def check_no_flag_shaped_literals() -> None:
    offenders = [
        str(path.relative_to(ROOT))
        for path in _content_files()
        if mask_flags(path.read_text(encoding="utf-8")) != path.read_text(encoding="utf-8")
    ]
    check(
        "skills/chains/knowledge hold no flag-shaped literal",
        not offenders,
        ", ".join(offenders[:5]),
    )


def check_docs_carry_no_writeups() -> None:
    # 坐标检查对所有文档生效；行内代码里的坐标是「测试夹具」引用，先剥掉再查。
    for path in sorted((ROOT / "docs").glob("*.md")):
        text = re.sub(r"`[^`\n]*`", "", path.read_text(encoding="utf-8"))
        hit = COORD_RE.search(text)
        check(f"docs/{path.name} has no event+year heading", hit is None, hit.group(0) if hit else "")
    # 解法复述只针对提炼方案：审核文档本身要把这三个词当作检查标的写出来。
    plan = (ROOT / "docs" / "offensive-skills-extraction-plan.md").read_text(encoding="utf-8")
    hits = [marker for marker in SOLUTION_MARKERS if marker in plan]
    check(
        "the extraction plan retells no solution structure",
        not hits,
        ", ".join(hits),
    )


def check_detectors_catch_synthetic_leaks() -> None:
    sample = "FLAG{deadbeefcafe}\n## some trick (FakeCTF 2099)\n"
    check("the flag detector catches a synthetic flag", mask_flags(sample) != sample)
    check("the coordinate detector catches a synthetic heading", bool(COORD_RE.search(sample)))


def main() -> int:
    check_prompt_drops_the_ghidra_claim()
    check_prompt_has_the_exec_gate()
    check_prompt_is_absent_for_web()
    check_knowledge_says_the_same()
    check_re_digest_is_clean()
    check_probe_card_is_loadable()
    check_skill_index_budget()
    check_skill_says_the_same()
    check_tools_note_matches_the_image()
    check_no_flag_shaped_literals()
    check_docs_carry_no_writeups()
    check_detectors_catch_synthetic_leaks()
    print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
