"""Flag submission tool with an evidence requirement and guess discipline."""

from pydantic_ai import RunContext

from backend import memory
from backend.deps import SolverDeps
from backend.tools.core import do_submit_flag
from backend.verdict import Verdict, classify

SUBMIT_BLOCKED = (
    "SUBMIT BLOCKED — 缺少证据。请先补上 `evidence` 参数再提交，例如：\n"
    "- `evidence=\"/challenge/distfiles/flag.txt 内含 flag{...}，cat 输出见上一步\"`\n"
    "- `evidence=\"服务返回 cookie admin=...，解 JWT 得到 role=admin，再用它请求 /flag 得到 ...\"`\n"
    "- `evidence=\"sage 解出 m=..., 与题面给的 c 校验一致\"`\n"
    "只要一句话说明 flag 是怎么得到的即可（文件名/命令/响应片段）。"
)

VERIFY_BLOCKED = (
    "SUBMIT BLOCKED — 独立复核没有通过，这个值没有被提交（不消耗判题次数）。\n"
    "复核意见：{reason}\n"
    "补强证据后再提交：把产生这个值的命令、响应原文或文件内容贴进 evidence"
    "（证据必须和上次不同，否则复核不会重跑；同一个值最多再复核两次）；"
    "或者重新走一遍复现步骤，确认同样的输入能得到同样的值。不要只是换个说法重复提交。"
)


async def submit_flag(ctx: RunContext[SolverDeps], flag: str, evidence: str = "") -> str:
    """Submit a flag to the platform to verify it.

    ``evidence`` is required: one sentence (or a short command/output snippet)
    showing where the flag came from — a file path and what it contained, the
    service response, or the derivation. This stops guessed flags from burning
    the platform's submission quota.

    Returns CORRECT, ALREADY SOLVED, INCORRECT, PAUSED or UNGRADED. Only
    INCORRECT means the value was judged and is dead; PAUSED/UNGRADED mean the
    submission never reached the judge, so do not discard the answer.

    Do NOT submit placeholder flags like CTF{flag} or CTF{placeholder}, and do
    not re-submit a value this run already had rejected.
    """
    value = str(flag or "").strip()
    guard = getattr(ctx.deps, "submit_guard", None)
    if ctx.deps.no_submit:
        if guard is not None:
            if value in guard.attempted:
                return (
                    f'SKIPPED — "{value}" 本次运行已经提交过一次（--no-submit 只演示，'
                    "结果不会变）。不要重复提交，继续检查其他方向或直接给出结论。"
                )
            guard.attempted.add(value)
        return f'DRY RUN — would submit "{value}" but --no-submit is set.'

    settings = getattr(ctx.deps, "settings", None)
    require = bool(getattr(settings, "require_flag_evidence", True))
    fresh = bool(getattr(settings, "fresh_solve", False))
    evidence = " ".join(str(evidence or "").split())
    if require and not ctx.deps.practice_mode and not evidence:
        return SUBMIT_BLOCKED

    # Dedupe, grounding and the guess ceiling — refused locally, never judged.
    guard = getattr(ctx.deps, "submit_guard", None)
    if guard is not None:
        refusal = guard.check(value, evidence)
        if refusal:
            return refusal

    # Deterministic evidence check *before* the paid reviewer: the quote must
    # exist in something a tool actually printed. Reports citing evidence that
    # does not exist are the failure mode this prevents, and it costs nothing.
    # Only for pentest/audit: in CTF a flag is often *derived* (crypto/decode),
    # so "quote the output" would block a legitimate solve.
    profile = str(getattr(settings, "agent_profile", "ctf") or "ctf").lower()
    if (
        evidence
        and profile in {"pentest", "audit"}
        and guard is not None
        and not ctx.deps.practice_mode
        and not guard.ledger.seen(value, target_only=True)
        and not guard.ledger.quote_found(evidence, target_only=True)
    ):
        return (
            "EVIDENCE UNVERIFIED — 你写的证据在本次工具输出里找不到对应原文，所以没有提交"
            "（不消耗判题次数）。\n"
            "把产生 flag 的那一行原样贴进 evidence（例如 `cat /flag.txt` 返回的 `flag{…}`、"
            "响应的某行 header/body、文件里的一行），或者先重新执行一次复现命令。"
            "不要改写、不要总结成「服务返回了 flag」。"
        )

    # Independent review. A value no tool ever printed is a *claim*, and the
    # agent that guessed it is the worst judge of whether it is real (see
    # backend/verifier.py). A grounded value already carries its evidence - some
    # command printed it - so the default "auto" mode only reviews the rest.
    gate = str(getattr(settings, "evidence_gate", "auto") or "auto").strip().lower()
    # "Seen on the target" only: a value printed by the agent's own throwaway
    # server is not evidence, so it still deserves the independent review.
    grounded = bool(guard is not None and guard.ledger.seen(value, target_only=True))
    if gate != "off" and (gate == "always" or not grounded) and not ctx.deps.practice_mode:
        from backend.verifier import verify

        plan = getattr(ctx.deps, "plan", None)
        review = await verify(
            settings,
            flag=value,
            evidence=evidence,
            plan_text=plan.render() if plan is not None else "",
            observations=guard.ledger.recent(6) if guard is not None else [],
            challenge=ctx.deps.challenge_name,
        )
        if not review.confirmed:
            if guard is not None:
                guard.reject_locally(value, evidence)
            if not fresh:
                memory.note(ctx.deps.challenge_name, "verifier_rejected", f"{value} ← {review.reason}")
            return VERIFY_BLOCKED.format(reason=review.reason or "证据不足以复现该值")

    if evidence and not fresh:
        memory.note(ctx.deps.challenge_name, "evidence", f"{value} ← {evidence[:300]}")

    # Use deduped submission via swarm if available, otherwise direct client call
    if ctx.deps.submit_fn:
        display, is_confirmed = await ctx.deps.submit_fn(value)
    else:
        display, is_confirmed = await do_submit_flag(ctx.deps.ctfd, ctx.deps.challenge_name, value)

    verdict = classify(display)
    if is_confirmed:
        verdict = Verdict.CORRECT
    if guard is not None:
        guard.note(value, verdict)

    if verdict is Verdict.CORRECT:
        ctx.deps.confirmed_flag = value
        if not fresh:
            memory.note(ctx.deps.challenge_name, "flag", f"{value} 提交成功")
    elif verdict is Verdict.UNGRADED and display.lstrip().upper().startswith("PRACTICE"):
        ctx.deps.practice_mode = True
        if not fresh:
            memory.note(
                ctx.deps.challenge_name,
                "flag",
                f"{value}（练习模式：平台此前已解出，本次无法复验）",
            )
    elif verdict is Verdict.WRONG and not fresh:
        # Remember rejected guesses so the next round does not waste attempts.
        memory.note(ctx.deps.challenge_name, "rejected", value)
    return display
