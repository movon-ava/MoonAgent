"""Pydantic Settings — credentials from .env file + environment variables."""

from __future__ import annotations

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # CTFd
    ctfd_url: str = "http://localhost:8000"
    ctfd_user: str = "admin"
    ctfd_pass: str = "admin"
    ctfd_token: str = ""

    # API Keys
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""

    # Provider-specific (optional, for Bedrock/Azure/Zen fallback)
    aws_region: str = "us-east-1"
    aws_bearer_token: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    opencode_zen_api_key: str = ""

    # DeepSeek (OpenAI-compatible API)
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"

    # Model specs used when --models is not passed (comma separated),
    # e.g. "deepseek/deepseek-flash,deepseek/deepseek-v4-pro"
    default_models: str = ""
    # Benchmark runs use a cheaper relay by default so agent work keeps the
    # first-party key; empty means "use DEFAULT_MODELS".
    bench_model: str = ""
    # Relay failover order (comma separated specs). The run's own model is
    # always first; each entry here is only tried after the previous relay has
    # exhausted its retries. Read through Settings on purpose: pydantic loads
    # .env into this object without exporting it, so an os.environ read inside
    # the solver saw nothing and the hop never fired (2026-11-18 batch).
    ctf_model_chain: str = ""

    # Platform: "auto" | "ctfd" | "ret2shell" | "dasctf" | "ctf2"
    # (auto = ret2shell when a ret2shell token is set, dasctf when a DASCTF
    # access key is set, ctf2 when an agent token is set, otherwise ctfd)
    platform: str = "auto"

    # CTF² Agent Arena (ctf2.dasctf.com) — agent PAT from the connect page.
    ctf2_url: str = "https://ctf2.dasctf.com"
    ctf2_token: str = Field(
        "",
        validation_alias=AliasChoices("CTF2_AGENT_TOKEN", "CTF2_TOKEN"),
    )
    # Optional practice ground id/slug; empty = every practice ground.
    ctf2_ground: str = ""

    # CTF+ (ctfplus) sites such as geek2026.play.ctfplus.cn.
    # The token is the browser's `SessionStore` cookie value.
    ctfplus_url: str = "https://geek2026.play.ctfplus.cn"
    ctfplus_token: str = Field(
        "",
        validation_alias=AliasChoices("CTFPLUS_TOKEN", "CTFPLUS_SESSION"),
    )

    # DASCTF (羊城杯 / DASCTF online matches, AI Agent API)
    dasctf_url: str = "https://pro.dasctf.com"
    # Per-stage access key from the player console's 平台接入凭证 panel.
    dasctf_access_key: str = ""

    # Ret2Shell (西电 CTF 终端 / MoeCTF)
    ret2shell_url: str = "https://ctf.xidian.edu.cn"
    # Session token from localStorage.account.token (browser devtools).
    ret2shell_token: str = ""
    # Game id ("37"), game name ("MoeCTF 2026"), or "" for the active game.
    ret2shell_game: str = ""
    # Directions to pull (comma separated): web, misc, pwn, re, crypto.
    # "all" (or empty) disables the filter and pulls every category.
    challenge_categories: str = "web,misc,pwn,re,crypto"
    # Difficulty levels to pull (comma separated): 入门, 简单, 中等, 困难
    # (English aliases easy/medium/hard work too). Empty = all difficulties.
    challenge_difficulty: str = ""

    # TSec Benchmark (Tencent 云鼎) — player-side SDK; needs the training VPN.
    # base_url is the platform entry, e.g. https://benchmark.example.com
    tsec_base_url: str = Field("", validation_alias=AliasChoices("TSEC_BASE_URL", "TSEC_URL"))
    # BENCHMARK_TOKEN from the player console (never commit it).
    tsec_token: str = Field("", validation_alias=AliasChoices("TSEC_TOKEN", "BENCHMARK_TOKEN"))

    # Round mode: solve N unsolved challenges then exit (0 = disabled).
    round_size: int = 0
    # Round mode: skip challenges worth less than this (drops 0-point
    # "participation" tasks no solver can flag); 0 = keep everything.
    round_min_score: int = 1
    # Round mode: only solve challenges whose name contains one of these
    # substrings (comma separated, empty = no filter).
    round_only: str = ""
    # Round mode: how to pick challenges — "random" (default), "score" (cheapest
    # first) or "name" (alphabetical).
    round_order: str = "random"
    # Round mode: skip challenges attempted within this many hours so repeated
    # rounds explore the pool instead of re-picking the same ones (0 = disabled).
    round_cooldown_hours: float = 6.0
    # Round mode: also allow challenges already solved on the platform
    # (they compete with the unsolved ones; --only is the usual way to pick one).
    round_include_solved: bool = False
    # Round mode: attempt history file (also used by --retry bookkeeping).
    round_history_file: str = "logs/round-history.json"

    # Editable prompt file with flag format + submission rules (injected into
    # the solver system prompt). Relative to the working directory.
    instructions_file: str = "INSTRUCTIONS.md"

    # Infra
    sandbox_image: str = "ctf-sandbox"
    max_concurrent_challenges: int = 10
    # 0 = use the platform's own quota (CTF² reports max_environments).
    max_environments: int = 0
    # Per-challenge wall-clock budget in minutes; 0 disables the timeout.
    challenge_timeout_min: float = 0.0
    # Extra swarm rounds for a challenge that came back unsolved (0 = none).
    challenge_extra_rounds: int = 0
    # After a challenge is solved, write a Chinese writeup into writeup_dir.
    writeup_enabled: bool = False
    writeup_dir: str = "writeups"
    # Flag expectations: e.g. "moectf{}"; submit mode "full" or "inner".
    flag_format: str = ""
    flag_submit_mode: str = "full"
    # Ask the model to reason in Simplified Chinese (off = model default).
    think_chinese: bool = True
    # Skip challenges the platform already marks as solved when pulling.
    skip_solved_pull: bool = True
    # Require submit_flag(evidence=...) so guesses do not burn submission quota.
    require_flag_evidence: bool = True
    # Resume an unfinished run from logs/runs/<id>/state.json: "" = off,
    # "latest" = newest unfinished run, otherwise a run id.
    resume_run: str = ""
    # Soft cap on solver conversation size (characters); old turns are trimmed.
    context_limit_chars: int = 200_000
    # Mask flags, API keys and session tokens in trace files (logs/trace-*.jsonl).
    trace_mask: bool = True
    # How much of a thinking event reaches the trace. The old hard-coded 2 000
    # chars cut most reasoning away, so the CoT corpus could not be analysed;
    # raise or lower this instead of editing tracing.py. Masking now happens
    # *before* truncation, so a longer window cannot leak what a shorter hid.
    trace_thinking_chars: int = Field(
        12_000, validation_alias=AliasChoices("CTF_TRACE_THINKING_CHARS", "TRACE_THINKING_CHARS")
    )
    # Hard cap on ONE model request. A relay that accepts the connection and then
    # goes silent never raised an error, so no retry or provider hop could fire:
    # on 2026-11-18 one such call ate 9 minutes of a 12-minute challenge budget
    # and the "Digital is a Scam" round was cancelled with 13 steps spent. 0
    # disables the cap (old behaviour); it is a last line of defence, not a
    # latency target - real responses take 4-9 minutes through these relays.
    ctf_model_request_timeout: int = Field(
        300, validation_alias=AliasChoices("CTF_MODEL_REQUEST_TIMEOUT", "MODEL_REQUEST_TIMEOUT")
    )
    # Model HTTP proxy policy: "" = auto (probe the endpoint, bypass a dead proxy),
    # "1" = always honour HTTP(S)_PROXY, "0" = always connect directly.
    llm_trust_env: str = ""
    # Evaluation mode: no cross-round memory, no local challenge leftovers, so the
    # model really solves the challenge from the attached files alone.
    fresh_solve: bool = False
    # Comma separated challenge names to run, bypassing the sampler and cooldown
    # (the dashboard board writes this from the operator's selection).
    pick_challenges: str = ""
    # Consecutive failed target health checks before the solver stops and the
    # challenge is reported as "target_down" (instead of burning the timeout).
    target_down_limit: int = 3
    # How long (seconds) the failures must span before the target is declared
    # dead: a single flapping probe (VPN renegotiation, app restart) must never
    # end a solvable challenge.
    target_down_seconds: float = 90.0
    # Stop a lane after N tool results in a row brought no new information
    # (same output, even from different commands). 0 disables the hard stop.
    stall_steps: int = 18
    # Refuse *guessed* flags after this many wrong answers per solver; values
    # that really appeared in tool output are never blocked.
    max_wrong_submits: int = 6
    # How many submitted values may be ones the tools never printed (0 = none).
    max_ungrounded_submits: int = 5
    # Independent review of a flag claim before it reaches the platform:
    # "off" never reviews, "auto" reviews only values no tool ever printed,
    # "always" reviews every submission. The reviewer is a second, tool-less
    # model pass (backend/verifier.py) - it costs one call per review.
    evidence_gate: str = "auto"
    # Wall-clock fraction of the challenge budget at which the solver is forced
    # to re-examine (and usually abandon) its current hypothesis. 0 disables.
    budget_checkpoints: str = "0.5,0.8"
    # Plan gate: "off" | "shadow" (record only) | "on". Rejects *one* bash call
    # when the run is past plan_guard_after steps and no plan has been written.
    # Narrow on purpose: 461 traces show nobody plans before step 6, and 39% of
    # late-planning runs still solve, so only the truly unplanned get stopped.
    plan_guard: str = "off"
    plan_guard_after: int = 15
    # Container-side OpenVPN: host path of the .ovpn profile. When set, every
    # solver container starts its own tunnel (no admin rights on the host).
    ctf_openvpn_config: str = ""
    ctf_vpn_routes: str = ""
    ctf_vpn_health_url: str = ""
    ctf_sandbox_vpn_image: str = ""
    # Rebuild a minimal context before every model request (goal + plan state +
    # the last N turns) instead of replaying the whole transcript. Saves tokens
    # on long runs; off by default so short runs keep their full trace.
    compact_context: bool = False
    # How many recent model turns to keep verbatim in that mode.
    compact_window: int = 6
    # Per-observation cap (head+tail) for retained tool output in that mode.
    compact_obs_chars: int = 3000
    # Working profile injected into every solver prompt: "ctf" (flag capture)
    # or "pentest" (authorized red-team assessment). Both keep the same
    # thinking-chain accumulation (plan / ruled out / evidence / playbooks).
    agent_profile: str = "ctf"
    # Deterministic side-effect gates (backend/opsec.py): refuse destructive
    # commands for every profile, and out-of-scope hosts / mass scanners for
    # pentest and audit. "off" disables the whole check.
    opsec_mode: str = "auto"
    # Extra authorised hosts, comma separated (on top of connection_info).
    opsec_allowed_hosts: str = ""
    # Opt out of the destructive-command rule (rare: a challenge that asks for it).
    opsec_allow_destructive: bool = False
    # Let mass scanners / brute forcers through; they then only get a warning.
    opsec_allow_noisy: bool = False
    opsec_block_bridge: bool = True
    # JSON map role -> model spec, e.g. {"writeup": "deepseek/deepseek-flash"}
    role_models: str = ""
    # Inject knowledge/<category>.md checklists into solver prompts.
    knowledge_enabled: bool = True
    # List skills/*.md in the prompt and let the solver load one with use_skill().
    skills_enabled: bool = True
    # Directory the skill catalogue is read from (relative paths use the repo root).
    skills_dir: str = "skills"
    chains_enabled: bool = True
    chains_dir: str = "chains"
    # Offline POC index (knowledge/pocs/index.jsonl); exposes the search_pocs tool.
    pocs_enabled: bool = True
    # Benchmarks turn this off: an agent that can search the web for the CVE id
    # it was handed is not being measured, it is being helped.
    web_fetch_enabled: bool = True
    # Renew live challenge targets every N seconds so they do not expire
    # mid-solve (0 disables the heartbeat).
    env_heartbeat_s: float = 300.0
    # Minimum gap between two platform API requests (seconds). The DASCTF/CTF²
    # APIs rate-limit bursts; 0.8s is the reference agent's floor.
    platform_request_interval: float = 0.8
    # Worker pools: attachment-only challenges vs challenges that need a target.
    max_attachment_workers: int = 4
    max_target_workers: int = 0  # 0 = platform quota (CTF2 max_environments)
    # Drill mode: solve one direction per batch (misc -> re -> crypto -> ...).
    round_rotate: bool = False
    # Fast attack: sweep the candidate pool easy -> hard, dropping slow challenges
    # instead of letting a few hard ones block the round.
    blitz_mode: bool = False
    # 0 = the whole candidate pool; otherwise stop after this many challenges.
    blitz_max_challenges: int = 0
    # Per-challenge budget in blitz mode (minutes); 0 = 6.
    blitz_timeout_min: float = 0.0
    # Batch size for drill mode; 0 = concurrency.
    rotate_batch: int = 0
    max_attempts_per_challenge: int = 3
    container_memory_limit: str = "4g"
    container_cpu_limit: float = 0.0

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
        "populate_by_name": True,
    }
