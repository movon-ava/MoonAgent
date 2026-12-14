"""`update_plan` — the model's own working memory for one challenge.

The plan is also written to ``<workspace>/.ctf-plan.json`` after every change:
the in-process copy dies with the process, while the file survives context
compaction, a crash, or a switch of execution engine (filesystem as state).
"""

import json

from pydantic_ai import RunContext

from backend.deps import SolverDeps
from backend.plan import Plan, split_items

PLAN_FILE = ".ctf-plan.json"


def plan_path(deps: SolverDeps) -> str:
    base = str(getattr(deps, "workspace_dir", "") or "/challenge/workspace").rstrip("/")
    return f"{base}/{PLAN_FILE}"


async def save_plan(deps: SolverDeps, plan: Plan | None = None) -> bool:
    """Persist the plan; failures are never fatal (the run continues)."""
    plan = plan if plan is not None else deps.plan
    try:
        payload = json.dumps(plan.to_dict(), ensure_ascii=False)
        await deps.sandbox.write_file(plan_path(deps), payload)
        return True
    except Exception:  # noqa: BLE001 - persistence is best effort
        return False


async def restore_plan(deps: SolverDeps) -> bool:
    """Reload a plan saved by an earlier turn/process. True when restored."""
    try:
        raw = await deps.sandbox.read_file(plan_path(deps))
    except Exception:  # noqa: BLE001 - missing file is the normal case
        return False
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return False
    return deps.plan.load_dict(data)


async def update_plan(
    ctx: RunContext[SolverDeps],
    hypothesis: str | None = None,
    rule_out: str | None = None,
    evidence: str | None = None,
    todos: str | None = None,
) -> str:
    """Record your plan so you don't re-walk dead ends.

    Call this when you switch to a new theory, when a path is proven dead, or
    when you learn a hard fact. Keep each field to one short line.

    Args:
        hypothesis: the single theory you are testing now (replaces the old one).
        rule_out: a technique/route/payload that failed — appended, never retried.
        evidence: a literal observation (path, header, byte, error text) — appended.
        todos: replacement checklist, one item per line; prefix done ones with "[x]".
    """
    plan = ctx.deps.plan
    changed: list[str] = []

    if hypothesis is not None and plan.set_hypothesis(hypothesis):
        changed.append("hypothesis")
    for item in split_items(rule_out):
        if plan.note_ruled_out(item):
            changed.append("ruled_out")
    for item in split_items(evidence):
        if plan.note_evidence(item):
            changed.append("evidence")
    if todos is not None and plan.set_todos(todos):
        changed.append("todos")

    if not changed:
        return plan.render() or "Plan is still empty. Set a hypothesis and at least one todo."
    await save_plan(ctx.deps, plan)
    return (
        plan.render()
        + "\n\n[plan updated: "
        + ", ".join(dict.fromkeys(changed))
        + " — work the TODO list, do not retry anything under RULED OUT]"
    )
