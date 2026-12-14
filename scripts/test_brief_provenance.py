"""Checks that a challenge brief does not carry its provenance into the prompt.

2026-11-19: the CTF2 platform appends a trailer naming the original event and its
official repository.  ``not-baby-parallelism`` then recalled "DiceCTF 2023" in
seven thinking blocks and ``winxy-pistol`` in two, each time trying to remember
the published answer instead of deriving it.  A training run must not be handed
the name of the event its challenge came from.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.prompts import ChallengeMeta, build_prompt, strip_provenance  # noqa: E402

CHECKS = 0
FAILURES: list[str] = []

SAMPLE = """\
According to my timing experiments, sequential is still empirically faster.

Run with `pppp -n [threads] -i [in] -o [out]`

---

**题目来源**：DiceCTF 2023（作者 jyu）· 官方仓库 \
[dicegang/dicectf-2023-challenges](https://github.com/dicegang/x) · 许可 AGPL-3.0"""


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{(' — ' + detail) if detail and not ok else ''}")
    if not ok:
        FAILURES.append(name)


def main() -> int:
    kept = strip_provenance(SAMPLE)
    check("the brief survives", "timing experiments" in kept)
    check("the run command survives", "pppp -n" in kept)
    check("the event name is gone", "DiceCTF" not in kept, kept)
    check("the repository link is gone", "github.com" not in kept, kept)
    check("the licence line is gone", "AGPL-3.0" not in kept, kept)
    check("the separator line is gone", "---" not in kept, kept)

    check("a description without provenance is unchanged", strip_provenance("just  a   brief") == "just  a   brief")
    check("an empty description stays empty", strip_provenance("") == "")

    banner = "来源：DiceCTF 2025 官方题\n\nFind the flag in the binary."
    check("a leading banner is dropped too", "DiceCTF" not in strip_provenance(banner))

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        # Write real YAML (a block scalar), not repr(): the point is to check the
        # loader path, so the metadata file must look like one the platform writes.
        (folder / "metadata.yml").write_text(
            "name: demo\ncategory: REVERSE\ndescription: |\n"
            + "\n".join("  " + line for line in SAMPLE.splitlines())
            + "\n",
            encoding="utf-8",
        )
        meta = ChallengeMeta.from_yaml(folder / "metadata.yml")
        prompt = build_prompt(meta, [])
        check("from_yaml strips the trailer", "DiceCTF" not in meta.description)
        check("the rendered prompt carries no event name", "DiceCTF" not in prompt)
        check("the rendered prompt keeps the brief", "timing experiments" in prompt)

    print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
