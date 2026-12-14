"""Memory must never hand the next run the answer, and each batch starts clean.

Two failures from 2026-11-18 drive these checks:

* ``logs/memory/time-travel.md`` held the full flag, so the second batch recalled
  it in step 2 - before the handout was unpacked. The mask is now applied on
  write *and* on read (old files are still on disk).
* notebooks outlived their batch, so "we already solved this" arrived as a hint.
  ``start_batch()`` archives them once per run.

    python scripts/test_memory_mask.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import memory  # noqa: E402

checks = 0
failures: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    global checks
    checks += 1
    if not condition:
        failures.append(f"{name}{' — ' + detail if detail else ''}")


def _redirect(root: Path) -> None:
    """Point the module at a throwaway directory tree."""
    memory.MEM_DIR = root / "memory"
    memory.ARCHIVE_DIR = memory.MEM_DIR / "_archive"
    memory.BATCH_MARKER = memory.MEM_DIR / ".batch"
    memory.MEM_DIR.mkdir(parents=True, exist_ok=True)


def check_mask_values() -> None:
    check(
        "a flag value is replaced",
        memory.mask_flags("dice{d3t4rm1n1NanT5_c4n}") == "dice{…}",
        memory.mask_flags("dice{d3t4rm1n1NanT5_c4n}"),
    )
    check(
        "the prefix survives so the next run still learns the shape",
        memory.mask_flags("sun{p33p_d1s_fl@g_y0!}").startswith("sun{"),
    )
    check("ordinary prose is untouched", memory.mask_flags("no flag here") == "no flag here")
    check("code braces without a flag-ish body survive", memory.mask_flags("set{abc}") == "set{abc}")
    check(
        "an all-letter flag is masked too",
        memory.mask_flags("SYC{SAFEHAVEN}") == "SYC{…}",
        memory.mask_flags("SYC{SAFEHAVEN}"),
    )
    check(
        "a python f-string is not a flag",
        memory.mask_flags('f"{amount:.2f}"') == 'f"{amount:.2f}"',
    )
    check(
        "a dict literal is not a flag",
        memory.mask_flags('json {"key": 1}') == 'json {"key": 1}',
    )
    check("empty input is safe", memory.mask_flags("") == "")
    # A length floor alone missed short bodies like flag{real}; a flag-ish
    # prefix now masks at any length.
    check(
        "a short all-letter flag is masked",
        memory.mask_flags("flag{real}") == "flag{…}",
        memory.mask_flags("flag{real}"),
    )
    check(
        "a one-character flag body is masked",
        memory.mask_flags("flag{a}") == "flag{…}",
        memory.mask_flags("flag{a}"),
    )
    check(
        "a platform prefix is masked whatever the length",
        memory.mask_flags("CTF2{a78d0d61}") == "CTF2{…}",
        memory.mask_flags("CTF2{a78d0d61}"),
    )
    check(
        "an unrelated brace word stays readable",
        memory.mask_flags("curl{hdr}") == "curl{hdr}",
        memory.mask_flags("curl{hdr}"),
    )
    # An ASCII-only allow-list let ``moectf{中文}`` through two scrub passes.
    check(
        "a flag with a CJK body is masked",
        memory.mask_flags("moectf{中文flag}") == "moectf{…}",
        memory.mask_flags("moectf{中文flag}"),
    )
    check(
        "a short CJK body is masked too",
        memory.mask_flags("flag{中文}") == "flag{…}",
        memory.mask_flags("flag{中文}"),
    )
    # Real flags are free-form sentences: an allow-list stopped at the first
    # space and left ``flag{We are fsociety, we are finally free}`` in the clear.
    check(
        "a flag whose body is a sentence is masked",
        memory.mask_flags("flag{We are fsociety, we are finally free}") == "flag{…}",
        memory.mask_flags("flag{We are fsociety, we are finally free}"),
    )
    check(
        "quotes, slashes and full-width punctuation survive masking too",
        memory.mask_flags("moectf{5s7v-i5- / th3-m41n-w4y，dio}") == "moectf{…}",
        memory.mask_flags("moectf{5s7v-i5- / th3-m41n-w4y，dio}"),
    )
    check(
        "an unclosed brace on one line still masks to the line end",
        memory.mask_flags("HTB{DID YOU KNOW ABOUT THE TRITHEMIUS CIPHER?!}") == "HTB{…}",
        memory.mask_flags("HTB{DID YOU KNOW ABOUT THE TRITHEMIUS CIPHER?!}"),
    )


def check_note_masks_on_write() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        _redirect(Path(tmp))
        memory.note("time-travel", "flag", "dice{d3t4rm1n1NanT5_c4n}")
        body = memory.path_for("time-travel").read_text(encoding="utf-8")
        check("note() wrote the masked value", "dice{…}" in body, body)
        check("note() did not write the raw value", "d3t4rm1n1NanT5" not in body, body)
        check("the note still records the kind", "flag]" in body, body)


def check_digest_masks_on_read() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        _redirect(Path(tmp))
        path = memory.path_for("legacy")
        path.write_text("- [11-18 17:08 flag] dice{old_value_1234}\n", encoding="utf-8")
        digest = memory.digest("legacy")
        check("digest() masks a notebook written before the mask existed", "old_value_1234" not in digest, digest)
        check("digest() keeps the prefix", "dice{…}" in digest, digest)
        check("a missing notebook digests to empty", memory.digest("never-seen") == "")


def check_start_batch_archives() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        _redirect(Path(tmp))
        memory.note("b-01", "plan", "try the pickle path")
        memory.note("b-02", "note", "second notebook")
        archived = memory.start_batch(keep=False)
        check("both notebooks were archived", len(archived) == 2, str(archived))
        check("live notebooks are gone", not memory.path_for("b-01").exists())
        check("the archive kept a copy", any(memory.ARCHIVE_DIR.glob("b-01-*.md")))
        check("the batch marker exists", memory.BATCH_MARKER.exists())
        check("a re-entrant call is a no-op", memory.start_batch(keep=False) == [])

        memory.note("b-03", "plan", "written inside this batch")
        check("notes written after the start survive", memory.path_for("b-03").exists())


def check_start_batch_keep() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        _redirect(Path(tmp))
        memory.note("kept", "plan", "keep me")
        check("keep=True archives nothing", memory.start_batch(keep=True) == [])
        check("the notebook survived", memory.path_for("kept").exists())

    with tempfile.TemporaryDirectory() as tmp:
        _redirect(Path(tmp))
        memory.note("env-kept", "plan", "keep me too")
        os.environ["CTF_KEEP_MEMORY"] = "1"
        try:
            check("CTF_KEEP_MEMORY=1 archives nothing", memory.start_batch() == [])
        finally:
            os.environ.pop("CTF_KEEP_MEMORY", None)
        check("the notebook survived the env opt-out", memory.path_for("env-kept").exists())


def main() -> int:
    check_mask_values()
    check_note_masks_on_write()
    check_digest_masks_on_read()
    check_start_batch_archives()
    check_start_batch_keep()
    for failure in failures:
        print(f"FAIL {failure}")
    print(f"\n{checks - len(failures)}/{checks} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
