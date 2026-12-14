"""Provider flakes must not be reported as agent failures.

cssmapi returns 503 under load; before this, one 503 mid-run killed the whole
lane and the benchmark counted a solvable lab as unsolved.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError  # noqa: E402

import backend.agents.solver as solver_module  # noqa: E402
from backend.agents.solver import Solver  # noqa: E402


async def _fast_sleep(_seconds, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003 - test shim
    return None


solver_module.asyncio.sleep = _fast_sleep  # type: ignore[assignment] - keep the suite fast


class _Tracer:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def event(self, name: str, **kwargs) -> None:
        self.events.append((name, kwargs))


def _new_solver() -> Solver:
    """A Solver without __init__, wired with just what the retry ladder reads.

    ``_run_watched_with_retry`` consults the provider-failover state after the
    retry ladder runs out, so a bare object must carry a (single-entry, hence
    "no hop available") chain or it raises AttributeError instead of testing
    the retry path this file is about.
    """
    solver = object.__new__(Solver)
    solver.agent_name = "test"
    solver.meta = type("M", (), {"name": "lab"})()
    solver.tracer = _Tracer()
    solver._spec_chain = ["test/model"]
    solver._spec_index = 0
    solver._provider_hops = 0
    solver._model_override = None
    # No request cap: this file is about the HTTP retry ladder, and a cap here
    # would turn every case into the silence path it does not test.
    solver._request_timeout = 0
    return solver


def _bare_solver(flaky: int, status: int = 503) -> tuple[Solver, dict]:
    solver = _new_solver()
    state = {"calls": 0}

    async def fake_run_once():
        state["calls"] += 1
        if state["calls"] <= flaky:
            raise ModelHTTPError(status_code=status, model_name="m", body={"message": "x"})
        return f"result-{state['calls']}"

    async def fake_run_watched(run_once):
        return await run_once(), None

    solver._run_watched = fake_run_watched  # type: ignore[method-assign]
    state["run_once"] = fake_run_once
    return solver, state


def test_retry_recovers_from_503() -> None:
    solver, state = _bare_solver(flaky=2)
    result, reason = asyncio.run(solver._run_watched_with_retry(state["run_once"]))
    assert result == "result-3", result
    assert reason is None, reason
    assert state["calls"] == 3, state
    assert len(solver.tracer.events) == 2, solver.tracer.events


def test_non_retryable_status_raises() -> None:
    solver, state = _bare_solver(flaky=5, status=400)
    try:
        asyncio.run(solver._run_watched_with_retry(state["run_once"]))
    except ModelHTTPError as exc:
        assert exc.status_code == 400, exc
    else:
        raise AssertionError("400 must not be retried")
    assert state["calls"] == 1, state


def test_gives_up_after_three_retries() -> None:
    solver, state = _bare_solver(flaky=99)
    try:
        asyncio.run(solver._run_watched_with_retry(state["run_once"]))
    except ModelHTTPError:
        pass
    else:
        raise AssertionError("persistent 503 must surface")
    assert state["calls"] == 4, state  # first try + 3 retries


def test_retry_recovers_from_connection_drop() -> None:
    """A dropped socket is the same transient class as a 503 (seen on NYU runs)."""
    solver = _new_solver()
    state = {"calls": 0}

    async def fake_run_once():
        state["calls"] += 1
        if state["calls"] == 1:
            raise ModelAPIError(model_name="m", message="Connection error.")
        return "result-2"

    async def fake_run_watched(run_once):
        return await run_once(), None

    solver._run_watched = fake_run_watched  # type: ignore[method-assign]
    result, reason = asyncio.run(solver._run_watched_with_retry(fake_run_once))
    assert result == "result-2", result
    assert reason is None, reason
    assert state["calls"] == 2, state
    assert solver.tracer.events[0][0] == "model_retry", solver.tracer.events


def test_connection_failure_ignores_auth_errors() -> None:
    solver = _new_solver()
    state = {"calls": 0}

    async def fake_run_once():
        state["calls"] += 1
        raise ModelAPIError(model_name="m", message="Invalid API key")

    async def fake_run_watched(run_once):
        return await run_once(), None

    solver._run_watched = fake_run_watched  # type: ignore[method-assign]
    try:
        asyncio.run(solver._run_watched_with_retry(fake_run_once))
    except ModelAPIError as exc:
        assert "Invalid API key" in str(exc), exc
    else:
        raise AssertionError("auth errors must not be retried")
    assert state["calls"] == 1, state


if __name__ == "__main__":
    test_retry_recovers_from_503()
    test_non_retryable_status_raises()
    test_gives_up_after_three_retries()
    test_retry_recovers_from_connection_drop()
    test_connection_failure_ignores_auth_errors()
    print("model retry: 5 checks passed")
