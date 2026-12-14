"""Per-model solver agent — one model, one container, one challenge."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import Agent, RunContext
from pydantic_ai.capabilities import ProcessHistory
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from pydantic_ai.messages import (
    ModelRequest,
    PartDeltaEvent,
    PartEndEvent,
    PartStartEvent,
    RetryPromptPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.toolsets.abstract import ToolsetTool
from pydantic_ai.toolsets.wrapper import WrapperToolset
from rich.console import Console
from rich.markup import escape

from backend import (
    chains,
    deadline,
    flagfmt,
    knowledge,
    mcp,
    memory,
    pocs,
    profiles,
    pwn_hints,
    skills,
    stage,
)
from backend.compact import compact_messages
from backend.cost_tracker import CostTracker
from backend.ctfd import CTFdClient
from backend.deps import SolverDeps
from backend.keypool import classify as classify_key_failure
from backend.keypool import rotate as rotate_key
from backend.loop_detect import LOOP_WARNING_MESSAGE, LoopDetector
from backend.metrics import RunMetrics
from backend.models import (
    failover_chain,
    model_id_from_spec,
    provider_from_spec,
    resolve_model,
    resolve_model_settings,
    supports_vision,
)
from backend.output_types import FlagFound
from backend.progress import ProgressTracker
from backend.prompts import ChallengeMeta, build_prompt, list_distfiles, load_instructions
from backend.provenance import LOCAL, TARGET, UNKNOWN, target_hosts
from backend.provenance import classify as classify_source
from backend.runtime import SolverSkipped
from backend.sandbox import DockerSandbox, configure_vpn_from_settings
from backend.solver_base import (
    CANCELLED,
    ERROR,
    FLAG_FOUND,
    GAVE_UP,
    STALLED,
    SolverResult,
)
from backend.tools.chain_tool import use_chain
from backend.tools.code_tool import read_code, repo_map, search_code
from backend.tools.flag import submit_flag
from backend.tools.memory_tool import recall, remember
from backend.tools.plan_tool import update_plan
from backend.tools.poc_tool import search_pocs
from backend.tools.report_tool import report_finding
from backend.tools.sandbox import (
    bash,
    check_findings,
    list_files,
    notify_coordinator,
    read_file,
    web_fetch,
    webhook_create,
    webhook_get_requests,
    write_file,
)
from backend.tools.skill_tool import search_skills, use_skill
from backend.tools.vision import view_image
from backend.tracing import SolverTracer

# DeepSeek (and other bilingual models) drift back to English reasoning on long
# agentic runs. The system prompt asks for Chinese; these two anchors keep it：
# `instructions` is re-sent with every request, and the reminder rides on every
# tool result.
THINK_CHINESE_RULE = (
    "始终用简体中文思考：你的 reasoning / thinking 内容必须是简体中文。"
    "shell 命令、代码、路径、flag、报错原文保持原样。"
)
THINK_CHINESE_REMINDER = (
    "[提醒：继续用简体中文思考（reasoning 必须是中文）；命令、代码、路径、flag 保持原样。]"
)

logger = logging.getLogger(__name__)

_console = Console()

# Tools whose result is not evidence of progress. A plan update IS the reflection
# and a webhook poll is a deliberate wait; submit_flag is *not* exempt, because a
# model can sit in "submit the same value again" for hundreds of steps.
_WAIT_TOOLS = frozenset({"webhook_get_requests"})


def _clip(text: Any, limit: int = 240) -> str:
    """Collapse whitespace and truncate — one event must stay one line."""
    s = " ".join(str(text).split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _describe_call(name: str, args: Any) -> str:
    """Short, stable fingerprint of one tool call (goes into RULED OUT)."""
    try:
        body = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:  # noqa: BLE001 - exotic args must not break the loop guard
        body = str(args)
    return _clip(f"{name}({body})", 160)


def _is_gateway_block(exc: Exception) -> bool:
    """A 403 whose body is an HTML/Cloudflare page is the proxy, not our key.

    cssmapi sits behind Cloudflare; under load it answers the *inference* call
    with ``403 Forbidden`` and a checker page.  Retrying is right (it clears in
    seconds), while a real auth failure returns JSON and must fail fast.
    """
    body = str(getattr(exc, "body", "") or exc).lower()
    return "<!doctype html" in body or "cloudflare" in body or "cf-error" in body


def _loop_break_warning(plan: Any, name: str, args: Any) -> str:
    """Tool result for a detected loop: warn, record the dead end, re-show plan.

    Returning this instead of the real result means the model cannot keep
    hammering the same call, and the RULED OUT line makes the dead end stick
    even after the transcript is compacted.
    """
    if plan is None:
        return LOOP_WARNING_MESSAGE
    signature = _describe_call(name, args)
    plan.note_ruled_out(f"{signature} —— 完全相同的调用已重复多次，不会再有新结果")
    rendered = plan.render()
    if not rendered:
        return LOOP_WARNING_MESSAGE
    return (
        f"{LOOP_WARNING_MESSAGE}\n\n{rendered}\n"
        "[这条调用已写入 RULED OUT。下一步换一个不同的动作：不同的命令 / 不同的文件 / 不同的思路，不要重试它。]"
    )


def _budget_notice(mark: float, left_s: float | None) -> str:
    """The nudge injected when a fraction of the wall-clock budget is spent.

    Both survey and our own runs agree on the failure mode: a solver that sinks
    its whole budget into one hypothesis (TSec c-09: 67 steps, 20 minutes, one
    JDWP idea) is expensive and rarely recovers. Naming the remaining time at a
    fixed checkpoint is the cheapest intervention that still changes behaviour,
    because it turns "keep digging" into an explicit decision.
    """
    mins = f"{int(left_s // 60)} 分钟" if left_s is not None else "不确定"
    if mark < 0.7:
        return (
            f"⏳ [预算过半 · checkpoints] 本题预算已用掉 {int(mark * 100)}% 左右，剩 {mins}。\n"
            "现在停下来回答一个问题：当前假设有决定性证据吗？\n"
            "- 有 → 立刻把结论做成 flag 并 submit_flag。\n"
            "- 没有 → 这条路径最多再给 3 步；3 步之内还证明不了，就把它写进 plan 的 rule_out，"
            "列出 2–3 个还没试过的方向，选证据最强的一个立刻动手。\n"
            "把剩下的一半预算继续投进一条已经证明不了的路，是最常见的失败方式。"
        )
    return (
        f"⏳ [预算告急 · checkpoints] 只剩 {mins}。现在只做两件事之一：\n"
        "① 已经有可复现的 flag → 立刻 submit_flag（带 evidence）。\n"
        "② 还没有 → 把最有希望的 1–2 条结论写进 plan 的 EVIDENCE 并收尾。\n"
        "不要再开新的长任务：爆破、大字典、全量扫描、长时间反编译都不许再启动。"
    )


_TRANSIENT_MARKERS = (
    "Connection error",
    "ModelAPIError",
    "timed out",
    "Timeout",
    "502 Bad Gateway",
    "503 Service Unavailable",
    "504 Gateway",
)


def _is_transient_failure(findings: str) -> bool:
    """Environment/network failures must not be cached as a challenge insight.

    They used to be written into ``logs/memory/<challenge>.md`` and then injected
    into the next run's prompt, where they read like real analysis (a batch of
    "Error: Connection error." lines was all the agent had to go on).
    """
    text = (findings or "").strip()
    if not text:
        return True
    if text.startswith("Error:") and len(text) < 200:
        return True
    return any(marker in text for marker in _TRANSIENT_MARKERS)


def _is_connection_failure(text: str) -> bool:
    """True for the gateway's socket-level failures (not for a 400/401)."""
    lowered = (text or "").lower()
    return any(
        marker in lowered
        for marker in (
            "connection error",
            "connection reset",
            "connection aborted",
            "server disconnected",
            "timed out",
            "timeout",
            "temporarily unavailable",
            "bad gateway",
        )
    )


class SolverConsole:
    """Live view of a solver: thinking snippets, tool calls, tool results.

    Everything is prefixed with the challenge/model so concurrent solvers stay
    readable; full details still go to the JSONL trace file.
    """

    def __init__(self, label: str, show_thinking: bool = True) -> None:
        self.label = label
        self.show_thinking = show_thinking

    def _print(self, body: str) -> None:
        # Model/tool text is untrusted: a stray "[/dim]" or "[INFO]" in a tool
        # result would raise MarkupError and abort the whole solver run, so the
        # dynamic parts are escaped by the callers below.
        _console.print(f"[dim]{escape(self.label)}[/dim] {body}", highlight=False, soft_wrap=True)

    def tool_call(self, name: str, args: Any, step: int) -> None:
        self._print(f"[cyan]›[/cyan] [bold]{name}[/bold] [dim]{escape(_clip(args, 180))}[/dim]")

    def tool_result(self, name: str, result: str, step: int) -> None:
        self._print(f"[green]‹[/green] [dim]{escape(_clip(result, 200))}[/dim]")

    def thinking(self, text: str) -> None:
        if self.show_thinking and text.strip():
            self._print(f"[magenta]💭[/magenta] [dim italic]{escape(_clip(text, 360))}[/dim italic]")

    def text(self, text: str) -> None:
        if text.strip():
            self._print(escape(_clip(text, 500)))



