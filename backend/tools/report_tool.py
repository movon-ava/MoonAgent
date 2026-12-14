"""`report_finding`: the audit profile's only way to claim a result.

A finding is a *claim with a location*. Before it is written down, the
referenced file:line and the quoted code are checked against the actual
repository — a model that invents file names, line numbers or code has its
finding rejected locally, with the observed lines handed back so it can
correct itself. That check is deterministic and free; the expensive reviewer
is only needed for things code cannot confirm.
"""

from __future__ import annotations

import re
import shlex

from pydantic_ai import RunContext

from backend import memory
from backend.deps import SolverDeps
from backend.tools.core import do_bash

__all__ = ["FINDINGS_DIR", "report_finding", "severities"]

FINDINGS_DIR = "audit"
FINDINGS_FILE = "audit/findings.md"
WORKSPACE_MOUNT = "/challenge/workspace"
SEVERITY_ORDER = ("critical", "high", "medium", "low", "info")


def findings_path(deps) -> str:
    """Where findings live: the host-mounted workspace, so they survive the run.

    ``deps.workspace_dir`` is the *host* path (the sandbox mounts it at
    ``/challenge/workspace``), so writing through it from inside the container
    would create nonsense files; the mount point is what we use here.
    """
    del deps  # kept for signature symmetry with other tools
    return f"{WORKSPACE_MOUNT}/{FINDINGS_FILE}"


def severities() -> tuple[str, ...]:
    return SEVERITY_ORDER


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _quote_key(snippet: str) -> str:
    """The part of the snippet that must appear verbatim in the file."""
    text = _norm(snippet)
    return text[:60] if len(text) >= 12 else ""


async def report_finding(
    ctx: RunContext[SolverDeps],
    title: str,
    severity: str,
    path: str,
    line: int,
    snippet: str,
    impact: str,
    flow: str = "",
    poc: str = "",
    fix: str = "",
) -> str:
    """Record a verified finding (file:line + the exact code you read).

    The file, the line and `snippet` are checked against the repository before
    anything is written: copy the line verbatim from `read_code` output. Use
    `flow` for the data path (source → transform → sink) and `poc` for the
    reproduction you actually ran. Findings land in ``audit/findings.md`` and
    in the run's memory.

    Args:
        title: one line, what is wrong.
        severity: critical / high / medium / low / info.
        path: file path inside the sandbox.
        line: 1-based line number of the sink (or of the tainted assignment).
        snippet: the code on that line, copied verbatim.
        impact: what an attacker gains.
        flow: source → … → sink, with file:line for each hop.
        poc: command/request you ran and what it returned.
        fix: concrete remediation.
    """
    sev = _norm(severity).lower() or "medium"
    if sev not in SEVERITY_ORDER:
        return f"BAD SEVERITY {severity!r} — use one of: {', '.join(SEVERITY_ORDER)}."
    line_no = int(line or 0)
    if line_no <= 0:
        return "BAD LINE — give the 1-based line number of the sink (see read_code output)."
    key = _quote_key(snippet)
    if not key:
        return (
            "SNIPPET TOO SHORT — paste the code line (or a distinctive fragment of it, "
            ">= 12 chars) exactly as read_code printed it."
        )

    lo, hi = max(1, line_no - 3), line_no + 3
    probe = (
        f"test -f {shlex.quote(path)} || {{ echo '__NOFILE__'; exit 0; }}; "
        f"sed -n '{lo},{hi}p' {shlex.quote(path)} | nl -ba -v {lo}"
    )
    observed = await do_bash(ctx.deps.sandbox, probe, timeout_seconds=60)
    if "__NOFILE__" in observed:
        return f"FINDING REJECTED — no such file: {path} (check with repo_map)."
    observed_norm = _norm(observed)
    if key not in observed_norm:
        return (
            f"FINDING REJECTED — the quoted code does not appear at {path}:{line_no} "
            f"(±3 lines). Actual lines there:\n{observed[:1200]}\n"
            "Fix the line number or copy the snippet verbatim; do not paraphrase code."
        )

    entry = [
        f"## [{sev.upper()}] {_norm(title) or 'untitled'}",
        f"- **位置**：`{path}:{line_no}`",
        f"- **代码**：`{_norm(snippet)}`",
    ]
    if flow:
        entry.append(f"- **数据流**：{_norm(flow)}")
    entry.append(f"- **影响**：{_norm(impact) or '未说明'}")
    if poc:
        entry.append(f"- **复现**：{_norm(poc)}")
    if fix:
        entry.append(f"- **修复**：{_norm(fix)}")

    payload = "\n".join(entry)
    target = findings_path(ctx.deps)
    write = (
        f"mkdir -p {shlex.quote(target.rsplit('/', 1)[0])} && "
        f"cat >> {shlex.quote(target)} <<'__CTF_FINDING_END__'\n"
        f"{payload}\n__CTF_FINDING_END__\n"
    )
    await do_bash(ctx.deps.sandbox, write, timeout_seconds=30)
    # Count *after* appending: the heading carries no number, so a lost count
    # cannot produce two "## 1." entries.
    counted = await do_bash(
        ctx.deps.sandbox, f"grep -c '^## ' {shlex.quote(target)} || echo 0", timeout_seconds=30
    )
    try:
        total = max(int((counted or "1").strip().splitlines()[0]), 1)
    except (ValueError, IndexError):
        total = 1

    memory.note(ctx.deps.challenge_name, "finding", f"[{sev}] {_norm(title)} @ {path}:{line_no}")
    return (
        f"FINDING RECORDED ({sev}) — {path}:{line_no}. "
        f"{total} finding(s) now in {target}. "
        "Keep hunting: this is one finding, not the audit."
    )
