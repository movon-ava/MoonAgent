"""Per-challenge long-term notes.

A challenge often gets more than one solver: an extra round, a re-spawn after a
timeout, a fresh container after the platform target died. Each of those used to
start from a blank context and re-derive facts the previous run already knew
(service protocol, offsets, dead ends, rejected flags).

This module keeps a small append-only notebook per challenge under
``logs/memory/<slug>.md``; the solver reads a digest in its prompt and can add to
it with the ``remember`` tool. Notes are local-only and never uploaded.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
MEM_DIR = ROOT / "logs" / "memory"
ARCHIVE_DIR = MEM_DIR / "_archive"
BATCH_MARKER = MEM_DIR / ".batch"

MAX_FILE_CHARS = 12_000  # keep the newest part when the notebook grows
MAX_NOTE_CHARS = 900
DIGEST_CHARS = 2_200

# A flag is the one thing a notebook must never carry in the clear. The next
# solver for the same challenge gets this digest *before* it opens the files, so
# a plaintext flag there is not a hint - it is the answer, delivered early. That
# happened on 2026-11-18: time-travel was recalled from memory in step 2, before
# the handout was even unpacked, and 204 of 279 notebooks held a live flag.
# Keep the shape (which tells the next run a flag was confirmed) and drop the
# value.
#
# The body charset is an allow-list, not a "must contain a digit" hint: the first
# version required ``[0-9_\-@!]`` and let all-letter flags through
# (``SYC{SAFEHAVEN}``, ``flag{DynamicAnalysisForLife}``) - 11 lines survived the
# first scrub. Requiring >=2 chars before the brace keeps Python f-strings
# (``f"{x}"``) out, and the charset keeps ``set{abc}``/``{"k": v}`` out too.
#
# Short bodies need a second signal: ``flag{real}`` is four characters, and a
# length floor alone let it through, so a flag-ish prefix masks at any length.
_FLAG_PREFIXES = frozenset({"flag", "ctf", "ctf2", "picoctf", "key"})
# The body is "anything up to the closing brace on this line". An allow-list was
# tried twice and failed both times: first it dropped all-letter flags, then it
# dropped ``moectf{中文}``, and a third pass found real flags whose body carries
# spaces, commas, quotes and CJK punctuation
# (``flag{We are fsociety, we are finally free}``). Flags are free-form text, so
# the only safe rule is positional: it starts right after ``prefix{`` and ends at
# the first ``}``.
_FLAG_RE = re.compile(r"(?P<prefix>[A-Za-z][A-Za-z0-9_]{1,30})\{(?P<body>[^}\n]{1,200})\}")


def _looks_like_flag_prefix(prefix: str) -> bool:
    lowered = prefix.lower()
    return lowered in _FLAG_PREFIXES or lowered.endswith("ctf")


def mask_flags(text: str) -> str:
    """Replace ``prefix{body}`` with ``prefix{…}`` for anything shaped like a flag."""

    def repl(match: re.Match[str]) -> str:
        prefix, body = match.group("prefix"), match.group("body")
        # A short all-lowercase body after an ordinary word is code, not a flag
        # (``set{abc}``); everything else is masked, because a missed flag costs
        # far more than a masked brace word.
        if (
            _looks_like_flag_prefix(prefix)
            or len(body.strip()) >= 5
            or _has_cjk(body)
            or any(ch.isspace() for ch in body)
        ):
            return f"{prefix}{{…}}"
        return match.group(0)

    return _FLAG_RE.sub(repl, str(text or ""))


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _slug(challenge: str) -> str:
    slug = re.sub(r"[^\w.\-]+", "_", (challenge or "").strip(), flags=re.UNICODE)
    return slug.strip("_")[:80] or "challenge"


def path_for(challenge: str) -> Path:
    return MEM_DIR / f"{_slug(challenge)}.md"


def note(challenge: str, kind: str, text: str) -> str:
    """Append one line to the challenge notebook; returns the file path."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = mask_flags(text)
    if not text:
        return str(path_for(challenge))
    if len(text) > MAX_NOTE_CHARS:
        text = text[: MAX_NOTE_CHARS - 1] + "…"
    kind = re.sub(r"[^\w-]+", "", str(kind or "note"))[:16] or "note"
    path = path_for(challenge)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%m-%d %H:%M")
    line = f"- [{stamp} {kind}] {text}\n"
    try:
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        merged = old + line
        if len(merged) > MAX_FILE_CHARS:
            # Drop the oldest lines, keep a short header.
            kept = merged[-MAX_FILE_CHARS:]
            cut = kept.find("\n- [")
            if cut > 0:
                kept = kept[cut + 1 :]
            merged = kept
        path.write_text(merged, encoding="utf-8")
    except OSError:
        logger.debug("suppressed exception", exc_info=True)
    return str(path)


def digest(challenge: str, max_chars: int = DIGEST_CHARS) -> str:
    """Newest notes for the prompt, or "" when this challenge was never seen.

    Masked on read as well as on write: notebooks written before the mask existed
    are still on disk, and a digest is exactly where a leaked flag does damage.
    """
    path = path_for(challenge)
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if not text:
        return ""
    text = mask_flags(text)
    if len(text) > max_chars:
        text = "…\n" + text[-max_chars:]
    return text


def clear(challenge: str) -> None:
    try:
        path_for(challenge).unlink()
    except OSError:
        logger.debug("suppressed exception", exc_info=True)


def _keep_requested() -> bool:
    return os.environ.get("CTF_KEEP_MEMORY", "").strip().lower() in {"1", "true", "yes", "on"}


def start_batch(*, keep: bool | None = None) -> list[Path]:
    """Archive every live notebook so this batch starts with no carried-over notes.

    Notes are meant to help a *second attempt inside the same run*; keeping them
    across batches is how the 2026-11-18 batch opened time-travel with last
    batch's flag already in the prompt. The runner calls this once at round
    start. Returns the archived files (empty when it already ran, or when
    ``CTF_KEEP_MEMORY=1`` asks to keep them).

    The marker holds this process' batch id, so a re-entrant call is a no-op and
    a crash mid-batch cannot archive a notebook the retry just wrote.
    """
    batch_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    keep = _keep_requested() if keep is None else keep
    try:
        previous = BATCH_MARKER.read_text(encoding="utf-8").strip() if BATCH_MARKER.exists() else ""
    except OSError:
        previous = ""
    if previous == batch_id:
        return []
    archived: list[Path] = []
    if not keep and MEM_DIR.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        except OSError:
            logger.debug("suppressed exception", exc_info=True)
        for path in sorted(MEM_DIR.glob("*.md")):
            try:
                shutil.copy2(path, ARCHIVE_DIR / f"{path.stem}-{stamp}.md")
                path.unlink()
                archived.append(path)
            except OSError:
                logger.debug("could not archive %s", path, exc_info=True)
    try:
        MEM_DIR.mkdir(parents=True, exist_ok=True)
        BATCH_MARKER.write_text(batch_id + "\n", encoding="utf-8")
    except OSError:
        logger.debug("suppressed exception", exc_info=True)
    return archived
