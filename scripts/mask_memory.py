"""Scrub plaintext flags out of the per-challenge notebooks.

Run after the memory mask landed: the writers are fixed, but the notebooks
written before it still hold live flags, and ``digest()`` hands them to the next
solver before it opens the handout. Masking on read already covers the prompt;
this cleans the files themselves so the leak does not survive in any form.

    python scripts/mask_memory.py                        # report only
    python scripts/mask_memory.py --apply                # rewrite the files
    python scripts/mask_memory.py --archive              # include _archive/
    python scripts/mask_memory.py --paths "chains/**/*.md" --apply

``--paths`` scrubs any other tree with the same rule (the review on 2026-11-18
found 32 real flags sitting in ``chains/_drafts/``).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.memory import MEM_DIR, mask_flags  # noqa: E402

ARCHIVE_DIR = MEM_DIR / "_archive"


def scrub(path: Path, *, apply: bool) -> int:
    """Return how many flags this file carried; rewrite it when ``apply``."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return 0
    masked = mask_flags(text)
    if masked == text:
        return 0
    changed = sum(
        1
        for a, b in zip(text.splitlines(), masked.splitlines())
        if a != b
    )
    if apply:
        path.write_text(masked, encoding="utf-8")
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="rewrite the files")
    parser.add_argument("--archive", action="store_true", help="also scrub _archive/")
    parser.add_argument(
        "--paths",
        action="append",
        default=[],
        metavar="GLOB",
        help='extra tree to scrub, relative to the repo root, e.g. "chains/**/*.md"',
    )
    args = parser.parse_args(argv)

    if args.paths:
        files = sorted({path for pattern in args.paths for path in ROOT.glob(pattern) if path.is_file()})
    else:
        roots = [MEM_DIR] + ([ARCHIVE_DIR] if args.archive else [])
        files = sorted(p for root in roots if root.exists() for p in root.glob("*.md"))
    touched: list[tuple[Path, int]] = []
    for path in files:
        hits = scrub(path, apply=args.apply)
        if hits:
            touched.append((path, hits))
    verb = "masked" if args.apply else "would mask"
    for path, hits in touched:
        print(f"{verb} {hits:3d} line(s): {path.name}")
    total = sum(hits for _, hits in touched)
    print(f"\n{len(touched)}/{len(files)} notebook(s) carry a plaintext flag, {total} line(s) {verb}.")
    if touched and not args.apply:
        print("re-run with --apply to rewrite them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