@dataclass
class TracingToolset(WrapperToolset[SolverDeps]):
    """Wraps a toolset to add per-call tracing and loop detection."""

    tracer: SolverTracer = field(repr=False)
    loop_detector: LoopDetector = field(repr=False)
    step_counter: list[int] = field(repr=False)
    console: SolverConsole | None = field(default=None, repr=False)
    challenge: str = field(default='', repr=False)
    think_chinese: bool = field(default=True, repr=False)
    on_loop_break: Any = field(default=None, repr=False)
    progress: ProgressTracker | None = field(default=None, repr=False)
    ledger: Any = field(default=None, repr=False)
    target_hosts: tuple[str, ...] = field(default=(), repr=False)
    budget_marks: tuple[float, ...] = field(default=(), repr=False)
    _budget_fired: set[int] = field(default_factory=set, repr=False)
    skill_dir: Any = field(default=None, repr=False)
    skill_category: str = field(default="", repr=False)
    _skills_hinted: set[str] = field(default_factory=set, repr=False)
    _crash_hinted: set[str] = field(default_factory=set, repr=False)
    _cost_marks: tuple[float, ...] = (0.05, 0.12, 0.25)
    _cost_fired: set[float] = field(default_factory=set, repr=False)
    cost_tracker: Any = field(default=None, repr=False)
    _flags_seen: int = 0
    _ledger_due: int = 0
    _ledger_blocked: bool = field(default=False, repr=False)
    _replan_notices: int = 0
    # Shadow instrumentation (T0): plan state + action novelty, observation only.
    metrics: Any = field(default=None, repr=False)
    # Narrow plan gate (A'): reject *one* bash call once the run is deep enough
    # and the plan is still empty. "shadow" logs the rejection without acting.
    plan_guard: str = field(default="off", repr=False)
    plan_guard_after: int = field(default=15, repr=False)
    _plan_rejected: bool = field(default=False, repr=False)
    # Called on every tool call: proof of life for the silence watchdog.
    touch: Any = field(default=None, repr=False)

    def plan_gate(self, name: str, step: int, plan: Any) -> tuple[bool, str]:
        """Would this call be rejected for having no plan? (message empty in shadow).

        Review of 461 traces: runs that wrote a plan solved 36% (21/59) against
        14% (18/131) without one, but *nobody* wrote a plan before step 6 — so
        the gate has to fire late (>=15), apply to `bash` only, and fire once per
        run. Never blocks `submit_flag` or `update_plan` (that would deadlock the
        fix). In "shadow" mode it only records what it would have done.
        """
        if self.plan_guard not in ("shadow", "on"):
            return False, ""
        if name != "bash" or self._plan_rejected or step < self.plan_guard_after:
            return False, ""
        if plan is None or not plan.is_empty():
            return False, ""
        self._plan_rejected = True
        if self.plan_guard == "shadow":
            return True, ""
        return True, (
            f"[计划闸门] 这一步没有执行。你已经跑了 {step} 步，但计划还是空的。\n"
            "先调用 update_plan，用三行写下：\n"
            "1. HYPOTHESIS：你现在认为漏洞/入口是什么（一句话，可证伪）；\n"
            "2. TODO：接下来 2–4 个具体动作；\n"
            "3. 已经排除的路写进 rule_out。\n"
            "写完再继续执行。这道闸门只拦一次，不会重复阻挡。"
        )

    def _emit_metrics(self, step: int, plan: Any) -> None:
        if self.metrics is None:
            return
        try:
            self.tracer.event("metrics", **self.metrics.snapshot(plan, step=step))
        except Exception:  # noqa: BLE001 - instrumentation must never break a solve
            logger.debug("suppressed exception emitting metrics", exc_info=True)

    def cost_notice(self, step: int, *, cost_usd: float | None = None) -> str:
        """Say the running price out loud at fixed bands.

        Measured failure: `e3-04` solved in 39 steps / $0.092 while its siblings
        took 10 steps / $0.009, and `c-09` once burned 70 steps on one idea. The
        model cannot see the bill, so it cannot trade "one more scan" against it.
        """
        cost = cost_usd
        if cost is None:
            tracker = getattr(self, "cost_tracker", None)
            cost = float(getattr(tracker, "total_cost_usd", 0.0) or 0.0) if tracker else 0.0
        if not cost:
            return ""
        for mark in self._cost_marks:
            if cost >= mark and mark not in self._cost_fired:
                self._cost_fired.add(mark)
                return (
                    f"[成本观测] 这题已经花了约 ${cost:.2f}、{step} 步。"
                    "如果下一步还没有决定性证据：先缩小验证范围（更窄的命令、更少的参数、"
                    "只测一个假设），不要再做全量扫描或大字典爆破；"
                    "已经排除的路写进 rule_out，别再回头。"
                )
        return ""

    def replan_hint(self, *, value: str, plan: Any = None) -> str:
        """A judged-wrong value kills exactly one hypothesis: name it, then move.

        Measured: 51 INCORRECT submissions across 21 runs, while `call_tool` only
        reacted to CORRECT. The narrow version: write the dead hypothesis into
        RULED OUT (so it survives context rebuilds) and say "replan" once or
        twice. Shadow mode records the trigger without touching the next turn.
        """
        if self.plan_guard not in ("shadow", "on"):
            return ""
        if self._replan_notices >= 2:
            return ""
        self._replan_notices += 1
        item = (
            f"INCORRECT {value[:60]!r}: 产出这个值的假设已被平台判错，"
            "换假设或换一步验证，别在同一假设上加倍尝试"
        )
        if plan is not None:
            plan.note_ruled_out(item)
        if self.plan_guard == "shadow":
            return ""
        return (
            "[事件 · 需要重规划] 平台判这个值**错**，不是格式或网络问题。\n"
            f"- 用 update_plan 把吃出 `{value[:60]}` 的那条假设写进 rule_out；\n"
            "- HYPOTHESIS 换一条可证伪的：换参数 / 换端点 / 换漏洞类；\n"
            "- 下一步用一个能立刻给出判据的小动作验证新假设。"
        )

    def stage_hint(self, *, got_flag: bool, total_flags: int, step: int = 0) -> str:
        """Multi-flag challenge: after each non-final flag, demand a stage ledger.

        The measured failure on `b-02` (6 flags, 1800 points) is that the model
        stops as soon as the first flag lands, or keeps grinding the same entry
        point. A staged task needs an explicit hand-off: what host is owned, what
        credentials are usable, which subnet is reachable, where to go next — and
        it has to be written to disk, because a nudge that only lives in the
        conversation evaporates on the next context rebuild.
        """
        if not got_flag or total_flags <= 1:
            return ""
        self._flags_seen += 1
        if self._flags_seen >= total_flags:
            return ""
        self._ledger_due = step + 3
        return (
            f"[多阶段 · 阶段台账] 第 {self._flags_seen}/{total_flags} 个 flag 已通过，"
            f"还剩 {total_flags - self._flags_seen} 个。先写账本再推进，直接调这个：\n"
            'update_plan(evidence="OWNED <ip:port> 角色 | CRED <user:pass@host> | '
            'REACH <cidr> | NEXT <ip:port> 服务 + 判据 <可观测事实>", '
            'hypothesis="下一步打 <host:port> 的 <service>，判据是 <observable>")\n'
            "记满四项再动手：已控主机、可用凭证、可达网段、下一跳候选（各带证据出处）。\n"
            "别再深挖当前入口；入口已无新面就写进 rule_out。"
        )

    def ledger_reminder(self, step: int) -> str:
        """Escalate once when the ledger was demanded but never written."""
        if not self._ledger_due or step < self._ledger_due:
            return ""
        self._ledger_due = 0
        return (
            "[多阶段 · 台账未写] 你已经又走了几步，账本还是空的。"
            "多 flag 题丢分就丢在「拿到一个就停」或「在同一个入口反复试」。"
            "现在就调 update_plan 写下 OWNED / CRED / REACH / NEXT 四项（一行一项，"
            "带证据出处），再继续；不写就用不了已控资产。"
        )

    def crash_hint(self, text: str, step: int) -> str:
        """After a real crash, hand over the reach-proof checklist.

        A crash is the most informative event in a pwn run, and the failure mode
        we measured is that the model does not interrogate it: it changes three
        variables at once or drops the approach. Fire once per crash kind.
        """
        if not text or len(self._crash_hinted) >= 3:
            return ""
        if self.skill_category and self.skill_category != "pwn":
            return ""
        kind = pwn_hints.crash_kind(text)
        if not kind or kind in self._crash_hinted:
            return ""
        self._crash_hinted.add(kind)
        return pwn_hints.notice(text)

    def skill_hint(self, text: str, step: int) -> str:
        """Point at a playbook the *output* just made relevant.

        The start-up recommendation only sees the brief; a blind benchmark hides
        the product, so the trigger only fires once the tool output names it.
        """
        if self.skill_dir is None or step % 3 or not text:
            return ""
        try:
            hits = skills.match(self.skill_category, text, limit=2, directory=self.skill_dir)
        except Exception:  # noqa: BLE001 - hints must never break a solve
            logger.debug("suppressed exception matching skills", exc_info=True)
            return ""
        fresh = [h for h in hits if h.name not in self._skills_hinted]
        if not fresh:
            return ""
        hit = fresh[0]
        self._skills_hinted.add(hit.name)
        return (
            f"[技能库命中：`{hit.name}` — {hit.description}。"
            f'要看具体打法就 use_skill("{hit.name}")；不对路就忽略这一行。]'
        )

    def budget_message(self) -> tuple[str, float] | None:
        """A checkpoint nudge the first time each budget fraction is crossed."""
        if not self.budget_marks:
            return None
        frac = deadline.progress()
        if frac is None:
            return None
        notes: list[str] = []
        for mark in self.budget_marks:
            key = int(round(mark * 100))
            if frac >= mark and key not in self._budget_fired:
                self._budget_fired.add(key)
                notes.append(_budget_notice(mark, deadline.remaining()))
        if not notes:
            return None
        return "\n\n".join(notes), frac

    async def call_tool(
        self, name: str, tool_args: dict[str, Any], ctx: RunContext[SolverDeps], tool: ToolsetTool[SolverDeps]
    ) -> Any:
        self.step_counter[0] += 1
        step = self.step_counter[0]
        if self.touch is not None:
            # A tool call is proof of life for the silence watchdog: a long
            # local computation must not look like a dead relay.
            self.touch()

        if self.challenge:
            from backend import runtime

            if runtime.consume_skip(self.challenge):
                raise runtime.SolverSkipped(self.challenge)

        self.tracer.tool_call(name, tool_args, step)
        if self.console:
            self.console.tool_call(name, tool_args, step)

        plan = getattr(ctx.deps, "plan", None)
        plan_before = plan.revisions if plan is not None else 0

        if self.metrics is not None:
            self.metrics.observe(name, tool_args)
            if step % 10 == 0:
                self._emit_metrics(step, plan)

        would_reject, gate = self.plan_gate(name, step, plan)
        if would_reject:
            self.tracer.event("tool_rejected", tool=name, step=step, reason="empty_plan")
            if gate:
                if self.console:
                    self.console.tool_result(name, gate, step)
                return gate

        # Multi-flag hand-off: once the ledger is due and still cannot name a
        # next hop, refuse *one* call (never a loop) and say what to write.
        if name == "update_plan":
            if self._ledger_due and plan is not None and stage.ready(plan.ledger_text()):
                self._ledger_due = 0
                self._ledger_blocked = False
        elif self._ledger_due and step >= self._ledger_due and not self._ledger_blocked:
            ledger_text = plan.ledger_text() if plan is not None else ""
            if not stage.ready(ledger_text):
                self._ledger_blocked = True
                self.tracer.event(
                    "stage_blocked", tool=name, step=step, flags_seen=self._flags_seen
                )
                message = (
                    "[多阶段 · 台账闸门] 这一次调用没有执行（只拦一次）。你已经拿到 "
                    f"{self._flags_seen} 个 flag，但账本里还没有可用的 NEXT。先花一步写账本，"
                    f"然后立刻继续：\n{stage.HINT}\n"
                    "写完这一步就恢复；账本里出现 OWNED 与一个不同于它的 NEXT 才算数。"
                )
                if self.console:
                    self.console.tool_result(name, message, step)
                return message

        # Loop detection
        loop_status = self.loop_detector.check(name, tool_args)
        if loop_status == "break":
            logger.warning(f"Loop break on {name} at step {step}")
            self.tracer.event("loop_break", tool=name, step=step)
            # Record the dead end instead of deleting the transcript: the failed
            # attempts ARE the evidence that this path is dead, and the plan line
            # survives compaction where raw history does not.
            before = plan.revisions if plan is not None else 0
            warning = _loop_break_warning(plan, name, tool_args)
            if plan is not None and plan.revisions != before:
                self.tracer.event("plan_ruled_out", step=step, item=_describe_call(name, tool_args)[:160])
                try:
                    from backend.tools.plan_tool import save_plan

                    await save_plan(ctx.deps, plan)
                except Exception:  # noqa: BLE001 - persistence is best effort
                    logger.debug("suppressed exception saving plan", exc_info=True)
            # Only shrink when we are genuinely over budget (never on a guess).
            if self.on_loop_break is not None:
                try:
                    self.on_loop_break()
                except Exception:  # noqa: BLE001 - compaction must never break a solve
                    logger.debug("suppressed exception in call_tool", exc_info=True)
            return warning

        result = await self.wrapped.call_tool(name, tool_args, ctx, tool)

        result_str = str(result) if result is not None else ""
        self.tracer.tool_result(name, result_str, step)
        if self.console:
            self.console.tool_result(name, result_str, step)

        # Remember everything the tools actually printed: submit_flag uses it to
        # tell a value the solver saw from a value it hallucinated. Model-authored
        # text (the plan) never counts — otherwise it could ground its own guess.
        # Tagged with where it came from: only output that mentioned the challenge
        # host can prove a flag was seen *on the target*.
        source = UNKNOWN
        if name != "update_plan":
            source = classify_source(name, tool_args, result_str, self.target_hosts)
        if self.ledger is not None and name != "update_plan":
            self.ledger.record(result_str, source=source)

        # New information? The same bytes from a *different* command is just as
        # stuck as the same command twice, so the decision is made on the output.
        if self.progress is not None:
            if name == "update_plan":
                plan = getattr(ctx.deps, "plan", None)
                if plan is not None and plan.revisions != plan_before:
                    self.progress.mark_progress()
                    # The stage ledger asked for exactly this write; stop nagging.
                    self._ledger_due = 0
            elif name not in _WAIT_TOOLS:
                # A step that never mentioned the challenge host (local repro,
                # own throwaway server) is not progress, however chatty it was.
                # A shell step that ran somewhere else is not evidence about the
                # target either, so it counts toward the stall counter too --
                # while a skill lookup or a fetched page stays neutral.
                # "Away" only means something when there is a target to be
                # away from.  Attachment-only challenges (RE, forensics,
                # crypto) have no host at all, so every bash step used to land
                # in the away branch and stall out after exactly 18 steps --
                # which is how four attachment challenges timed out on
                # 2026-11-18 while printing 91 distinct outputs.
                has_target = bool(self.target_hosts)
                self.progress.observe(
                    result_str,
                    target_side=(
                        None
                        if not has_target or source == UNKNOWN
                        else source != LOCAL
                    ),
                    away=has_target and source != TARGET and name == "bash",
                )
                notice = self.progress.notice()
                if notice:
                    result = f"{result}\n\n{notice}" if isinstance(result, str) else result
                    # A stall that keeps asserting the same thing is a dead end:
                    # write it into the plan so it survives context rebuilding.
                    # The wording has to match the counter that fired: telling a
                    # crypto run that its *fresh* local computation "brought no
                    # new information" is a false fact, and the model dutifully
                    # ruled out a live line of attack (winxy-pistol, 11-19).
                    kind = self.progress.stall_kind
                    if kind == "local":
                        verdict = f"连续 {self.progress.local_streak} 步只在本地跑，没有碰靶机"
                    elif kind == "away":
                        verdict = f"连续 {self.progress.away_streak} 步只在本机计算，没有和靶机交互"
                    else:
                        verdict = f"{self.progress.stalled} 步输出无新信息"
                    plan_now = getattr(ctx.deps, "plan", None)
                    if plan_now is not None:
                        before = plan_now.revisions
                        plan_now.note_ruled_out(f"{verdict}：{_describe_call(name, tool_args)}")
                        if plan_now.revisions != before:
                            self.tracer.event("plan_ruled_out", step=step, item=kind)
                            try:
                                from backend.tools.plan_tool import save_plan

                                await save_plan(ctx.deps, plan_now)
                            except Exception:  # noqa: BLE001 - best effort
                                logger.debug("suppressed exception saving plan", exc_info=True)
                    self.tracer.event(
                        "stalled",
                        step=step,
                        count=self.progress.stalled,
                        tool=name,
                        kind=kind,
                    )

        # Wall-clock checkpoints: at 50% / 80% of the budget the solver is told
        # what is left and that it must justify staying on the current hypothesis.
        checkpoint = self.budget_message()
        if checkpoint and isinstance(result, str):
            text, frac = checkpoint
            result = f"{result}\n\n---\n{text}"
            self.tracer.event("budget_checkpoint", step=step, frac=round(frac, 3))

        # Inject loop warning alongside result on "warn" level
        if loop_status == "warn":
            result = f"{result}\n\n{LOOP_WARNING_MESSAGE}" if isinstance(result, str) else result

        # Check for confirmed flag (startswith, so "INCORRECT" never matches)
        if name == "submit_flag":
            head = result_str.lstrip().upper()
            if head.startswith(("CORRECT", "ALREADY SOLVED")):
                self.tracer.event("flag_confirmed", tool=name, step=step)
                stage_note = self.stage_hint(
                    got_flag=head.startswith("CORRECT"),
                    total_flags=int(getattr(ctx.deps, "flag_count", 1) or 1),
                    step=step,
                )
                if stage_note and isinstance(result, str):
                    result = f"{result}\n\n---\n{stage_note}"
                    self.tracer.event("stage_hint", step=step, flags_seen=self._flags_seen)
            elif head.startswith("INCORRECT"):
                # A wrong submission is the only trigger the old code ignored.
                try:
                    submitted = str(tool_args.get("flag") or "")[:120]
                except Exception:  # noqa: BLE001 - args are model-provided
                    submitted = ""
                plan_now = getattr(ctx.deps, "plan", None)
                before_rev = plan_now.revisions if plan_now is not None else -1
                replan = self.replan_hint(value=submitted, plan=plan_now)
                self.tracer.event(
                    "replan_required",
                    step=step,
                    injected=bool(replan),
                    plan_changed=bool(plan_now is not None and plan_now.revisions != before_rev),
                )
                if plan_now is not None and plan_now.revisions != before_rev:
                    try:
                        from backend.tools.plan_tool import save_plan

                        await save_plan(ctx.deps, plan_now)
                    except Exception:  # noqa: BLE001 - best effort
                        logger.debug("suppressed exception saving plan", exc_info=True)
                if replan and isinstance(result, str):
                    result = f"{result}\n\n---\n{replan}"

        if step % 5 == 0 and ctx.deps.message_bus and isinstance(result, str):
            from backend.tools.core import do_check_findings
            findings_text = await do_check_findings(ctx.deps.message_bus, ctx.deps.model_spec)
            if findings_text and "No new findings" not in findings_text:
                result = f"{result}\n\n---\n{findings_text}"
                self.tracer.event("findings_injected", step=step)

        # A blind brief cannot name the product, so the skill library is consulted
        # again once the observation itself betrays what we are looking at.
        if isinstance(result, str):
            hint = self.skill_hint(result_str, step)
            if hint:
                result = f"{result}\n\n---\n{hint}"
                self.tracer.event("skill_hint", step=step)

        # A crash is evidence, not noise: spell out what to measure next.
        if isinstance(result, str):
            crash = self.crash_hint(result_str, step)
            if crash:
                result = f"{result}\n\n---\n{crash}"
                self.tracer.event("crash_hint", step=step, tool=name)

        # Spending is a signal too: a solved-but-expensive task and a doomed one
        # look identical from the inside, so say the number out loud.
        if isinstance(result, str) and step % 10 == 0 and step >= 10:
            notice = self.cost_notice(step)
            if notice:
                result = f"{result}\n\n---\n{notice}"
                self.tracer.event("cost_notice", step=step)

        # Re-render the plan into the observation every few steps: the system
        # prompt scrolls out of attention, a tool result does not.
        if step % 5 == 0 and isinstance(result, str):
            plan = getattr(ctx.deps, "plan", None)
            rendered = plan.render() if plan is not None else ""
            if rendered:
                result = f"{result}\n\n---\n{rendered}"
                self.tracer.event("plan_injected", step=step)
            elif step % 10 == 0:
                result = (
                    f"{result}\n\n---\n[你还没调用 update_plan。先写下当前假设和 2–4 条 TODO，"
                    "之后每完成一步就勾掉；死路写进 rule_out，别再试。]"
                )
                self.tracer.event("plan_nudge", step=step)

        # Multi-flag: the ledger was demanded at the last CORRECT and is still
        # empty. Nag once, on the next real tool result, not every step.
        if isinstance(result, str) and self._ledger_due:
            ledger = self.ledger_reminder(step)
            if ledger:
                result = f"{result}\n\n---\n{ledger}"
                self.tracer.event("ledger_reminder", step=step)

        # Operator hint typed in the terminal while solving — sticky text the
        # model sees on its next step and must follow.
        if isinstance(result, str):
            from backend.hints import pop_hints

            hints = await pop_hints(self.challenge)
            if hints:
                joined = "\n".join(f"- {h}" for h in hints)
                result = (
                    f"{result}\n\n---\n[操作员提示 / OPERATOR HINT — follow this]"
                    f"\n{joined}"
                )
                self.tracer.event("hint_injected", count=len(hints), step=step)
                logger.info("Injected %d operator hint(s)", len(hints))

        # Models drift back to English on long runs — remind on every tool result.
        if (
            self.think_chinese
            and isinstance(result, str)
            and result.strip()
        ):
            result = f"{result}\n\n{THINK_CHINESE_REMINDER}"

        return result


