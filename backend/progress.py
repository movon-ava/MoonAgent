"""Did the last tool call actually teach the solver anything?

Same-command loop detection (``loop_detect``) only catches a model that repeats
an identical call. A model can also spin forever issuing *different* commands
that all return the same bytes (``curl`` a 403 endpoint twenty times, ``ls``
the same directory under different names). This module digests every tool
observation, so "no new information" is measured on the output rather than on
the command line.
"""

from __future__ import annotations

import hashlib
import re
from collections import deque
from dataclasses import dataclass, field

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SPACES = re.compile(r"[ \t]+")

# Digest only the head of an observation: the tail of a huge dump is usually
# noise, and hashing 16 KiB per step for every lane adds up.
_DIGEST_CHARS = 3000
_LEDGER_CHARS = 400_000
# "New information" is measured in *lines*: a single timestamp changing inside
# an otherwise identical `ls -la` must not look like progress.
_NEW_LINES_MIN = 3
_LINES_KEEP = 20_000
#: Hard stop for a run that keeps computing at home with a target in play.
#: Wider than the stall limit because such a run is *working* (fresh output),
#: just not against the target; 30 steps is still far short of the 128-step
#: e2-04 pathology, and the notice ladder starts nagging at 8.
_AWAY_STALL_LIMIT = 30


