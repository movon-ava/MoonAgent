"""Pydantic AI tool wrappers — thin delegation to backend.tools.core."""

import os
import time

from pydantic_ai import RunContext

from backend import deadline, opsec
from backend.deps import SolverDeps
from backend.tools.core import (
    do_bash,
    do_check_findings,
    do_list_files,
    do_read_file,
    do_web_fetch,
    do_webhook_create,
    do_webhook_get_requests,
    do_write_file,
)


async def _probe_target(deps: SolverDeps, targets) -> tuple[bool, str]:
    """Probe from the container when the target is only reachable there."""
    from backend.sandbox import NETWORK_ENV

    in_container = bool(os.environ.get("CTF_OPENVPN_CONFIG", "").strip()) or bool(
        os.environ.get(NETWORK_ENV, "").strip()
    )
    if in_container:
        from backend.prompts import _rewrite_connection_info

        # Inside the solver container "127.0.0.1" is the sandbox itself, not the
        # host that publishes a local lab.  The prompt already rewrites it, so
        # the probe has to use the same name or every local target looks dead.
        info = _rewrite_connection_info(deps.connection_info)
        return await targets.check_in_sandbox(
            deps.sandbox, info, cache_key=deps.challenge_name
        )
    return targets.check(deps.connection_info, cache_key=deps.challenge_name)


async def _own_addrs(deps: SolverDeps) -> set[str]:
    """Addresses of the solver container itself; callbacks to them are local.

    A reverse shell / reverse callback has to reach us at our own IP (often the
    tun0 address), which is never in the challenge allowlist. Blocking that
    would forbid a legitimate technique, so collect them once per container.
    """
    sandbox = deps.sandbox
    cached = getattr(sandbox, "own_addrs", None)
    if cached is not None:
        return cached
    addrs: set[str] = set()
    try:
        out = await sandbox.exec("hostname -I 2>/dev/null || true", timeout_s=10)
        for token in (out.stdout or "").split():
            if token.count(".") == 3 and all(p.isdigit() for p in token.split(".")):
                addrs.add(token)
    except Exception:
        addrs = set()
    try:
        sandbox.own_addrs = addrs
    except Exception:  # noqa: BLE001 - a dataclass without slots always takes it
        return addrs
    return addrs


def _opsec_gate(
    deps: SolverDeps, command: str, *, own: set[str] | None = None
) -> opsec.Decision:
    """Deterministic side-effect check; the refusal becomes the tool result."""
    settings = getattr(deps, "settings", None)
    mode = str(getattr(settings, "opsec_mode", "auto") or "auto").strip().lower()
    if mode in {"off", "0", "false", "no"}:
        return opsec.Decision(True, "")
    allowed: set[str] = set(own or ())
    info = deps.connection_info or {}
    for value in (info.values() if isinstance(info, dict) else [info]):
        if isinstance(value, str):
            allowed |= opsec.hosts_in(value)
    extra = str(getattr(settings, "opsec_allowed_hosts", "") or "")
    allowed |= {part.strip().lower() for part in extra.split(",") if part.strip()}
    return opsec.check(
        command,
        profile=str(getattr(settings, "agent_profile", "ctf") or "ctf"),
        allowed_hosts=allowed,
        allow_destructive=bool(getattr(settings, "opsec_allow_destructive", False)),
        allow_noisy=bool(getattr(settings, "opsec_allow_noisy", False)),
        block_bridge=bool(getattr(settings, "opsec_block_bridge", True)),
    )


async def _target_gate(deps: SolverDeps) -> str:
    """Return an error message when the challenge target is unreachable."""
    from backend import targets

    if not deps.connection_info:
        if getattr(deps, "needs_target", False):
            # Never let a container challenge fall back to port scanning: it
            # wastes tokens and can hit unrelated services on the host.
            deps.target_down_hits += 1
            deps.target_down_reason = "no target environment was started for this challenge"
            if deps.notify_coordinator:
                try:
                    await deps.notify_coordinator(
                        f"[no target] {deps.challenge_name}: the platform gave no endpoint"
                    )
                except Exception:  # noqa: BLE001, S110 - notification is best effort
                    pass
            if deps.target_down_hits >= 2:
                return (
                    f"NO TARGET yet for {deps.challenge_name}: this challenge needs a live "
                    "instance, but none has been started for this solve.\n\nSTOP: polling will "
                    "not create an instance and port scanning is forbidden. Finish now and "
                    "report that the target is unavailable."
                )
            return (
                f"NO TARGET yet for {deps.challenge_name}: this challenge needs a live "
                "instance, but none has been started for this solve. Do not scan ports "
                "or guess host.docker.internal; ask the coordinator to (re)build the "
                "target, or wait for the other container challenge to finish."
            )
        return ""
    ok, detail = await _probe_target(deps, targets)
    if ok:
        deps.target_down_hits = 0
        deps.target_down_since = 0.0
        return ""
    now = time.time()
    if not deps.target_down_since:
        deps.target_down_since = now
    deps.target_down_hits += 1
    deps.target_down_reason = detail
    if deps.notify_coordinator:
        try:
            await deps.notify_coordinator(f"[target down] {deps.challenge_name}: {detail}")
        except Exception:  # noqa: BLE001, S110 - notification is best effort
            pass
    # A probe can flap: the VPN renegotiates, a container restarts its app, the
    # platform rotates an instance. Only give up once the failures span a real
    # window (90s) *and* the count is high enough - one bad probe must never
    # turn a solvable challenge into "target down".
    down_for = now - deps.target_down_since if deps.target_down_since else 0.0
    if deps.target_down_hits >= 4 and down_for >= 90.0:
        return (
            f"{detail}\n\nSTOP: the target is dead and cannot be rebuilt from inside the "
            "solver. Do not call more tools - finish now and report that the target is down."
        )
    return (
        f"{detail}\n\n(probe {deps.target_down_hits} in a row, {down_for:.0f}s so far - the "
        "probe may be flapping. If a previous command of yours did reach the service, keep "
        "working; retry once with a plain curl before trusting this message.)"
    )


