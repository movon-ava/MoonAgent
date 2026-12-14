"""Submission discipline: dedupe, grounding, and a hard ceiling on guesses.

The failure this prevents: a Web access-control challenge where the solver fired
20–29 wrong flags in a row, because every guess looked cheap from inside the
loop. Judging attempts are a scarce, shared resource; a guess the model never
saw anywhere is almost always wrong, and a repeated wrong value is always waste.

Rules (grounded == the value appeared verbatim in some tool output):
- a value already rejected *by the platform* is refused without touching it again;
- a *grounded* value is always allowed (the real flag must never be blocked);
- an *ungrounded* value is allowed only while under both caps.
- a value the independent reviewer refused stays refused *for that evidence*: a
  materially different (stronger) evidence gets it reviewed again, up to
  ``VERIFY_RETRIES`` times. On 2026-11-18 the lockout was per value only, so a
  solver that later reproduced the flag properly was told "补强证据后再提交" and
  then blocked anyway - time-travel was lost that way.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from backend.progress import OutputLedger
from backend.verdict import Verdict

#: how many *reviews* a refused value may get after the first refusal
VERIFY_RETRIES = 2


def evidence_fingerprint(evidence: str) -> str:
    """Stable short hash of the evidence text (whitespace-insensitive)."""
    text = re.sub(r"\s+", " ", str(evidence or "")).strip().lower()
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16] if text else ""


@dataclass
class SubmitGuard:
    max_wrong: int = 6        # wrong values per solver before guesses are refused
    max_ungrounded: int = 5   # guesses per solver, grounded values exempt
    ledger: OutputLedger = field(default_factory=OutputLedger)
    wrong: int = 0
    ungrounded: int = 0
    capped: bool = False
    rejected: list[str] = field(default_factory=list)
    _seen_rejected: set[str] = field(default_factory=set, repr=False)
    # Values an independent reviewer refused, keyed by value: which evidence it
    # saw and how many reviews it already had. They are not *wrong* (the platform
    # never saw them), but re-submitting the same unreproducible claim is waste.
    verifier_rejected: dict[str, dict[str, object]] = field(default_factory=dict, repr=False)
    # Every value handed to submit_flag this run, including dry runs. A dry run
    # cannot change its answer, so repeating it is pure loop fuel.
    attempted: set[str] = field(default_factory=set, repr=False)

    # -- pre-flight -----------------------------------------------------
    def check(self, flag: str, evidence: str = "") -> str | None:
        """Return a refusal message, or None when the submission may proceed."""
        value = str(flag or "").strip()
        if not value:
            return None  # the caller's "empty flag" path handles this
        if value in self._seen_rejected:
            return (
                f'SKIPPED — "{value}" 已经提交并被判错，不重复消耗判题次数。'
                "同一个值再交一次结果不会变，换一个新的值或继续解题。"
            )
        record = self.verifier_rejected.get(value)
        if record is not None:
            fingerprint = evidence_fingerprint(evidence)
            same_evidence = fingerprint == str(record.get("fp") or "")
            tries = int(record.get("tries", 0) or 0)
            if same_evidence or tries > VERIFY_RETRIES:
                hint = (
                    "证据和上次一样，复核不会得出不同结论。"
                    if same_evidence
                    else f"同一个值已经复核过 {tries} 次，不再重复复核。"
                )
                return (
                    f'SKIPPED — "{value}" 已被独立复核驳回（证据不能复现它）。{hint}'
                    "把新产生的命令输出、响应原文或文件内容贴进 evidence，"
                    "或者换一个新的值。"
                )
            # New evidence: let the reviewer look again (bounded by VERIFY_RETRIES).
        if self.capped:
            return (
                "SUBMIT LIMIT — 平台已对本题的提交次数封顶，本轮不再提交。"
                "继续解题并把结论写进 findings 即可。"
            )
        if self.ledger.seen(value, target_only=True):
            return None  # grounded on the target: never block what the box printed
        if self._wrong_full() or self._guess_full():
            return (
                f"SUBMIT BLOCKED — 本轮已提交 {self.wrong} 个错误值 / {self.ungrounded} 个"
                "未在工具输出中出现过的猜测，猜测额度已用完。"
                "这不是答案错误，而是纪律限制：先在本地验证（重读输出、自己复算、"
                "对比题面给定的校验值），确认 flag 真的出现过再提交；"
                "或者继续换方向解题。"
            )
        self.ungrounded += 1
        return None

    # -- caps (0 disables a cap) -----------------------------------------
    def _wrong_full(self) -> bool:
        return self.max_wrong > 0 and self.wrong >= self.max_wrong

    def _guess_full(self) -> bool:
        return self.max_ungrounded > 0 and self.ungrounded >= self.max_ungrounded

    # -- after the platform answered ------------------------------------
    def reject_locally(self, flag: str, evidence: str = "") -> None:
        """Remember a value the reviewer refused, and the evidence that failed."""
        value = str(flag or "").strip()
        if not value:
            return
        record = dict(self.verifier_rejected.get(value) or {})
        record["tries"] = int(record.get("tries", 0) or 0) + 1
        record["fp"] = evidence_fingerprint(evidence)
        self.verifier_rejected[value] = record

    def clear_rejection(self, flag: str) -> None:
        """Forget a reviewer refusal once the value actually went through."""
        self.verifier_rejected.pop(str(flag or "").strip(), None)

    def note(self, flag: str, verdict: Verdict) -> None:
        value = str(flag or "").strip()
        if verdict is Verdict.WRONG:
            self.wrong += 1
            self.clear_rejection(value)
            if value and value not in self._seen_rejected:
                self._seen_rejected.add(value)
                self.rejected.append(value)
                del self.rejected[:-32]
        elif verdict is Verdict.CAPPED:
            self.capped = True
        else:
            self.clear_rejection(value)

    @property
    def exhausted(self) -> bool:
        return self.capped or (self._wrong_full() and self._guess_full())

    def summary(self) -> str:
        return (
            f"submits: {self.wrong} wrong, {self.ungrounded} ungrounded guesses, "
            f"capped={self.capped}"
        )