def normalize_observation(text: str) -> str:
    """Collapse volatile formatting so the same answer hashes the same."""
    text = _ANSI.sub("", str(text or ""))
    lines = [_SPACES.sub(" ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)[:_DIGEST_CHARS]


def digest(text: str) -> str:
    """Short stable hash of one observation."""
    return hashlib.sha256(
        normalize_observation(text).encode("utf-8", "replace")
    ).hexdigest()[:16]


@dataclass
class OutputLedger:
    """Bounded record of everything the tools actually printed this run.

    Used to decide whether a submitted flag was ever *seen*; guessed values are
    what burn a platform's small submission quota.
    """

    limit: int = _LEDGER_CHARS
    _chunks: deque[str] = field(default_factory=deque, repr=False)
    _size: int = 0
    # Chunks that came from a call which actually mentioned the challenge host.
    # A value printed by the agent's own throwaway server must never count as
    # "seen on the target" (that is how a self-built echo becomes a fake flag).
    _target_chunks: deque[str] = field(default_factory=deque, repr=False)
    _target_size: int = 0
    counts: dict[str, int] = field(default_factory=dict, repr=False)

    def record(self, text: str, *, source: str = "unknown") -> None:
        chunk = str(text or "")
        if not chunk:
            return
        self.counts[source] = self.counts.get(source, 0) + 1
        self._chunks.append(chunk)
        self._size += len(chunk)
        while self._size > self.limit and len(self._chunks) > 1:
            self._size -= len(self._chunks.popleft())
        if source == "target":
            self._target_chunks.append(chunk)
            self._target_size += len(chunk)
            while self._target_size > self.limit and len(self._target_chunks) > 1:
                self._target_size -= len(self._target_chunks.popleft())

    def _blob(self, *, target_only: bool = False) -> str:
        chunks = self._target_chunks if target_only else self._chunks
        return "".join(chunks)

    def seen(self, value: str, *, target_only: bool = False) -> bool:
        """True when ``value`` appears verbatim in recorded tool output.

        ``target_only`` restricts the search to observations that mentioned the
        challenge host, which is what "I saw this flag on the box" really means.
        """
        needle = str(value or "").strip()
        if not needle or not self._blob(target_only=target_only):
            return False
        text = self._blob(target_only=target_only)
        if needle in text or needle.lower() in text.lower():
            return True
        compact = _SPACES.sub("", text).lower()
        return _SPACES.sub("", needle).lower() in compact

    def recent(self, n: int = 4, chars: int = 1200) -> list[str]:
        """The last ``n`` observations, each clipped — reviewer input."""
        if n <= 0:
            return []
        out: list[str] = []
        for chunk in list(self._chunks)[-n:]:
            out.append(chunk if len(chunk) <= chars else chunk[: chars - 1] + "…")
        return out

    def quote_found(
        self, evidence: str, window: int = 16, *, target_only: bool = False
    ) -> bool:
        """True when a verbatim slice of ``evidence`` exists in tool output.

        This is the deterministic half of the evidence gate: a model that
        paraphrases an observation ("the server returned a flag") cannot pass,
        while copy-pasting one real line of output ("flag{…}" from /flag.txt)
        does. Return False when nothing verifiable was quoted.

        ``target_only`` demands the quote come from a call that mentioned the
        challenge host — otherwise a local repro can "quote" itself.
        """
        text = normalize_observation(evidence)
        blob = self._blob(target_only=target_only)
        if not text or not blob:
            return False
        haystack = _SPACES.sub(" ", blob)
        haystack = haystack.lower()
        for line in text.splitlines():
            line = line.strip()
            if len(line) < window:
                continue
            lowered = line.lower()
            for start in range(0, len(lowered) - window + 1, 4):
                if lowered[start : start + window] in haystack:
                    return True
        return False

    def __len__(self) -> int:
        return len("".join(self._chunks))


_STALL_NOTICES: tuple[tuple[int, str], ...] = (
    (
        3,
        "[停滞检测] 最近几步的工具输出和之前完全相同——这些步骤没有带来任何新信息。"
        "先把这条死路写进 plan 的 rule_out，然后换一种技术（不同工具 / 不同数据 / 不同攻击面），"
        "不要再用同类命令去试同一个东西。",
    ),
    (
        6,
        "[停滞检测 · 加重] 已连续 6 步没有新信息。现在只做两件事之一："
        "① 写下 2–3 条全新的 TODO 并立刻执行第一步；② 如果手里已有真实见过的候选 flag，直接提交。"
        "重复同一类请求不会改变结果。",
    ),
    (
        10,
        "[停滞检测 · 严重] 连续 10 步没有新信息。重新读一遍题面简报和实例信息，"
        "检查是否漏掉了附件、接口、参数或认证方式；然后换一个完全不同的方向。",
    ),
    (
        14,
        "[停滞检测 · 最后警告] 连续 14 步没有任何新信息。再连续 4 步如此，本轮将被终止，"
        "所以现在就做出改变，或者提交你已验证的结论。",
    ),
)

# Being busy locally is not progress either: the 2026-11-17 run spent 62% of its
# bash calls building a local repro and reading its own echoes, and the stall
# detector never fired because every echo looked like "new information".
_LOCAL_NOTICES: tuple[tuple[int, str], ...] = (
    (
        6,
        "[本地空转] 最近 6 步都没有碰到靶机（只在本地写脚本 / 起服务 / 读自己的输出）。"
        "本地实验只有在能解释靶机行为时才有价值：回到靶机上用一条最小请求验证，"
        "或把当前假设写进 rule_out 换方向。",
    ),
    (
        12,
        "[本地空转 · 严重] 已经 12 步没有碰到靶机。停止本地搭建，"
        "现在就把手里最像结论的那条拿去靶机上试一次（读文件 / 打接口 / 发 payload）。",
    ),
)

# Steps that ran locally while a target existed.  These are often the *only*
# way forward on a crypto/pwn challenge (compute the answer, then send it), so
# they must not be reported as "the same output again" -- that text was written
# into the plan of the winxy-pistol run on 2026-11-19 while every observation
# was fresh ("fermat fail (200k)" and friends), and the model then treated a
# live line of attack as a proven dead end.
_AWAY_NOTICES: tuple[tuple[int, str], ...] = (
    (
        8,
        "[未碰靶机] 最近 8 步都只在本机跑，没有一条请求打到靶机。"
        "如果结论已经算出来了，现在就用一条最小请求去靶机上验证它；"
        "如果还没算出来，先写下你还需要靶机的哪个回应。",
    ),
    (
        16,
        "[未碰靶机 · 严重] 已经 16 步没有和靶机交互。"
        "把所有本机结论收成一个可发送的载荷，立刻打一次靶机；"
        "靶机不回应之前，继续在本机推导的收益很低。",
    ),
)


@dataclass
class ProgressTracker:
    """Count consecutive observations that carried no new information."""

    stall_limit: int = 18  # hard stop; 0 disables
    min_steps: int = 12
    _seen: set[str] = field(default_factory=set, repr=False)
    _order: deque[str] = field(default_factory=deque, repr=False)
    _lines: set[str] = field(default_factory=set, repr=False)
    _line_order: deque[str] = field(default_factory=deque, repr=False)
    _noticed: set[int] = field(default_factory=set, repr=False)
    _local_noticed: set[int] = field(default_factory=set, repr=False)
    _away_noticed: set[int] = field(default_factory=set, repr=False)
    steps: int = 0
    stalled: int = 0
    local_streak: int = 0
    away_streak: int = 0
    best: int = 0

    def observe(
        self, text: str, *, target_side: bool | None = None, away: bool = False
    ) -> bool:
        """Record one observation; return True when it is new information.

        ``target_side=False`` means the call never mentioned the challenge host
        (local repro, own server, reading own files). Such a step cannot reset
        the stall counter no matter how chatty its output is — that was the
        hole behind the 128-step ``e2-04`` run.
        ``away=True`` marks a shell step that ran *somewhere else*: the command
        never referenced the target, so whatever it printed cannot teach us about
        the target either.  It gets its own counter (``away_streak``) and its own,
        wider abort bound, and deliberately does **not** grow ``stalled``: those
        steps are how a crypto/pwn run derives the payload, and charging them to
        the generic stall counter meant that the first real payload -- whose
        reply is a bare ``Wrong`` and therefore "no new information" -- tripped
        the 18-step abort the moment the run finally did the right thing.
        ``target_side=None`` keeps the historical behaviour (unknown source).
        """
        self.steps += 1
        if away:
            self.away_streak += 1
            self.best = max(self.best, self.away_streak)
            # Still remember the digest: an away step whose output keeps
            # changing is *working*, it just is not working on the target yet.
            self._remember(text)
            return False
        if target_side is False:
            self.local_streak += 1
            self.stalled += 1
            self.best = max(self.best, self.stalled)
            return False
        self.local_streak = 0
        if target_side is True:
            # Real contact with the target breaks the "never touched it" chain
            # even when the reply itself is old news.
            self.away_streak = 0
        key = digest(text)
        lines = [line for line in normalize_observation(text).splitlines() if line][:600]
        fresh = [line for line in lines if line not in self._lines]
        # A short observation (one status line) is news when it is new at all;
        # a long one must bring several unseen lines to count as progress.
        short = len(lines) <= 3
        progressed = len(fresh) >= _NEW_LINES_MIN or (short and bool(fresh))
        if progressed and key not in self._seen:
            self._seen.add(key)
            self._order.append(key)
            while len(self._order) > 512:
                self._seen.discard(self._order.popleft())
            for line in lines:
                if line not in self._lines:
                    self._lines.add(line)
                    self._line_order.append(line)
            while len(self._line_order) > _LINES_KEEP:
                self._lines.discard(self._line_order.popleft())
            self.stalled = 0
            return True
        self.stalled += 1
        self.best = max(self.best, self.stalled)
        return False

    def _remember(self, text: str) -> None:
        """Keep the digest ring fresh without letting it reset the counters."""
        key = digest(text)
        if key in self._seen:
            return
        self._seen.add(key)
        self._order.append(key)
        while len(self._order) > 512:
            self._seen.discard(self._order.popleft())

    @property
    def stall_kind(self) -> str:
        """Which counter is currently climbing: ``local`` / ``away`` / ``stall``.

        The three cases need different advice, and the old code sent the
        generic "same output again" text for all of them -- on 2026-11-19 the
        winxy-pistol solver was told its fresh ``fermat fail (200k)`` line was
        "the same as before" and wrote that false fact into its plan.
        """
        if self.local_streak > 0:
            return "local"
        if self.away_streak > 0:
            return "away"
        return "stall"

    def mark_progress(self) -> None:
        """The model reflected (updated its plan): that is not a stall."""
        self.stalled = 0
        self.local_streak = 0
        self.away_streak = 0
        self._noticed.clear()
        self._local_noticed.clear()
        self._away_noticed.clear()

    def notice(self) -> str | None:
        """Escalating hint for the threshold the stall counter just crossed.

        While the run is stuck *locally* (never mentions the target) the local
        notices take over: sending the generic "same output twice" text at the
        same time would just be noise about the wrong problem.  Same for a run
        that has a target but keeps computing at home: the honest message is
        "you have not touched the target in N steps", not "your output repeats".
        """
        if self.local_streak > 0:
            for threshold, message in _LOCAL_NOTICES:
                if self.local_streak >= threshold and threshold not in self._local_noticed:
                    self._local_noticed.add(threshold)
                    return message
            return None
        if self.away_streak > 0:
            for threshold, message in _AWAY_NOTICES:
                if self.away_streak >= threshold and threshold not in self._away_noticed:
                    self._away_noticed.add(threshold)
                    return message
            return None
        for threshold, message in _STALL_NOTICES:
            if self.stalled >= threshold and threshold not in self._noticed:
                self._noticed.add(threshold)
                return message
        return None

    def should_abort(self) -> bool:
        if self.stall_limit <= 0 or self.steps < self.min_steps:
            return False
        if self.away_streak > 0:
            # Computing at home with fresh output is work, not a loop.  Cutting
            # the lane at the usual 18 killed winxy-pistol (2026-11-19) in the
            # middle of an RSA derivation, so away steps get a wider limit --
            # still bounded, because 30 steps of never touching the target is
            # the e2-04 pathology the counter was built for.
            return self.away_streak >= max(self.stall_limit, _AWAY_STALL_LIMIT)
        return self.stalled >= self.stall_limit

    def reset(self) -> None:
        """New attempt (after a swarm bump): keep the digest memory, reset the count."""
        self.stalled = 0
        self.steps = 0
        self.local_streak = 0
        self.away_streak = 0
        self._noticed.clear()
        self._local_noticed.clear()