def _build_toolset(deps: SolverDeps) -> FunctionToolset[SolverDeps]:
    """Build the raw toolset for a solver agent."""
    tools = [bash, read_file, write_file, list_files, submit_flag]
    if getattr(deps.settings, "web_fetch_enabled", True):
        tools.append(web_fetch)
    tools += [webhook_create, webhook_get_requests, check_findings,
              notify_coordinator, update_plan]
    if not getattr(deps.settings, "fresh_solve", False):
        # Evaluation runs must not be handed notes (or flags) from earlier rounds.
        tools += [remember, recall]
    if deps.use_vision:
        tools.append(view_image)
    if getattr(deps.settings, "skills_enabled", True) and skills.catalog(
        skills.resolve_dir(getattr(deps.settings, "skills_dir", ""))
    ):
        # Only the index goes into the prompt; the body arrives via this tool.
        tools += [use_skill, search_skills]
    if getattr(deps.settings, "chains_enabled", True) and chains.catalog(
        chains.resolve_dir(getattr(deps.settings, "chains_dir", ""))
    ):
        # Chains are stage checklists: same deal, index in the prompt, body on demand.
        tools.append(use_chain)
    if getattr(deps.settings, "pocs_enabled", True) and pocs.brief_index():
        # ~1.7k offline POCs; the model calls this once it has a product/version.
        tools.append(search_pocs)
    if profiles.get_profile(getattr(deps.settings, "agent_profile", "ctf")).key == "audit":
        # Auditing reads a repository instead of probing a service: outline,
        # grep, paged read, then a finding that must cite a real file:line.
        tools += [repo_map, search_code, read_code, report_finding]
    return FunctionToolset(tools=tools, max_retries=4)


