"""Offline test for round mode (backend/round_runner.py).

Replaces the platform client and the challenge swarm with fakes, so it runs
without Docker, network or a real token.
Run with:  uv run python scripts/test_round_runner.py
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import round_runner, snapshot  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.solver_base import FLAG_FOUND  # noqa: E402

CHALLENGES = [
    {"id": 1, "name": "Hard One", "category": "pwn", "value": 500, "description": "x"},
    {"id": 2, "name": "Easy One", "category": "misc", "value": 100, "description": "y"},
    {"id": 3, "name": "Solved One", "category": "web", "value": 50, "description": "z"},
]


class FakePlatform:
    def __init__(self, challenges, solved):
        self.challenges = challenges
        self.solved = solved
        self.pulled: list[str] = []
        self.closed = False

    async def fetch_all_challenges(self):
        return list(self.challenges)

    async def fetch_solved_names(self):
        return set(self.solved)

    async def pull_challenge(self, challenge, output_dir):
        self.pulled.append(challenge["name"])
        d = Path(output_dir) / challenge["name"].lower().replace(" ", "-")
        (d / "distfiles").mkdir(parents=True, exist_ok=True)
        (d / "metadata.yml").write_text(
            "name: " + challenge["name"] + "\ncategory: " + challenge["category"]
            + "\nvalue: " + str(challenge["value"]) + "\ndescription: " + challenge["description"] + "\n",
            encoding="utf-8",
        )
        return str(d)

    async def close(self):
        self.closed = True


class FakeResult:
    def __init__(self, status, flag=None, log_path=""):
        self.status = status
        self.flag = flag
        self.log_path = log_path


def _fake_trace(name: str) -> str:
    return f"logs/trace-{name.replace(' ', '_')}-fake.jsonl"


class FakeSwarm:
    def __init__(self, challenge_dir, meta, **kwargs):
        self.meta = meta

    async def run(self):
        # "Easy One" solves, "Hard One" does not.
        trace = _fake_trace(self.meta.name)
        if self.meta.name == "Easy One":
            return FakeResult(FLAG_FOUND, "flag{easy}", log_path=trace)
        return FakeResult("failed", log_path=trace)


class FakeSlowSwarm:
    """Never finishes, but still holds the lane trace a real swarm would."""

    def __init__(self, challenge_dir, meta, **kwargs):
        self.meta = meta
        self.solvers = {
            "deepseek/deepseek-flash": SimpleNamespace(
                tracer=SimpleNamespace(path=_fake_trace(meta.name))
            )
        }

    async def run(self):
        await asyncio.sleep(3600)


class FakeNoTraceSwarm(FakeSlowSwarm):
    """Fails before the solver builds a result, so log_path is empty."""

    async def run(self):
        return FakeResult("failed")


class FakeConfirmedTimeoutSwarm(FakeSlowSwarm):
    """A lane submitted CORRECT, then kept looping until the round timeout."""

    def __init__(self, challenge_dir, meta, **kwargs):
        super().__init__(challenge_dir, meta, **kwargs)
        for solver in self.solvers.values():
            solver.deps = SimpleNamespace(confirmed_flag="flag{confirmed}")


async def main() -> int:
    settings = Settings(
        platform="ret2shell",
        ret2shell_url="https://r2s.test",
        ret2shell_token="tok",
        max_concurrent_challenges=2,
    )
    # keep snapshots out of the real logs/runs (the dashboard would offer to resume them)
    tmp = tempfile.TemporaryDirectory()
    original_runs = snapshot.RUNS_DIR
    snapshot.RUNS_DIR = Path(tmp.name) / "runs"

    # ---- selection: unsolved only, filters, and pick orders
    pool = round_runner._filter_pool(CHALLENGES, {"Solved One"})
    assert [c["name"] for c in round_runner._pick(pool, 1, "score")] == ["Easy One"]
    assert [c["name"] for c in round_runner._pick(pool, 10, "score")] == ["Easy One", "Hard One"]
    assert [c["name"] for c in round_runner._pick(pool, 1, "name")] == ["Easy One"]
    picks = {round_runner._pick(pool, 1, "random")[0]["name"] for _ in range(40)}
    assert picks == {"Easy One", "Hard One"}, picks
    print("selection ok (orders: score / name / random, solved excluded, capped)")

    # ---- min_score / only filters
    assert [c["name"] for c in round_runner._filter_pool(CHALLENGES, set(), min_score=200)] == ["Hard One"]
    assert [c["name"] for c in round_runner._filter_pool(CHALLENGES, set(), only=("easy",))] == ["Easy One"]
    print("filters ok (min-score, only)")

    # ---- include_solved puts finished challenges back into the pool
    all_names = [c["name"] for c in round_runner._filter_pool(CHALLENGES, {"Solved One"}, include_solved=True)]
    assert "Solved One" in all_names and len(all_names) == 3, all_names
    assert "Solved One" not in [c["name"] for c in round_runner._filter_pool(CHALLENGES, {"Solved One"})]
    print("include-solved ok (solved challenges can re-enter the pool)")

    # ---- round run with fakes
    platform = FakePlatform(CHALLENGES, {"Solved One"})
    round_runner.make_platform = lambda s: platform
    round_runner.platform_kind = lambda s: "ret2shell"
    round_runner.ChallengeSwarm = FakeSwarm

    async def _noop():
        return None

    round_runner.cleanup_orphan_containers = _noop

    out_dir = "F:/ctf_agent/logs/round-test"
    history = Path(out_dir) / "history.json"
    history.unlink(missing_ok=True)
    settings.round_history_file = str(history)
    summary = await round_runner.run_round(
        settings=settings,
        model_specs=["deepseek/deepseek-flash"],
        round_size=2,
        challenges_dir=out_dir,
        order="score",
        cooldown_hours=0,
    )
    print("summary:", {k: v for k, v in summary.items() if k != "results"})
    assert summary["selected"] == 2, summary
    assert summary["solved"] == 1, summary
    assert summary["results"]["Easy One"]["status"] == "solved", summary
    assert summary["results"]["Hard One"]["status"] == "unsolved", summary
    assert platform.closed, "platform must be closed"
    assert set(platform.pulled) == {"Easy One", "Hard One"}, platform.pulled
    print("round ok: 2 pulled, 1 solved, platform closed")

    # ---- the round left a resumable snapshot with per-challenge cost
    runs = snapshot.list_runs(5)
    assert runs, "round must write a snapshot"
    assert runs[0]["total"] == 2 and runs[0]["solved"] == 1, runs[0]
    assert "cost_by_challenge" in summary, summary.keys()
    # fakes write no traces, so every cost is 0 - but the field must be present per challenge
    state = snapshot.load(runs[0]["run_id"]) or {}
    costs = {n: c.get("cost_usd") for n, c in (state.get("challenges") or {}).items()}
    assert set(costs) == {"Easy One", "Hard One"} and all(v == 0.0 for v in costs.values()), costs
    print("snapshot ok:", runs[0]["run_id"], runs[0]["solved"], "/", runs[0]["total"], "cost", runs[0]["cost_usd"])

    # ---- the trace the lane wrote reaches state.json.trace
    # Regression: solve_one built its result dicts without `log_path`, so the
    # snapshot's `trace` was always "" and a finished run pointed at nothing.
    easy, hard = summary["results"]["Easy One"], summary["results"]["Hard One"]
    assert easy["log_path"] == _fake_trace("Easy One"), easy
    assert hard["log_path"] == _fake_trace("Hard One"), hard
    traces = {n: c.get("trace") for n, c in (state.get("challenges") or {}).items()}
    assert traces == {"Easy One": easy["log_path"], "Hard One": hard["log_path"]}, traces
    print("trace ok:", traces["Easy One"])

    # ---- a timed-out lane has no SolverResult: the snapshot still points at
    # the trace the swarm's lanes were writing when the clock ran out.
    platform_to = FakePlatform([CHALLENGES[0]], set())
    round_runner.make_platform = lambda s: platform_to
    round_runner.ChallengeSwarm = FakeSlowSwarm
    timeout_settings = Settings(
        platform="ret2shell",
        ret2shell_url="https://r2s.test",
        ret2shell_token="tok",
        max_concurrent_challenges=1,
        challenge_timeout_min=0.001,
    )
    timeout_settings.round_history_file = str(history)
    try:
        summary_to = await round_runner.run_round(
            settings=timeout_settings,
            model_specs=["deepseek/deepseek-flash"],
            round_size=1,
            challenges_dir=out_dir,
            order="name",
            cooldown_hours=0,
        )
    finally:
        round_runner.ChallengeSwarm = FakeSwarm
    timeout_entry = summary_to["results"]["Hard One"]
    assert timeout_entry["status"] == "timeout", timeout_entry
    assert timeout_entry["log_path"] == _fake_trace("Hard One"), timeout_entry
    state_to = snapshot.load(snapshot.list_runs(1)[0]["run_id"]) or {}
    assert state_to["challenges"]["Hard One"]["trace"] == timeout_entry["log_path"], state_to
    print("timeout trace ok:", timeout_entry["log_path"])

    # ---- a result that carries no log_path still points at the lane trace
    platform_nt = FakePlatform([CHALLENGES[0]], set())
    round_runner.make_platform = lambda s: platform_nt
    round_runner.ChallengeSwarm = FakeNoTraceSwarm
    try:
        summary_nt = await round_runner.run_round(
            settings=timeout_settings,
            model_specs=["deepseek/deepseek-flash"],
            round_size=1,
            challenges_dir=out_dir,
            order="name",
            cooldown_hours=0,
        )
    finally:
        round_runner.ChallengeSwarm = FakeSwarm
    nt_entry = summary_nt["results"]["Hard One"]
    assert nt_entry["log_path"] == _fake_trace("Hard One"), nt_entry
    state_nt = snapshot.load(snapshot.list_runs(1)[0]["run_id"]) or {}
    assert state_nt["challenges"]["Hard One"]["trace"] == _fake_trace("Hard One"), state_nt
    print("result fallback trace ok:", nt_entry["log_path"])

    # ---- a lane that confirmed a flag but kept looping is a solve, not a timeout
    round_runner.ChallengeSwarm = FakeConfirmedTimeoutSwarm
    try:
        summary_cf = await round_runner.run_round(
            settings=timeout_settings,
            model_specs=["deepseek/deepseek-flash"],
            round_size=1,
            challenges_dir=out_dir,
            order="name",
            cooldown_hours=0,
        )
    finally:
        round_runner.ChallengeSwarm = FakeSwarm
    cf_entry = summary_cf["results"]["Hard One"]
    assert cf_entry["status"] == "solved", cf_entry
    assert cf_entry["flag"] == "flag{confirmed}", cf_entry
    state_cf = snapshot.load(snapshot.list_runs(1)[0]["run_id"]) or {}
    assert state_cf["challenges"]["Hard One"]["status"] == "solved", state_cf
    assert state_cf["challenges"]["Hard One"]["flag"] == "flag{confirmed}", state_cf
    print("confirmed timeout solve ok:", cf_entry["flag"])

    # ---- attempt history: names recorded, and an all-recent pool falls back to retry
    hist = round_runner._load_history(history)
    assert set(hist) == {"Easy One", "Hard One"}, hist
    platform2 = FakePlatform(CHALLENGES, {"Solved One"})
    round_runner.make_platform = lambda s: platform2
    summary2 = await round_runner.run_round(
        settings=settings,
        model_specs=["deepseek/deepseek-flash"],
        round_size=2,
        challenges_dir=out_dir,
        order="random",
        cooldown_hours=6,
    )
    assert summary2["selected"] == 2, summary2  # everything recent -> retry anyway
    print("history ok: attempts recorded, all-recent pool retried instead of stalling")

    # ---- include_solved: finished challenges take part in the round
    history.unlink(missing_ok=True)
    platform3 = FakePlatform(CHALLENGES, {"Solved One"})
    round_runner.make_platform = lambda s: platform3
    summary3 = await round_runner.run_round(
        settings=settings,
        model_specs=["deepseek/deepseek-flash"],
        round_size=3,
        challenges_dir=out_dir,
        order="name",
        cooldown_hours=6,
        include_solved=True,
    )
    assert summary3["selected"] == 3, summary3
    assert "Solved One" in summary3["results"], summary3
    assert "Solved One" in platform3.pulled, platform3.pulled
    print("include-solved round ok: solved challenge pulled and solved again")

    # ---- missing token: clean error, no crash
    settings_no_token = Settings(platform="ret2shell", ret2shell_url="https://r2s.test", ret2shell_token="")
    round_runner.make_platform = lambda s: FakePlatform(CHALLENGES, set())
    summary = await round_runner.run_round(settings_no_token, ["deepseek/deepseek-flash"], 3)
    assert summary.get("error") == "missing token", summary
    print("missing-token ok:", summary["error"])

    # ---- an explicit max-env caps the *whole* round, not just target holders
    # Regression: `--max-env 1` with concurrency 5 dispatched five solvers (and
    # five sandboxes) because the cap only reached the container-challenge pool.
    history.unlink(missing_ok=True)
    capped = Settings(
        platform="ret2shell",
        ret2shell_url="https://r2s.test",
        ret2shell_token="tok",
        max_concurrent_challenges=5,
        max_environments=1,
    )
    seen_limits: list[int] = []
    original_configure = round_runner.configure_semaphore
    round_runner.configure_semaphore = lambda n: seen_limits.append(n)
    round_runner.make_platform = lambda s: FakePlatform(CHALLENGES, {"Solved One"})
    try:
        await round_runner.run_round(
            settings=capped,
            model_specs=["deepseek/deepseek-flash"],
            round_size=2,
            challenges_dir=out_dir,
            order="score",
            cooldown_hours=0,
        )
    finally:
        round_runner.configure_semaphore = original_configure
    assert seen_limits and seen_limits[0] == 1, seen_limits
    print("max-env caps concurrency ok:", seen_limits)

    snapshot.RUNS_DIR = original_runs
    tmp.cleanup()

    print("\nALL ROUND RUNNER CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
