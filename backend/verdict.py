"""Normalize platform verdicts into the handful of states the solver reacts to.

Platform clients already return ``SubmitResult(status, message, display)``, but
the string a model sees is prose ("INCORRECT -- ...", "submit_flag error: 429",
"COOLDOWN -- wait 30s"), and every consumer re-guesses what it means. A network
error that read like "wrong flag" made models abandon correct answers; a
"cooldown" made them think the flag was rejected. Classify once, here.
"""

from __future__ import annotations

import re
from enum import StrEnum


class Verdict(StrEnum):
    CORRECT = "correct"      # accepted (or already solved) -- challenge is done
    WRONG = "wrong"          # judged and rejected; the value is dead
    CAPPED = "capped"        # platform says no more attempts on this challenge
    UNGRADED = "ungraded"    # transport / unknown error: the answer is NOT judged
    PAUSED = "paused"        # rate limited / cooldown: retry later, do not count
    BLOCKED = "blocked"      # refused locally before spending a judge attempt

    @property
    def counted_wrong(self) -> bool:
        """Only a real rejection should burn the attempt budget."""
        return self is Verdict.WRONG

    @property
    def solved(self) -> bool:
        return self is Verdict.CORRECT


_BLOCKED = re.compile(
    r"submit blocked|submit limit|already rejected|already tried|skipped [-\u2014]|"
    r"已提交过|本地拒绝",
    re.I,
)
_ALREADY = re.compile(r"already solved|already_solved|已解出|已经解出", re.I)
_CORRECT = re.compile(r"^\s*(correct|accepted)\b|答案正确|解题成功|flag accepted", re.I)
_WRONG = re.compile(r"\bincorrect\b|\bwrong\b|rejected|答案错误|不正确", re.I)
_CAPPED = re.compile(
    r"\bcapped\b|attempt limit|too many (attempt|submission)|次数(已)?用完|上限", re.I
)
_PAUSED = re.compile(
    r"cooldown|rate.?limit|too many requests|\b429\b|throttl|稍后|please wait|wait \d+s", re.I
)
_PRACTICE = re.compile(r"^\s*practice\b|练习模式", re.I)
# Our own transport-failure message opens with UNGRADED and then explains itself
# ("这不是答案错误") -- that explanation must not flip the verdict to WRONG.
_UNGRADED_LEAD = re.compile(r"^\s*(ungraded|submit_flag error)\b", re.I)
_UNGRADED = re.compile(
    r"submit_flag error|提交失败|unknown status|unknown error|exception|timed? ?out|"
    r"connection|network|5\d\d\b|empty flag",
    re.I,
)


def classify(display: str, status: str | None = None) -> Verdict:
    """Best-effort verdict from a client display string (and optional status)."""
    status = (status or "").strip().lower()
    if status in ("correct", "already_solved"):
        return Verdict.CORRECT
    if status in ("incorrect", "wrong"):
        return Verdict.WRONG

    text = str(display or "")
    if _BLOCKED.search(text):
        return Verdict.BLOCKED
    # Practice mode says "PRACTICE - <name> is already solved on CTF+": it quotes
    # "already solved" but nothing was just solved by this run, so it must be
    # classified before the accepted/already-solved keywords.
    if _PRACTICE.search(text):
        return Verdict.UNGRADED
    if _ALREADY.search(text):
        return Verdict.CORRECT
    if _CORRECT.search(text):
        return Verdict.CORRECT
    # Cooldown / cap messages often quote the wrong-answer count, so they have to
    # be recognised before the "incorrect" keyword or they would burn the budget.
    if _CAPPED.search(text):
        return Verdict.CAPPED
    if _UNGRADED_LEAD.search(text):
        return Verdict.UNGRADED
    if _PAUSED.search(text):
        return Verdict.PAUSED
    if _WRONG.search(text):
        return Verdict.WRONG
    if _UNGRADED.search(text):
        return Verdict.UNGRADED
    return Verdict.UNGRADED


def is_confirmed(display: str, status: str | None = None) -> bool:
    return classify(display, status).solved
