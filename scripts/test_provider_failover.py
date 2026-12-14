"""Provider outages must not end a timed round.

On 2026-11-18 the cssm relay answered 429 and then 503 "Upstream service
temporarily unavailable" for longer than the retry ladder, and b-01 and b-02
burned a whole round on 0 steps each — the batch moved on and never came back.
The retry loop now hops down ``CTF_MODEL_CHAIN`` once a provider is out of
retries, and only gives up when the chain is exhausted.

These checks bind the real coroutine to a fake solver so the ladder can be
measured without a network: how many retries happen before a hop, whether the
hop happens at all, and that a fully dead chain still raises.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError  # noqa: E402

from backend.agents.solver import Solver  # noqa: E402

CHECKS = 0
SLEEPS: list[float] = []
# ``main`` replaces ``asyncio.sleep`` with a recorder so the retry ladder costs
# nothing; anything that needs to yield to the event loop keeps this handle.
REAL_SLEEP = asyncio.sleep


def check(name: str, condition: bool) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        print(f"FAIL {name}")
        raise SystemExit(1)


class _Tracer:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def event(self, name: str, **fields) -> None:
        self.events.append((name, fields))


def _fake(chain: list[str]) -> types.SimpleNamespace:
    fake = types.SimpleNamespace(
        agent_name="fake",
        model_spec=chain[0],
        model_id="fake-model",
        meta=types.SimpleNamespace(name="b-01"),
        tracer=_Tracer(),
        _spec_chain=list(chain),
        _spec_index=0,
        _provider_hops=0,
        _request_timeout=0,  # off unless a check turns it on
        _last_activity=time.monotonic(),
    )
    fake._touch = types.MethodType(Solver._touch, fake)
    fake.specs_seen = [chain[0]]

    def _failover(reason: str) -> bool:
        if fake._spec_index + 1 >= len(fake._spec_chain):
            return False
        fake._spec_index += 1
        fake.specs_seen.append(fake._spec_chain[fake._spec_index])
        return True

    fake._failover_provider = _failover
    fake._rotate_key = lambda reason: False
    fake._hop_provider = types.MethodType(Solver._hop_provider, fake)
    fake._run_watched_with_retry = types.MethodType(Solver._run_watched_with_retry, fake)
    return fake


async def _sleep_stub(delay: float) -> None:
    SLEEPS.append(delay)


def _run(fake, script: list[Exception | None]):
    """Run the retry loop against a scripted sequence of failures."""
    calls = {"n": 0}

    async def _run_watched(_run_once):
        index = calls["n"]
        calls["n"] += 1
        failure = script[index] if index < len(script) else script[-1]
        if failure is not None:
            raise failure
        return ("ok", None)

    fake._run_watched = _run_watched
    return asyncio.run(fake._run_watched_with_retry(lambda: None))


def main() -> int:
    global CHECKS
    asyncio.sleep = _sleep_stub  # type: ignore[assignment]

    # 1. Two transient 503s, then the provider recovers: no hop, both retries.
    SLEEPS.clear()
    fake = _fake(["cssm/x", "agw/x"])
    result = _run(fake, [ModelHTTPError(503, "m", "upstream"), ModelHTTPError(503, "m", "upstream"), None])
    check("recovers on the same provider", result == ("ok", None))
    check("retried twice before succeeding", SLEEPS == [5, 20])
    check("no provider hop when the provider recovers", fake._provider_hops == 0)
    check("stayed on the first spec", fake.specs_seen == ["cssm/x"])

    # 2. A provider that never recovers is abandoned after the ladder.
    SLEEPS.clear()
    fake = _fake(["cssm/x", "agw/x"])
    endless = ModelHTTPError(503, "m", "upstream")
    result = _run(fake, [endless] * 4 + [None])
    check("hops after the ladder", fake.specs_seen == ["cssm/x", "agw/x"])
    check("counts one hop", fake._provider_hops == 1)
    check("ladder delays are the documented ones", SLEEPS == [5, 20, 45])
    check("the fallback finished the run", result == ("ok", None))

    # 3. Connection-level drops behave like a 503.
    SLEEPS.clear()
    fake = _fake(["cssm/x", "agw/x"])
    dropped = ModelAPIError("m", "Connection error.")
    _run(fake, [dropped] * 4 + [None])
    check("a dropped socket also hops", fake._provider_hops == 1)
    check("connection retries used the ladder", SLEEPS == [5, 20, 45])

    # 4. Every provider down: the round still fails, but only after the last one.
    SLEEPS.clear()
    fake = _fake(["cssm/x", "agw/x"])
    try:
        _run(fake, [ModelHTTPError(503, "m", "upstream")] * 20)
    except ModelHTTPError:
        pass
    else:
        print("FAIL a dead chain must raise")
        raise SystemExit(1)
    CHECKS += 1
    check("hop count is bounded by the chain", fake._provider_hops == 1)
    check("never revisits a provider", fake.specs_seen == ["cssm/x", "agw/x"])

    # 5. Non-retryable statuses still raise at once.
    SLEEPS.clear()
    fake = _fake(["cssm/x", "agw/x"])
    try:
        _run(fake, [ModelHTTPError(400, "m", "bad request")])
    except ModelHTTPError:
        pass
    else:
        print("FAIL a 400 must raise")
        raise SystemExit(1)
    CHECKS += 1
    check("no retry and no hop for a 400", SLEEPS == [] and fake._provider_hops == 0)

    check_chain_comes_from_settings()
    check_silent_request_hops()
    check_silence_watchdog()

    print(f"{CHECKS} checks passed")
    return 0


def check_silent_request_hops() -> None:
    """A request that never answers must not eat the whole challenge budget.

    On 2026-11-18 ``trace-Digital_is_a_Scam-...191812.jsonl`` went from a tool
    result at 19:19:22 to the next thinking at 19:28:23 - nine silent minutes -
    and the round was cancelled at its 12-minute deadline with 13 steps spent.
    No ``model_retry`` and no ``provider_failover`` was logged, because the call
    neither succeeded nor raised. ``CTF_MODEL_REQUEST_TIMEOUT`` turns that
    silence into a failure the ladder can act on.

    The first attempt at this capped the *whole* ``agent.run`` in one
    ``asyncio.wait_for``: 300 s covered 45 steps of tool calls, so a live run was
    cancelled and its whole transcript thrown away.  Silence is now detected by
    the watchdog (no streamed part for N seconds) and returns ``"silent"`` so the
    transcript that was saved step by step survives the hop.
    """
    global CHECKS, SLEEPS

    fake = _fake(["cssm/x", "agw/x", "noxbin/x"])
    fake._request_timeout = 0.05
    calls = {"n": 0}
    script = ["silent", "silent", "ok"]

    async def _run_watched(_run_once):
        index = calls["n"]
        calls["n"] += 1
        return (None, "silent") if script[index] == "silent" else ("ok", None)

    fake._run_watched = _run_watched
    SLEEPS.clear()
    result = asyncio.run(fake._run_watched_with_retry(lambda: None))
    check("a silent provider is abandoned instead of waited on", result == ("ok", None))
    check("silence hops once per provider", fake._provider_hops == 2)
    check("every hop lands on the next relay", fake.specs_seen == ["cssm/x", "agw/x", "noxbin/x"])
    check("a silent request does not spend the retry ladder", SLEEPS == [])
    check(
        "silence is recorded in the trace",
        [name for name, _ in fake.tracer.events].count("model_timeout") == 2,
    )

    # Nowhere left to hop to: one in-place retry, then a clean failure.
    fake = _fake(["cssm/x"])
    fake._request_timeout = 0.05
    calls = {"n": 0}

    async def _always_silent(_run_once):
        calls["n"] += 1
        return (None, "silent")

    fake._run_watched = _always_silent
    try:
        asyncio.run(fake._run_watched_with_retry(lambda: None))
    except ModelAPIError:
        pass
    else:
        print("FAIL a permanently silent provider must raise")
        raise SystemExit(1)
    CHECKS += 1
    check("a dead chain gives up after two silent tries", calls["n"] == 2)
    check("no hop is possible with a single spec", fake._provider_hops == 0)


def check_silence_watchdog() -> None:
    """The watchdog must cut silence without cutting slow work.

    Two failure shapes have to stay distinguishable: a relay that accepted the
    connection and went quiet (cut it), and a run that is slow because it streams
    tokens or runs long local commands (never cut it).  The heartbeat is refreshed
    by every streamed part and every tool call, so the second shape keeps the
    watchdog asleep.
    """
    global CHECKS
    import time as _time

    # ``main`` replaced ``asyncio.sleep`` with a recorder, but the watchdog does
    # real polling: give it the real one back for the duration of this check.
    stubbed = asyncio.sleep
    asyncio.sleep = REAL_SLEEP

    fake = _fake(["cssm/x"])
    fake.settings = types.SimpleNamespace(target_down_limit=3, target_down_seconds=90.0)
    fake.deps = types.SimpleNamespace(target_down_hits=0, target_down_since=0.0)
    fake.progress = types.SimpleNamespace(should_abort=lambda: False)
    fake._request_timeout = 0.2
    fake._last_activity = _time.monotonic()
    fake._watch_dead_target = types.MethodType(Solver._watch_dead_target, fake)

    async def _never_done():
        await asyncio.Event().wait()

    async def _one(scenario: str) -> str | None:
        run_task = asyncio.ensure_future(_never_done())
        fake._last_activity = _time.monotonic()
        if scenario == "alive":
            async def _keep_alive():
                while not run_task.done():
                    fake._touch()
                    await REAL_SLEEP(0.05)

            keep = asyncio.ensure_future(_keep_alive())
            try:
                reason = await asyncio.wait_for(fake._watch_dead_target(run_task), timeout=0.8)
            except TimeoutError:
                reason = "still running"
            finally:
                keep.cancel()
                run_task.cancel()
            return reason
        try:
            return await asyncio.wait_for(fake._watch_dead_target(run_task), timeout=2.0)
        finally:
            run_task.cancel()

    check("a stale heartbeat is reported as silence", asyncio.run(_one("dead")) == "silent")
    check("a beating heartbeat is never cut", asyncio.run(_one("alive")) == "still running")

    # The transcript must survive: a history whose tool calls were all answered
    # can be replayed, one with an unanswered call cannot (pydantic_ai rejects it).
    from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart

    bare = object.__new__(Solver)
    answered = [
        ModelResponse(parts=[ToolCallPart(tool_name="bash", args="{}", tool_call_id="c1")]),
        ModelRequest(parts=[ToolReturnPart(tool_name="bash", content="ok", tool_call_id="c1")]),
    ]
    unanswered = [ModelResponse(parts=[ToolCallPart(tool_name="bash", args="{}", tool_call_id="c2")])]
    check("an answered transcript is replayable", bare._resumable_history(answered) == answered)
    check("an unanswered tool call is not replayed", bare._resumable_history(unanswered) is None)
    check("an empty transcript stays empty", bare._resumable_history([]) is None)


def check_chain_comes_from_settings() -> None:
    """The chain must survive the route .env actually takes into the run.

    The first version read ``os.environ["CTF_MODEL_CHAIN"]``. Pydantic loads
    ``.env`` into Settings *without* exporting it, so that read returned "" and
    ``_spec_chain`` was always a single entry: the hop above could never fire.
    On 2026-11-18 that cost b-01 and b-02 a whole round each on relay 503s while
    two healthy relays sat in .env. These checks pin the real plumbing, not a
    hand-injected chain.
    """
    from backend.config import Settings
    from backend.models import failover_chain

    global CHECKS
    body = (
        "DEFAULT_MODELS=cssm/deepseek-v4.1-flash\n"
        "CTF_MODEL_CHAIN=cssm/deepseek-v4.1-flash,agw/deepseek-v4.1-flash,noxbin/deepseek-v4.1-flash\n"
    )
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / ".env"
        env_file.write_text(body, encoding="utf-8")
        # This is exactly how the runners get their settings.
        settings = Settings(_env_file=str(env_file))

    saved = os.environ.pop("CTF_MODEL_CHAIN", None)
    try:
        check("settings carries the chain", settings.ctf_model_chain.startswith("cssm/"))
        check(
            "dotenv is not exported to os.environ",
            "CTF_MODEL_CHAIN" not in os.environ,
        )
        chain = failover_chain("cssm/deepseek-v4.1-flash", settings)
        check(
            "chain is model-first then the configured relays",
            chain
            == [
                "cssm/deepseek-v4.1-flash",
                "agw/deepseek-v4.1-flash",
                "noxbin/deepseek-v4.1-flash",
            ],
        )
        check(
            "the run's own model is not duplicated",
            failover_chain("agw/deepseek-v4.1-flash", settings).count("agw/deepseek-v4.1-flash") == 1,
        )
        check("a settings-less call still works", failover_chain("cssm/x", None) == ["cssm/x"])
    finally:
        if saved is not None:
            os.environ["CTF_MODEL_CHAIN"] = saved

    # A Solver built the way the runners build it must end up with the chain.
    import inspect

    source = inspect.getsource(Solver.__init__)
    check("solver reads the chain via the helper", "failover_chain(" in source)
    check(
        "solver no longer reads the chain out of os.environ",
        'os.environ.get("CTF_MODEL_CHAIN")' not in source,
    )


if __name__ == "__main__":
    raise SystemExit(main())