class Solver:
    """A single solver: one model, one container, one challenge."""

    def __init__(
        self,
        model_spec: str,
        challenge_dir: str,
        meta: ChallengeMeta,
        ctfd: CTFdClient,
        cost_tracker: CostTracker,
        settings: object,
        cancel_event: asyncio.Event | None = None,
        sandbox: DockerSandbox | None = None,
        owns_sandbox: bool | None = None,
    ) -> None:
        self.model_spec = model_spec
        self.model_id = model_id_from_spec(model_spec)
        self.challenge_dir = challenge_dir
        self.meta = meta
        self.ctfd = ctfd
        self.cost_tracker = cost_tracker
        self.settings = settings
        self.cancel_event = cancel_event or asyncio.Event()
        self._owns_sandbox = owns_sandbox if owns_sandbox is not None else (sandbox is None)

        # VPN settings live in .env (Settings); the sandbox and the target probe
        # read plain environment variables. Copy them across once, here.
        configure_vpn_from_settings(settings)

        self.sandbox = sandbox or DockerSandbox(
            image=getattr(settings, "sandbox_image", "ctf-sandbox"),
            challenge_dir=challenge_dir,
            memory_limit=getattr(settings, "container_memory_limit", "4g"),
            cpu_limit=float(getattr(settings, "container_cpu_limit", 0.0) or 0.0),
            # The egress lock (backend/egress.py) lets the container reach the
            # challenge target and nothing else. WEB_FETCH_ENABLED=0 only removes
            # a tool; a solver with a shell can curl a writeup without it.
            egress_hosts=target_hosts(getattr(meta, "connection_info", "")),
        )
        self.use_vision = supports_vision(model_spec)
        self.deps = SolverDeps(
            sandbox=self.sandbox,
            ctfd=ctfd,
            challenge_dir=challenge_dir,
            challenge_name=meta.name,
            workspace_dir="",
            use_vision=self.use_vision,
            cost_tracker=cost_tracker,
            settings=settings,
            connection_info=str(getattr(meta, "connection_info", "") or ""),
            flag_count=max(1, int(getattr(meta, "flag_count", 1) or 1)),
            # has_container is probed at pull time; None means "unknown", so the
            # category heuristic is only the fallback. A web/RE source-only
            # challenge must not sit in TARGET DOWN waiting for an instance.
            needs_target=(
                bool(getattr(meta, "has_container", None))
                if getattr(meta, "has_container", None) is not None
                else any(
                    k in str(getattr(meta, "category", "") or "").lower()
                    for k in ("web", "pwn", "二进制", "渗透")
                )
            ),
        )
        self.loop_detector = LoopDetector()
        self.progress = ProgressTracker(
            stall_limit=int(getattr(settings, "stall_steps", 18) or 0)
        )
        self.deps.submit_guard.max_wrong = int(
            getattr(settings, "max_wrong_submits", 6) or 0
        )
        self.deps.submit_guard.max_ungrounded = int(
            getattr(settings, "max_ungrounded_submits", 5) or 0
        )
        # T0 shadow instrumentation: no behaviour change, only visibility.
        self.metrics = RunMetrics()
        # Key rotation: a relay may serve several keys for one model and one of
        # them can die mid-batch (revoked / out of balance).  ``_model_override``
        # is the resolve_model() result built on the next healthy key.
        self._model_override: Any = None
        self._key_rotations = 0
        self._key_limit = 4
        # Provider failover chain (``CTF_MODEL_CHAIN`` in .env): when the current
        # relay has no healthy key left, move to the next spec instead of
        # letting the round die.  Read through Settings — pydantic loads .env
        # without exporting it, so an os.environ read here always saw "".
        self._spec_chain = failover_chain(self.model_spec, settings)
        self._spec_index = 0
        # How many times this run has moved down the chain.  Bounded so a batch
        # of dead relays ends the round instead of looping over the list.
        self._provider_hops = 0
        # Cap on a single request. A relay can accept the TCP connection and then
        # never answer; that raised no error, so neither the retry ladder nor the
        # provider hop ever fired and the whole challenge budget drained in one
        # silent call (2026-11-18, "Digital is a Scam": 9 minutes, 13 steps, 0 solved).
        self._request_timeout = int(getattr(settings, "ctf_model_request_timeout", 0) or 0)
        # Last sign of life from the model or a tool.  The watchdog cuts a run
        # when this goes stale; it is refreshed by every streamed part and every
        # tool call, so a slow-but-alive request is never mistaken for a dead one.
        self._last_activity = time.monotonic()
        self.tracer = SolverTracer(
            meta.name,
            self.model_id,
            mask=bool(getattr(settings, "trace_mask", True)),
            thinking_chars=int(getattr(settings, "trace_thinking_chars", 12_000) or 12_000),
        )
        self.agent_name = f"{meta.name}/{self.model_id}"
        self.console = SolverConsole(self.agent_name)
        self._agent: Agent[SolverDeps, FlagFound] | None = None
        self._messages: list = []
        self._step_count = [0]  # mutable ref shared with TracingToolset
        self._flag: str | None = None
        self._confirmed: bool = False
        self._findings: str = ""
        self._findings_saved: bool = False
        self._usage_recorded: bool = False
        # Opt-in "rebuild a minimal context each turn" mode (ctfy-agent style).
        # Off by default: the append-only transcript is better for short runs and
        # keeps the full trace for the writeup.
        self.compact_context = bool(getattr(settings, "compact_context", False))
        self.compact_window = int(getattr(settings, "compact_window", 6) or 0)
        self.compact_obs_chars = int(getattr(settings, "compact_obs_chars", 3000) or 0)
        # Fractions of the wall-clock budget at which to force a re-examination.
        marks: list[float] = []
        for part in str(getattr(settings, "budget_checkpoints", "") or "").split(","):
            try:
                value = float(part.strip())
            except ValueError:
                continue
            if 0.0 < value < 1.0:
                marks.append(value)
        self.budget_marks = tuple(sorted(marks))

    async def start(self) -> None:
        """Start the sandbox and build the agent."""
        if not self.sandbox._container:
            try:
                await self.sandbox.start()
            except Exception:
                # A half-started container (VPN failed, image missing, ...) must
                # not leak: it would hold a slot and, with a shared VPN account,
                # kick every later tunnel offline.
                try:
                    await self.sandbox.stop()
                except Exception:
                    logger.debug("sandbox.stop() after a failed start raised", exc_info=True)
                raise
        self.deps.workspace_dir = self.sandbox.workspace_dir

        # Filesystem as state: a plan written by an earlier turn (or an earlier
        # process after a crash) is reloaded instead of starting from zero.
        try:
            from backend.tools.plan_tool import restore_plan

            if await restore_plan(self.deps):
                self.tracer.event("plan_restored", step=0)
        except Exception:  # noqa: BLE001 - a missing plan is normal
            logger.debug("suppressed exception restoring plan", exc_info=True)

        arch_result = await self.sandbox.exec("uname -m", timeout_s=10)
        container_arch = arch_result.stdout.strip() or "unknown"

        distfile_names = list_distfiles(self.challenge_dir)
        # Match skills/chains on the file names too: a bare "RE1" with a generic
        # blurb matches nothing, while "solve.js" or "Enigma.zip" is a strong hint.
        match_text = f"{self.meta.name} {self.meta.description} {' '.join(distfile_names)}"
        skill_dir = skills.resolve_dir(getattr(self.settings, "skills_dir", ""))
        skills_on = bool(getattr(self.settings, "skills_enabled", True)) and bool(skills.catalog(skill_dir))
        skills_reco = ""
        if skills_on:
            hits = skills.match(
                self.meta.category,
                match_text,
                limit=2,
                directory=skill_dir,
            )
            skills_reco = "、".join(f"`{s.name}`" for s in hits)

        chain_dir = chains.resolve_dir(getattr(self.settings, "chains_dir", ""))
        chains_on = bool(getattr(self.settings, "chains_enabled", True)) and bool(chains.catalog(chain_dir))
        chains_reco = ""
        if chains_on:
            chain_hits = chains.match(
                self.meta.category,
                match_text,
                limit=1,
                directory=chain_dir,
            )
            chains_reco = "、".join(f"`{c.name}`" for c in chain_hits)

        system_prompt = build_prompt(
            self.meta,
            distfile_names,
            container_arch=container_arch,
            has_plan_tool=True,
            has_code_tools=profiles.get_profile(
                getattr(self.settings, "agent_profile", "ctf")
            ).key == "audit",
            has_poc_tool=bool(
                getattr(self.settings, "pocs_enabled", True) and pocs.brief_index()
            ),
            profile=getattr(self.settings, "agent_profile", "ctf"),
            platform_instructions=load_instructions(
                getattr(self.settings, "instructions_file", None)
            ),
            think_chinese=bool(getattr(self.settings, "think_chinese", True)),
            flag_hint=flagfmt.describe(
                getattr(self.settings, "flag_format", "") or "",
                getattr(self.settings, "flag_submit_mode", "full") or "full",
            ),
            prior_notes=(
                "" if getattr(self.settings, "fresh_solve", False)
                else memory.digest(self.meta.name)
            ),
            knowledge=(knowledge.digest(self.meta.category) if getattr(self.settings, "knowledge_enabled", True) else ""),
            skills_index=skills.index_text(self.meta.category, directory=skill_dir) if skills_on else "",
            skills_reco=skills_reco,
            chains_index=chains.index_text(self.meta.category, directory=chain_dir) if chains_on else "",
            chains_reco=chains_reco,
        )

        model = resolve_model(self.model_spec, self.settings)
        model_settings = resolve_model_settings(self.model_spec)
        raw_toolset = _build_toolset(self.deps)
        toolset = TracingToolset(
            wrapped=raw_toolset,
            tracer=self.tracer,
            loop_detector=self.loop_detector,
            step_counter=self._step_count,
            console=self.console,
            challenge=self.meta.name,
            think_chinese=bool(getattr(self.settings, "think_chinese", True)),
            on_loop_break=self._on_loop_break,
            progress=self.progress,
            ledger=self.deps.submit_guard.ledger,
            target_hosts=target_hosts(self.deps.connection_info),
            budget_marks=self.budget_marks,
            skill_dir=skill_dir if skills_on else None,
            skill_category=self.meta.category,
            cost_tracker=self.deps.cost_tracker,
            metrics=self.metrics,
            plan_guard=str(getattr(self.settings, "plan_guard", "off") or "off"),
            plan_guard_after=int(getattr(self.settings, "plan_guard_after", 15) or 15),
            touch=self._touch,
        )

        self._agent = Agent(
            model,
            deps_type=SolverDeps,
            system_prompt=system_prompt,
            model_settings=model_settings,
            toolsets=[toolset, *mcp.toolsets()],
            output_type=FlagFound,
            capabilities=self._capabilities(),
        )

        self.tracer.event(
            "start",
            challenge=self.meta.name,
            model=self.model_id,
            category=self.meta.category,
            value=self.meta.value,
            profile=getattr(self.settings, "agent_profile", "ctf"),
            compact_window=self.compact_window if self.compact_context else 0,
            difficulty=next(
                (t for t in (self.meta.tags or []) if t in ("入门", "简单", "中等", "困难")), ""
            ),
        )

        # Let the web UI inject hints through logs/hints/<challenge>.jsonl.
        try:
            from backend.hints import start_file_hint_watcher

            start_file_hint_watcher(self.meta.name)
        except Exception:
            logger.debug("suppressed exception in start", exc_info=True)
        logger.info(f"[{self.agent_name}] Solver started")

    def _resumable_history(self, messages: list[Any]) -> list[Any] | None:
        """The part of a live transcript that can be fed back as history.

        Cancelling a run mid-request leaves the graph state holding messages the
        next run cannot accept: a ``ModelResponse`` whose tool calls never got
        their returns (pydantic_ai keeps interrupted responses verbatim, see
        ``_clean_message_history``).  Only hand back a transcript whose every
        tool call has been answered.
        """
        if not messages:
            return None
        pending: set[str] = set()
        for msg in messages:
            parts = getattr(msg, "parts", ()) or ()
            for part in parts:
                if isinstance(part, ToolCallPart):
                    pending.add(part.tool_call_id)
                elif isinstance(part, (ToolReturnPart, RetryPromptPart)):
                    pending.discard(getattr(part, "tool_call_id", None))
        if pending:
            return None
        return list(messages)

    async def _stream_events(self, ctx: RunContext[SolverDeps], events: Any) -> None:
        """Print the model's thinking / narration live, one entry per part."""
        buf = ""
        # A node boundary means the model (or the tools) just did something:
        # this is the heartbeat the silence watchdog watches.
        self._touch()
        history = self._resumable_history(list(getattr(ctx, "messages", []) or []))
        if history and len(history) > len(self._messages):
            # Keep the transcript as it grows.  The run-level timeout used to
            # cancel the whole ``agent.run`` and throw away 45 steps of work,
            # because ``self._messages`` is only assigned on a clean return.
            self._messages = history
        try:
            async for ev in events:
                self._touch()
                if isinstance(ev, PartStartEvent):
                    buf = ""
                elif isinstance(ev, PartDeltaEvent):
                    chunk = getattr(ev.delta, "content_delta", None)
                    if chunk:
                        buf += chunk
                elif isinstance(ev, PartEndEvent):
                    part = ev.part
                    text = getattr(part, "content", "") or buf
                    if isinstance(part, ThinkingPart):
                        self.console.thinking(text)
                        self.tracer.thinking(text)
                    elif isinstance(part, TextPart):
                        self.console.text(text)
                        self.tracer.message(text)
                    buf = ""
        except Exception:  # noqa: BLE001 - printing must never break solving
            logger.debug("console stream printing failed", exc_info=True)

    async def _watch_dead_target(self, run_task: asyncio.Task[Any]) -> str | None:
        """Why this run should be cut short: a dead target, or a stalled solver.

        A dead container target used to be retried by the model until the
        per-challenge timeout (10 min of nothing); the tool gate counts the
        failures, and this watcher ends the run after a few in a row. The same
        loop also ends a lane whose last N tool results carried no new
        information at all — the model is issuing different commands that all
        return the same bytes, and every further step is pure cost.

        It also ends a run whose model went quiet: no token, no tool call, no
        node boundary for ``_request_timeout`` seconds. Cancelling here (rather
        than wrapping the whole run in one ``wait_for``) keeps the transcript
        that ``_stream_events`` has been saving step by step.
        """
        limit = int(getattr(self.settings, "target_down_limit", 3) or 3)
        window = float(getattr(self.settings, "target_down_seconds", 90.0) or 0.0)
        poll = 1.0
        if self._request_timeout:
            # Watch silence at a quarter of the budget so a dead relay is caught
            # close to the deadline instead of up to a second late.
            poll = min(1.0, max(0.05, self._request_timeout / 4))
        while not run_task.done():
            hits = int(getattr(self.deps, "target_down_hits", 0) or 0)
            since = float(getattr(self.deps, "target_down_since", 0.0) or 0.0)
            if hits >= limit and since and (time.time() - since) >= window:
                return "target_down"
            if self.progress.should_abort():
                return "stalled"
            if self._request_timeout and (time.monotonic() - self._last_activity) > self._request_timeout:
                return "silent"
            await asyncio.sleep(poll)
        return None

    def _touch(self) -> None:
        """Note that the model or a tool is still working."""
        self._last_activity = time.monotonic()

    def _failover_provider(self, reason: str) -> bool:
        """Move to the next provider in ``CTF_MODEL_CHAIN`` when keys run out."""
        if self._spec_index + 1 >= len(self._spec_chain):
            return False
        self._spec_index += 1
        next_spec = self._spec_chain[self._spec_index]
        try:
            self._model_override = resolve_model(next_spec, self.settings)
        except Exception:  # noqa: BLE001 - a broken spec must not kill the run
            logger.debug("could not resolve fallback provider %s", next_spec, exc_info=True)
            return False
        logger.warning(f"[{self.agent_name}] relay exhausted ({reason}); switching to {next_spec}")
        self.tracer.event(
            "provider_failover",
            challenge=self.meta.name,
            from_spec=self.model_spec,
            to_spec=next_spec,
            reason=reason,
            index=self._spec_index,
        )
        return True

    def _rotate_key(self, reason: str) -> bool:
        """Point the next run at the next healthy key of the same relay.

        The relay is ``_spec_chain[_spec_index]``, not ``model_spec``: after a
        hop the run is talking to the *fallback*.  On 2026-11-19 10:40 a 401
        from ``noxbin`` rotated ``agw`` (the original spec) and cooled its only
        key for six hours, so the healthy primary was locked out by a failure
        that never came from it.
        """
        if self._key_rotations >= self._key_limit:
            return False
        from backend.providers import get_provider

        current_spec = self._spec_chain[self._spec_index] if self._spec_chain else self.model_spec
        provider = provider_from_spec(current_spec)
        entry = get_provider(provider)
        if not entry:
            return False
        fresh = rotate_key(entry, reason)
        if not fresh:
            return self._failover_provider(reason)
        try:
            self._model_override = resolve_model(current_spec, self.settings)
        except Exception:  # noqa: BLE001 - a bad provider entry must not kill the run
            logger.debug("could not rebuild model after key rotation", exc_info=True)
            return False
        self._key_rotations += 1
        tail = fresh[-6:] if len(fresh) > 6 else fresh
        logger.warning(
            f"[{self.agent_name}] key …{tail} marked {reason}; rotated "
            f"({self._key_rotations}/{self._key_limit})"
        )
        self.tracer.event(
            "key_rotated",
            challenge=self.meta.name,
            provider=provider,
            reason=reason,
            key="…" + tail,
            rotation=self._key_rotations,
        )
        return True

    async def _run_watched_with_retry(self, run_once: Any) -> tuple[Any, str | None]:
        """Retry provider 5xx/429, then hop to the next provider in the chain.

        A relay key dies in ways that will never heal within this run: revoked
        (401), balance drained (402/429), its group empty (503
        ``NO_AVAILABLE_API_KEY_GROUP``).  Retrying the same key is a waste of a
        timed run, so those failures rotate to the next key in the pool and try
        again immediately.

        An *outage* is a different shape: on 2026-11-18 the relay answered 429
        and then 503 "Upstream service temporarily unavailable" for longer than
        the 70-second retry ladder, and two challenges burned their whole round
        on 0 steps.  Once a provider has failed every retry, the chain moves on
        instead of ending the round.
        """
        delays = (5, 20, 45)
        attempt = 0
        silences = 0
        while True:
            # A fresh attempt starts the silence budget over: the retry ladder
            # above may have slept through most of the previous one.
            self._touch()
            try:
                result, abort = await self._run_watched(run_once)
                if abort == "silent":
                    # Silence is the one failure the ladder below cannot see: the
                    # request neither succeeded nor raised. Hop at once (a relay
                    # that went quiet rarely wakes up inside this budget) and only
                    # retry in place when there is nowhere left to hop to. The
                    # transcript survives: ``_stream_events`` saved it step by
                    # step, so the next attempt continues instead of restarting.
                    silences += 1
                    logger.warning(
                        f"[{self.agent_name}] no model activity for {self._request_timeout}s; "
                        f"abandoning the request ({silences})"
                    )
                    self.tracer.event(
                        "model_timeout",
                        challenge=self.meta.name,
                        seconds=self._request_timeout,
                        attempt=silences,
                    )
                    if self._hop_provider(f"no response in {self._request_timeout}s"):
                        attempt = 0
                        self._touch()
                        continue
                    if silences < 2:
                        self._touch()
                        continue
                    raise ModelAPIError(
                        self.model_id,
                        f"model produced no activity {silences} times "
                        f"({self._request_timeout}s each)",
                    ) from None
                return result, abort
            except ModelHTTPError as exc:
                status = int(getattr(exc, "status_code", 0) or 0)
                body = str(getattr(exc, "body", "") or exc)
                if not (status == 403 and _is_gateway_block(exc)):
                    reason = classify_key_failure(status, body)
                    settled = status in {401, 402} or reason in {"quota", "group", "auth"}
                    if settled and self._rotate_key(reason):
                        # Same run, different key: do not spend a retry delay.
                        continue
                retryable = status in {429, 500, 502, 503, 504, 520, 522, 524}
                if status == 403 and _is_gateway_block(exc):
                    retryable = True
                if not retryable:
                    raise
                if attempt < len(delays):
                    delay = delays[attempt]
                    attempt += 1
                    logger.warning(f"[{self.agent_name}] provider {status}; retrying in {delay}s")
                    self.tracer.event(
                        "model_retry",
                        challenge=self.meta.name,
                        status=status,
                        attempt=attempt,
                    )
                    await asyncio.sleep(delay)
                    continue
                if self._hop_provider(f"http {status}"):
                    attempt = 0
                    continue
                raise
            except ModelAPIError as exc:
                # The gateway also drops sockets outright ("Connection error.")
                # under load; that is the same class of transient failure as a
                # 503 and must not be recorded as the agent failing the lab.
                if not _is_connection_failure(str(exc)):
                    raise
                if attempt < len(delays):
                    delay = delays[attempt]
                    attempt += 1
                    logger.warning(f"[{self.agent_name}] provider connection error; retrying in {delay}s")
                    self.tracer.event(
                        "model_retry",
                        challenge=self.meta.name,
                        status=0,
                        attempt=attempt,
                    )
                    await asyncio.sleep(delay)
                    continue
                if self._hop_provider("connection"):
                    attempt = 0
                    continue
                raise

    def _hop_provider(self, reason: str) -> bool:
        """Move down the provider chain once the current one is out of retries."""
        if self._provider_hops >= max(len(self._spec_chain) - 1, 0):
            return False
        if not self._failover_provider(reason):
            return False
        self._provider_hops += 1
        return True

    async def _run_watched(self, run_once: Any) -> tuple[Any, str | None]:
        """Await one agent run, but abort it early when the target died / stalled."""
        run_task: asyncio.Task[Any] = asyncio.create_task(run_once())
        watch = asyncio.create_task(self._watch_dead_target(run_task))
        try:
            done, _ = await asyncio.wait({run_task, watch}, return_when=asyncio.FIRST_COMPLETED)
            if run_task in done:
                return run_task.result(), None
            reason = watch.result() if watch.done() else "target_down"
            run_task.cancel()
            try:
                await run_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001 - aborted run
                logger.debug("aborted run early (%s)", reason, exc_info=True)
            return None, reason
        except asyncio.CancelledError:
            # The *caller* was cancelled (round timeout / manual stop).  The inner
            # agent task is a separate task: leaving it running means it keeps
            # issuing tool calls against a sandbox we are about to delete, and its
            # eventual "Sandbox not started" surfaces minutes later, attributed to
            # whatever challenge happens to be running then.
            run_task.cancel()
            try:
                await run_task
            except BaseException:  # noqa: BLE001, S110 - cleanup must not mask cancellation
                logger.debug("inner run task ended during cancellation", exc_info=True)
            raise
        finally:
            watch.cancel()

    async def run_until_done_or_gave_up(self) -> SolverResult:
        """Run the solver loop until flag found, gave up, or cancelled."""
        if not self._agent:
            await self.start()
        assert self._agent is not None

        t0 = time.monotonic()
        # One run = one usage row.  The swarm calls this again after a bump, and
        # those tokens are new spend, so the guard is per call: it only stops the
        # same Usage object from being counted twice (normal exit + `_finish`).
        self._usage_recorded = False
        pending: list[Any] = []

        def _finish(status: str) -> SolverResult:
            """Record this run's spend, then build the result that reports it.

            Stalled / target_down / cancelled lanes used to return before the
            only ``cost_tracker.record`` + ``tracer.usage`` pair, so their
            tokens were billed upstream and invisible in both the trace and
            the round total.  Every exit goes through here now.
            """
            self._record_usage(
                pending[0] if pending else None, time.monotonic() - t0
            )
            return self._result(status)

        try:
            from pydantic_ai.usage import Usage, UsageLimits

            async def _run_once():
                # Reuse the shared Usage across retries: pydantic-ai increments
                # it per response, so an attempt that died mid-run still gets
                # billed — creating a fresh object here dropped those tokens.
                call_usage = pending[0] if pending else Usage()
                pending[:] = [call_usage]
                return await self._agent.run(
                    "Solve this CTF challenge." if not self._messages else "Continue solving.",
                    deps=self.deps,
                    model=self._model_override,
                    message_history=self._messages if self._messages else None,
                    usage_limits=UsageLimits(request_limit=None),
                    usage=call_usage,
                    event_stream_handler=self._stream_events,
                    instructions=(
                        THINK_CHINESE_RULE
                        if getattr(self.settings, "think_chinese", True)
                        else None
                    ),
                )

            # A timeout / manual stop cancels mid-request.  The tokens the shared
            # Usage object already saw were billed upstream, so cancellation must
            # fall through to the outer handler, which records them via `_finish`.
            try:
                result, abort_reason = await self._run_watched_with_retry(_run_once)
            except Exception as exc:  # noqa: BLE001 - image retry / structured-output fallback
                text = str(exc).lower()
                if "exceeded maximum output retries" in text:
                    # The model answered in prose twice instead of calling
                    # final_result.  That is a formatting failure, not a dead
                    # target: one more sample from the same history usually
                    # complies, and crashing the whole lane (and the runner
                    # that called it) throws away a solvable lab.
                    logger.warning(
                        f"[{self.agent_name}] structured output failed twice; retrying"
                    )
                    self.tracer.event("output_retry", challenge=self.meta.name)
                    last_exc: Exception | None = None
                    for _attempt in range(2):
                        try:
                            result, abort_reason = await self._run_watched(_run_once)
                            last_exc = None
                            break
                        except Exception as retry_exc:  # noqa: BLE001 - report, do not crash
                            last_exc = retry_exc
                            logger.warning(f"[{self.agent_name}] output retry failed: {retry_exc}")
                    if last_exc is not None:
                        self._findings = (
                            "Structured output failed: the model kept answering in prose "
                            f"instead of calling final_result ({last_exc})."
                        )
                        return _finish(ERROR)
                else:
                    if "unsupported image" not in text and "image is valid" not in text:
                        raise
                    logger.warning(
                        f"[{self.agent_name}] Vision rejected an image; dropping images and retrying once"
                    )
                    self._messages = self._strip_images(self._messages)
                    result, abort_reason = await self._run_watched(_run_once)

            if abort_reason == "stalled":
                # The counter that fired decides the story.  An away abort has
                # stalled == 0 (those steps are not "the output repeats"), so the
                # old wording printed "0 steps without new information" and told
                # the supervisor nothing about what had actually happened.
                kind = self.progress.stall_kind
                if kind == "away":
                    detail = (
                        f"{self.progress.away_streak} steps without touching the target "
                        f"(steps={self.progress.steps})"
                    )
                    summary = (
                        f"Stalled: {self.progress.away_streak} steps ran at home without a "
                        f"single request to the target (steps={self.progress.steps}); "
                        f"{len(self.deps.submit_guard.rejected)} wrong flag(s) tried."
                    )
                elif kind == "local":
                    detail = (
                        f"{self.progress.local_streak} steps stayed local "
                        f"(steps={self.progress.steps})"
                    )
                    summary = (
                        f"Stalled: {self.progress.local_streak} steps never left the "
                        f"container (steps={self.progress.steps}); "
                        f"{len(self.deps.submit_guard.rejected)} wrong flag(s) tried."
                    )
                else:
                    detail = (
                        f"{self.progress.stalled} steps without new information "
                        f"(steps={self.progress.steps})"
                    )
                    summary = (
                        f"Stalled: {self.progress.stalled} tool results in a row carried no "
                        f"new information (steps={self.progress.steps}); "
                        f"{len(self.deps.submit_guard.rejected)} wrong flag(s) tried."
                    )
                logger.warning(f"[{self.agent_name}] {detail} - stopping this lane")
                self.tracer.event(
                    "stall_abort",
                    challenge=self.meta.name,
                    steps=self.progress.steps,
                    stalled=self.progress.stalled,
                    away_streak=self.progress.away_streak,
                    local_streak=self.progress.local_streak,
                    best=self.progress.best,
                    kind=kind,
                )
                self._findings = summary
                return _finish(STALLED)

            if abort_reason == "target_down":
                reason = getattr(self.deps, "target_down_reason", "") or "target unreachable"
                logger.warning(f"[{self.agent_name}] target is down - stopping: {reason}")
                self.tracer.event("target_down", challenge=self.meta.name, reason=reason[:300])
                self._findings = f"Target down, nothing solvable: {reason[:300]}"
                return _finish("target_down")

            duration = time.monotonic() - t0
            usage = pending[0] if pending else result.usage
            self._record_usage(usage, duration)

            # Track spend per model spec so configured budgets actually bind.
            try:
                from backend import quota
                from backend.cost_tracker import calc_cost

                quota.add_spend(
                    self.model_spec,
                    calc_cost(usage, self.model_id, provider_from_spec(self.model_spec)),
                )
            except Exception:  # noqa: BLE001 - quota accounting must never break solving
                logger.debug("suppressed exception in _run_once", exc_info=True)

            self._messages = result.all_messages()
            # Long solves outgrow the window: trim old turns before they cost us
            # a failed request (and keep the newest turns verbatim).
            self._compact_history()

            # Trace model responses from new messages
            from pydantic_ai.messages import ModelResponse, TextPart
            for msg in result.new_messages():
                if isinstance(msg, ModelResponse):
                    text_parts = [p.content for p in msg.parts if isinstance(p, TextPart)]
                    text = " ".join(text_parts)
                    msg_usage = msg.usage
                    self.tracer.model_response(
                        text[:500], self._step_count[0],
                        input_tokens=msg_usage.input_tokens if msg_usage else 0,
                        output_tokens=msg_usage.output_tokens if msg_usage else 0,
                    )

            output = result.output
            if isinstance(output, FlagFound):
                self._flag = output.flag
                self._findings = f"Flag found via {output.method}: {output.flag}"
                # In dry-run mode, structured output is sufficient (can't verify via CTFd)
                if self.deps.no_submit:
                    self._confirmed = True
            # CTFd confirmation always counts (the primary path when not in dry-run)
            if self.deps.confirmed_flag:
                self._confirmed = True
                self._flag = self._flag or self.deps.confirmed_flag

            if self._confirmed and self._flag:
                return _finish(FLAG_FOUND)
            if self.deps.practice_mode and isinstance(output, FlagFound) and output.flag:
                # Already-solved practice run: nothing can verify the flag, but the
                # solver did the work and reported one, so count it (unverified).
                self._flag = self._flag or output.flag
                self._findings = f"Flag (unverified practice run): {self._flag}"
                return _finish(FLAG_FOUND)
            return _finish(GAVE_UP)

        except SolverSkipped:
            logger.info(f'[{self.agent_name}] Skipped by operator')
            self.tracer.event('skipped', challenge=self.meta.name)
            return _finish('skipped')
        except asyncio.CancelledError:
            # Round timeout / manual stop: the tokens up to the cancel were
            # billed, so the usage row is written before the status is built.
            return _finish(CANCELLED)
        except Exception as e:
            logger.error(f"[{self.agent_name}] Error: {e}", exc_info=True)
            self._findings = f"Error: {e}"
            self.tracer.event("error", error=str(e))
            return _finish(ERROR)

    def _record_usage(self, usage: Any, duration: float) -> None:
        """Write this lane's spend to the cost tracker and the trace, once.

        ``usage`` is the shared pydantic-ai ``RunUsage`` the run has been
        incrementing per response, so it holds the real tokens even when the run
        was cut short.  ``None`` means this lane never reached a model call: no
        usage object, so nothing is written (an invented $0.00 row would claim
        the lane ran and cost nothing).
        """
        if usage is None or self._usage_recorded:
            return
        self._usage_recorded = True
        try:
            self.cost_tracker.record(
                self.agent_name,
                usage,
                self.model_id,
                provider_spec=provider_from_spec(self.model_spec),
                duration_seconds=duration,
            )
        except Exception:  # noqa: BLE001 - accounting must never break solving
            logger.debug("could not record usage", exc_info=True)
        agent_usage = self.cost_tracker.by_agent.get(self.agent_name)
        try:
            self.tracer.usage(
                usage.input_tokens,
                usage.output_tokens,
                usage.cache_read_tokens,
                agent_usage.cost_usd if agent_usage else 0.0,
            )
        except Exception:  # noqa: BLE001 - the trace must never break the return
            logger.debug("could not write usage event", exc_info=True)

    def _context_chars(self) -> int:
        total = 0
        for msg in self._messages:
            for part in getattr(msg, "parts", []) or []:
                content = getattr(part, "content", None)
                try:
                    total += len(content) if isinstance(content, str) else 400
                except TypeError:  # pragma: no cover - exotic part types
                    total += 400
        return total

    def _compact_history(self) -> int:
        """Shrink old turns so a long solve does not blow the context window.

        Keeps the last few turns intact (the model needs its current working
        state), truncates older tool output, drops stale reasoning and images,
        and records a `context_compacted` event. Returns freed characters.
        """
        from pydantic_ai.messages import (
            BinaryContent,
            TextPart,
            ThinkingPart,
            ToolCallPart,
            ToolReturnPart,
        )

        limit = int(getattr(self.settings, "context_limit_chars", 200_000) or 200_000)
        before = self._context_chars()
        if before <= limit:
            return 0
        keep = 8
        for msg in self._messages[:-keep]:
            for part in list(getattr(msg, "parts", []) or []):
                content = getattr(part, "content", None)
                if isinstance(part, ToolReturnPart):
                    if isinstance(content, list):
                        part.content = "[image/output omitted to save context]"
                    elif isinstance(content, str) and len(content) > 600:
                        part.content = content[:300] + "\n…[old tool output truncated]"
                elif isinstance(part, ToolCallPart):
                    args = getattr(part, "args", None)
                    if isinstance(args, str) and len(args) > 500:
                        part.args = args[:240] + "…"
                elif isinstance(part, ThinkingPart):
                    part.content = ""
                elif isinstance(part, TextPart) and isinstance(content, str) and len(content) > 1200:
                    part.content = content[:1200] + "…"
                elif isinstance(content, BinaryContent):
                    part.content = "[image omitted]"
        after = self._context_chars()
        if after < before:
            self.tracer.event("context_compacted", before=before, after=after)
            logger.info(f"[{self.agent_name}] compacted context {before} -> {after} chars")
        return before - after

    def _rollback_history(self) -> None:
        """Drop the middle of the conversation after a detected loop."""
        if len(self._messages) <= 6:
            return
        head = self._messages[:2]
        tail = self._messages[-4:]
        dropped = len(self._messages) - len(head) - len(tail)
        self._messages = head + tail
        self.tracer.event("context_rollback", dropped=dropped)

    def _on_loop_break(self) -> None:
        """Loop handling: keep the evidence, shrink only if over budget.

        The old behaviour (`_rollback_history`) deleted the middle of the
        transcript, including the attempts that proved the path was dead — so
        the model re-derived the same idea next turn. The dead end now lives in
        `deps.plan` (see `TracingToolset.call_tool`), which is cheap and survives
        compaction; the transcript itself is trimmed only when it is too big.
        """
        self._compact_history()

    @staticmethod
    def _strip_images(messages):
        """Remove BinaryContent parts from a pydantic-ai message list."""
        import copy

        from pydantic_ai.messages import BinaryContent

        cleaned = copy.deepcopy(messages)
        for msg in cleaned:
            parts = getattr(msg, "parts", None)
            if not parts:
                continue
            kept = [p for p in parts if not isinstance(getattr(p, "content", None), BinaryContent)]
            if len(kept) != len(parts):
                try:
                    msg.parts = kept  # type: ignore[attr-defined]
                except Exception:  # noqa: BLE001 - frozen dataclasses can be skipped
                    logger.debug("suppressed exception in _strip_images", exc_info=True)
        return cleaned

    def bump(self, insights: str) -> None:
        """Inject insights from siblings and prepare to resume."""
        bump_msg = ModelRequest(
            parts=[
                UserPromptPart(
                    content=(
                        "Your previous attempt did not find the flag. Here are insights "
                        "from other agents working on the same challenge:\n\n"
                        f"{insights}\n\n"
                        "Use these insights to try a different approach. "
                        "Do NOT repeat what has already been tried."
                    )
                )
            ]
        )
        self._messages.append(bump_msg)
        self.loop_detector.reset()
        # A bump is a fresh attempt: give the stall budget back, but keep the
        # digest memory so genuinely repeated output still counts as no progress.
        self.progress.reset()
        self.tracer.event("bump", insights=insights[:500])
        logger.info(f"[{self.agent_name}] Bumped with sibling insights")

    def _result(self, status: str, run_steps: int | None = None, run_cost: float | None = None) -> SolverResult:
        agent_usage = self.cost_tracker.by_agent.get(self.agent_name)
        cost = agent_usage.cost_usd if agent_usage else 0.0
        # Carry the plan's dead ends into findings/memory: the next round (or a
        # sibling lane reading the bump) must not re-walk them.
        plan = getattr(self.deps, "plan", None)
        if plan is not None and status != FLAG_FOUND:
            digest = plan.digest()
            if digest and digest not in self._findings:
                self._findings = f"{self._findings}\n[计划/PLAN] {digest}".strip()
        self.tracer.event("finish", status=status, flag=self._flag, confirmed=self._confirmed, cost_usd=round(cost, 4))
        if (
            self._findings
            and not self._findings_saved
            and status != FLAG_FOUND
            and not getattr(self.settings, "fresh_solve", False)
            and not _is_transient_failure(self._findings)
        ):
            self._findings_saved = True
            memory.note(self.meta.name, "findings", self._findings[:800])
        return SolverResult(
            flag=self._flag,
            status=status,
            findings_summary=self._findings[:2000],
            step_count=run_steps if run_steps is not None else self._step_count[0],
            cost_usd=run_cost if run_cost is not None else cost,
            log_path=self.tracer.path,
        )

    def _capabilities(self) -> list[Any]:
        """Opt-in history rebuilding: only pydantic-ai lanes get it."""
        if not self.compact_context or self.compact_window <= 0:
            return []
        return [ProcessHistory(self._rebuild_context, id="compact-context")]

    async def _rebuild_context(self, ctx: RunContext[SolverDeps], messages: list[Any]) -> list[Any]:
        """Replace the transcript with [goal + state + last N turns] before each request."""
        rebuilt = compact_messages(
            messages,
            window=self.compact_window,
            obs_chars=self.compact_obs_chars,
            deps=ctx.deps,
        )
        if len(rebuilt) != len(messages):
            self.tracer.event("context_rebuilt", before=len(messages), after=len(rebuilt))
        return rebuilt

    async def stop(self) -> None:
        self.tracer.event("stop", step_count=self._step_count[0])
        try:
            from backend.hints import stop_file_hint_watcher

            stop_file_hint_watcher(self.meta.name)
        except Exception:  # noqa: BLE001 - watcher cleanup is best effort
            logger.debug("suppressed exception in stop", exc_info=True)
        self.tracer.close()
        if self._owns_sandbox and self.sandbox:
            await self.sandbox.stop()