async def bash(ctx: RunContext[SolverDeps], command: str, timeout_seconds: int = 120) -> str:
    """Execute a bash command inside the sandboxed Docker container.

    Distfiles are at /challenge/distfiles/ (read-only).
    Write generated/repaired files to /challenge/workspace/ (writable).
    Challenge services are reachable via host.docker.internal.
    Run `cat /tools.txt` to see all installed tools.
    """
    # Pure check first: a destructive or out-of-scope command must not even
    # trigger a target probe, and the refusal is cheaper to read than an error.
    verdict = _opsec_gate(ctx.deps, command, own=await _own_addrs(ctx.deps))
    if not verdict.allowed:
        return verdict.message
    blocked = await _target_gate(ctx.deps)
    if blocked:
        return blocked
    # Never let a long-running command outlive the challenge budget: the runner
    # cancels the solver at the deadline, but a blocking exec would swallow the
    # rest of the round without producing anything.
    left = deadline.remaining()
    if left is not None:
        if left <= 5:
            return (
                "STOP: the challenge time budget is nearly gone. Do not start new "
                "commands - summarise what you have and finish now."
            )
        timeout_seconds = max(1, min(int(timeout_seconds or 120), int(left)))
    result = await do_bash(ctx.deps.sandbox, command, timeout_seconds)
    if verdict.message:
        return f"{verdict.message}\n\n{result}"
    return result


async def read_file(ctx: RunContext[SolverDeps], path: str) -> str:
    """Read a file from the container. For distfiles use paths like /challenge/distfiles/readme.txt."""
    return await do_read_file(ctx.deps.sandbox, path)


async def write_file(ctx: RunContext[SolverDeps], path: str, content: str) -> str:
    """Write a file into the container."""
    return await do_write_file(ctx.deps.sandbox, path, content)


async def list_files(ctx: RunContext[SolverDeps], path: str = "/challenge/distfiles") -> str:
    """List files in a directory inside the container."""
    return await do_list_files(ctx.deps.sandbox, path)


async def check_findings(ctx: RunContext[SolverDeps]) -> str:
    """Check for new findings from other agents working on the same challenge.

    Call this periodically to see if siblings have discovered useful information.
    """
    return await do_check_findings(ctx.deps.message_bus, ctx.deps.model_spec)


async def notify_coordinator(ctx: RunContext[SolverDeps], message: str) -> str:
    """Send a message to the coordinator about a strategic discovery or request.

    Use this when you find something that affects the overall competition strategy,
    like discovering a flag format pattern, a shared vulnerability across challenges,
    or when you need help from other solvers.
    """
    if ctx.deps.notify_coordinator:
        try:
            await ctx.deps.notify_coordinator(message)
            return "Message sent to coordinator."
        except Exception as e:
            return f"Notification failed: {e}"
    return "No coordinator connected."


async def web_fetch(ctx: RunContext[SolverDeps], url: str, method: str = "GET", body: str = "") -> str:
    """Fetch a URL from the host. Useful for web challenges.

    Prefer bash+curl inside the sandbox for cookies/sessions.
    """
    return await do_web_fetch(url, method, body)


async def webhook_create(ctx: RunContext[SolverDeps]) -> str:
    """Create a webhook.site token for out-of-band HTTP callbacks (XSS, SSRF, bot challenges)."""
    return await do_webhook_create()


async def webhook_get_requests(ctx: RunContext[SolverDeps], uuid: str) -> str:
    """Retrieve HTTP requests received by a webhook.site token."""
    return await do_webhook_get_requests(uuid)
