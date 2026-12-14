# 项目简报（供只读评审 agent 使用）

- 根目录：`F:\ctf_agent`
- 顶层文件类型：{'': 5, '.example': 1, '.md': 4, '.zip': 2, '.py': 10, '.toml': 1, '.lock': 1}

## 顶层目录
- `_acct.py` — 59 行
- `_acct2.py` — 61 行
- `_bf.py` — 31 行
- `_cal.py` — 25 行
- `_enum.py` — 62 行
- `_mail.py` — 105 行
- `_sqli2.py` — 44 行
- `_variant.py` — 61 行
- `_watch.py` — 18 行
- `AGENTS.md` — 79 行
- `arena/` — 59 files, 40 .py
- `backend/` — 89 files, 89 .py
- `cache/` — 5000+ files, 2341+ .py（已截断，超过扫描上限）
- `challenges/` — 786 files, 34 .py
- `config/` — 3 files, 0 .py
- `dasctf_20261107/` — 42 files, 0 .py
- `docker/` — 91 files, 88 .py
- `docs/` — 37 files, 0 .py
- `installers/` — 2 files, 0 .py
- `INSTRUCTIONS.md` — 89 行
- `pull_challenges.py` — 366 行
- `pyproject.toml` — 76 行
- `README.md` — 587 行
- `refs/` — 405 files, 0 .py
- `sandbox/` — 4 files, 0 .py
- `scripts/` — 176 files, 166 .py
- `session-588f4c54-30cd-4ea8-b278-d7da8225f2f5/` — 0 files, 0 .py
- `SETUP_CN.md` — 932 行
- `tests/` — 2 files, 2 .py
- `tools/` — 2 files, 0 .py
- `workspaces/` — 5000+ files, 335+ .py（已截断，超过扫描上限）
- `writeups/` — 70 files, 0 .py

## backend/ 逐文件行数
| 文件 | 行数 |
| --- | --- |
| `backend/__init__.py` | 74 |
| `backend/agents/__init__.py` | 0 |
| `backend/agents/claude_coordinator.py` | 148 |
| `backend/agents/claude_solver.py` | 391 |
| `backend/agents/codex_coordinator.py` | 242 |
| `backend/agents/codex_solver.py` | 567 |
| `backend/agents/coordinator_core.py` | 571 |
| `backend/agents/coordinator_loop.py` | 284 |
| `backend/agents/coordinator_tools.py` | 142 |
| `backend/agents/deepseek_coordinator.py` | 178 |
| `backend/agents/solver.py` | 1632 |
| `backend/agents/swarm.py` | 410 |
| `backend/benchguard.py` | 56 |
| `backend/chains.py` | 225 |
| `backend/cli.py` | 703 |
| `backend/compact.py` | 151 |
| `backend/concurrency.py` | 52 |
| `backend/config.py` | 254 |
| `backend/cost_tracker.py` | 297 |
| `backend/ctf2.py` | 856 |
| `backend/ctfd.py` | 277 |
| `backend/ctfplus.py` | 521 |
| `backend/dasctf.py` | 655 |
| `backend/deadline.py` | 69 |
| `backend/deps.py` | 99 |
| `backend/flagfmt.py` | 117 |
| `backend/heartbeat.py` | 86 |
| `backend/hints.py` | 211 |
| `backend/keypool.py` | 191 |
| `backend/knowledge.py` | 53 |
| `backend/local_sandbox.py` | 122 |
| `backend/loop_detect.py` | 59 |
| `backend/maintenance.py` | 78 |
| `backend/mcp.py` | 94 |
| `backend/memory.py` | 85 |
| `backend/message_bus.py` | 54 |
| `backend/metrics.py` | 94 |
| `backend/models.py` | 369 |
| `backend/notify.py` | 246 |
| `backend/opsec.py` | 250 |
| `backend/output_types.py` | 26 |
| `backend/pauses.py` | 71 |
| `backend/plan.py` | 214 |
| `backend/platform.py` | 140 |
| `backend/platformgate.py` | 97 |
| `backend/platforms/base.py` | 162 |
| `backend/pocs.py` | 217 |
| `backend/poller.py` | 125 |
| `backend/procs.py` | 174 |
| `backend/profiles.py` | 180 |
| `backend/progress.py` | 293 |
| `backend/prompts.py` | 396 |
| `backend/provenance.py` | 95 |
| `backend/providers.py` | 180 |
| `backend/pwn_hints.py` | 83 |
| `backend/quota.py` | 247 |
| `backend/ret2shell.py` | 747 |
| `backend/roles.py` | 46 |
| `backend/round_runner.py` | 897 |
| `backend/runtime.py` | 94 |
| `backend/sandbox.py` | 784 |
| `backend/selector.py` | 120 |
| `backend/settings_schema.py` | 250 |
| `backend/skills.py` | 255 |
| `backend/snapshot.py` | 130 |
| `backend/solver_base.py` | 42 |
| `backend/stage.py` | 83 |
| `backend/submissions.py` | 111 |
| `backend/submit_guard.py` | 106 |
| `backend/targetenv.py` | 75 |
| `backend/targets.py` | 197 |
| `backend/tools/__init__.py` | 0 |
| `backend/tools/chain_tool.py` | 35 |
| `backend/tools/code_tool.py` | 140 |
| `backend/tools/core.py` | 375 |
| `backend/tools/flag.py` | 146 |
| `backend/tools/memory_tool.py` | 28 |
| `backend/tools/plan_tool.py` | 87 |
| `backend/tools/poc_tool.py` | 31 |
| `backend/tools/report_tool.py` | 151 |
| `backend/tools/sandbox.py` | 243 |
| `backend/tools/skill_tool.py` | 70 |
| `backend/tools/vision.py` | 23 |
| `backend/tracing.py` | 125 |
| `backend/tsec.py` | 194 |
| `backend/verdict.py` | 95 |
| `backend/verifier.py` | 145 |
| `backend/writeup.py` | 205 |
| `backend/wsrx.py` | 235 |

## scripts/（run = 运行器，test = 测试，_ = 临时脚本）
`_agg.py`(_,56), `_analyze_tsec.py`(_,21), `_cybench_debug.py`(_,35), `_cybench_inventory.py`(_,33), `_cybench_layout.py`(_,21), `_diagnose_runs.py`(_,108), `_gw_wait.py`(_,49), `_llm_tap.py`(_,133), `_nyu_progress.py`(_,25), `_patch_bench_model.py`(_,40), `_replay_progress.py`(_,94), `_start_webui.py`(_,43), `_tsec_block.py`(_,24), `_tsec_forget.py`(_,28), `_tsec_grep.py`(_,21), `_tsec_summary.py`(_,45), `_yuque_retry.py`(_,54), `acct_brute.py`(run,93), `acct_inject.py`(run,68), `acct_probe.py`(run,81), `acct_supervisor.py`(run,135), `acct_tests2.py`(run,81), `agent_registry.py`(run,522), `ai_canary.py`(run,403), `api_probe.py`(run,273), `arena_api.py`(run,161), `arena_fetch.py`(run,86), `audit_traces.py`(run,319), `batch_report.py`(run,184), `chain_report.py`(run,207), `check_arena_pkg.py`(run,170), `check_sandbox_tools.py`(run,100), `check_wsrx.py`(run,38), `cleanup_logs.py`(run,42), `close_ctf2_envs.py`(run,66), `close_envs.py`(run,47), `cot_export.py`(run,185), `cot_report.py`(run,241), `coverage_report.py`(run,88), `cvebench_run.py`(run,457), `cybench_run.py`(run,536), `deepseek_probe.py`(run,98), `deepseek_toolchoice_probe.py`(run,66), `export_dasctf_attachments.py`(run,299), `failures_report.py`(run,199), `feishu_publish.py`(run,255), `harvest_chain.py`(run,637), `import_pocs.py`(run,221), `inspect_pai.py`(run,30), `list_ctf2.py`(run,93), `list_ctfplus.py`(run,74), `list_dasctf.py`(run,96), `list_ret2shell.py`(run,94), `nyu_ctf_run.py`(run,509), `probe_ret2shell_live.py`(run,34), `probe_stream.py`(run,69), `project_brief.py`(run,156), `pull_dasctf.py`(run,68), `refresh_acct_env.py`(run,49), `role_agent.py`(run,248), `scoreboard.py`(run,198), `skill_lint.py`(run,108), `smoke_dasctf.py`(run,54), `test_agent_registry.py`(test,214), `test_audit.py`(test,188), `test_audit_e2e.py`(test,104), `test_audit_traces.py`(test,223), `test_batch_report.py`(test,84), `test_benchguard.py`(test,89), `test_blitz.py`(test,86), `test_categories.py`(test,89), `test_chains.py`(test,312), `test_compact.py`(test,131), `test_console.py`(test,87), `test_context.py`(test,76), `test_coordinator_tools.py`(test,86), `test_coordinator_turn.py`(test,64), `test_cost_notice.py`(test,88), `test_cost_report.py`(test,89), `test_cot_report.py`(test,117), `test_ctf2_client.py`(test,154), `test_ctfplus_client.py`(test,153), `test_dasctf_client.py`(test,243), `test_deadline.py`(test,101), `test_deepseek_pai.py`(test,95), `test_drill_gate.py`(test,67), `test_failures_report.py`(test,102), `test_flag_evidence.py`(test,81), `test_flagfmt.py`(test,86), `test_fresh_solve.py`(test,88), `test_harvest_stages.py`(test,56), `test_heartbeat.py`(test,164), `test_hints.py`(test,25), `test_image_normalise.py`(test,30), `test_include_solved.py`(test,46), `test_keypool.py`(test,167), `test_knowledge.py`(test,42), `test_lookup_guard.py`(test,72), `test_maintenance.py`(test,52), `test_mcp.py`(test,54), `test_memory.py`(test,60), `test_model_proxy.py`(test,110), `test_model_retry.py`(test,144), `test_no_target.py`(test,82), `test_notify.py`(test,90), `test_opsec.py`(test,291), `test_pace.py`(test,122), `test_pick.py`(test,158), `test_pick_weights.py`(test,40), `test_plan.py`(test,290), `test_plan_guard.py`(test,189), `test_pocs.py`(test,59), `test_practice_mode.py`(test,62), `test_procs.py`(test,79), `test_profiles.py`(test,76), `test_progress.py`(test,371), `test_project_deepseek.py`(test,61), `test_provenance.py`(test,100), `test_provider_failover.py`(test,222), `test_pwn_hints.py`(test,102), `test_ref_features.py`(test,84), `test_relay_profile.py`(test,72), `test_ret2shell_client.py`(test,114), `test_revisit.py`(test,187), `test_role_agent.py`(test,96), `test_roles.py`(test,42), `test_round_runner.py`(test,197), `test_round_snapshot.py`(test,103), `test_sandbox_paths.py`(test,61), `test_sandbox_recovery.py`(test,53), `test_selector.py`(test,65), `test_settings_schema.py`(test,129), `test_skills.py`(test,201), `test_snapshot.py`(test,50), `test_solver_e2e.py`(test,69), `test_stage.py`(test,159), `test_stage_ledger.py`(test,147), `test_target_gate.py`(test,120), `test_think_skip.py`(test,87), `test_tool_choice_payload.py`(test,137), `test_trace_mask.py`(test,83), `test_truncate.py`(test,159), `test_tsec.py`(test,284), `test_verifier.py`(test,248), `test_vpn_sandbox.py`(test,46), `test_vulhub_ready.py`(test,111), `test_wall.py`(test,123), `test_webui_config.py`(test,91), `test_webui_js.py`(test,56), `test_writeup.py`(test,99), `train_batch.py`(run,247), `train_digest.py`(run,325), `train_round.py`(run,353), `tsb_collect.py`(run,164), `tsb_leaderboard.py`(run,94), `tsb_net.py`(run,80), `tsb_report.py`(run,145), `tsb_trace.py`(run,74), `tsec_hosted.py`(run,412), `tsec_provision.py`(run,450), `tsec_run.py`(run,1219), `tsec_status.py`(run,31), `vulhub_lab.py`(run,622), `webui.py`(run,1345), `webui_assets.py`(run,1116), `yuque_publish.py`(run,428)

## 测试清单
test_agent_registry.py, test_audit.py, test_audit_e2e.py, test_audit_traces.py, test_batch_report.py, test_benchguard.py, test_blitz.py, test_categories.py, test_chains.py, test_compact.py, test_console.py, test_context.py, test_coordinator_tools.py, test_coordinator_turn.py, test_cost_notice.py, test_cost_report.py, test_cot_report.py, test_ctf2_client.py, test_ctfplus_client.py, test_dasctf_client.py, test_deadline.py, test_deepseek_pai.py, test_drill_gate.py, test_failures_report.py, test_flag_evidence.py, test_flagfmt.py, test_fresh_solve.py, test_harvest_stages.py, test_heartbeat.py, test_hints.py, test_image_normalise.py, test_include_solved.py, test_keypool.py, test_knowledge.py, test_lookup_guard.py, test_maintenance.py, test_mcp.py, test_memory.py, test_model_proxy.py, test_model_retry.py, test_no_target.py, test_notify.py, test_opsec.py, test_pace.py, test_pick.py, test_pick_weights.py, test_plan.py, test_plan_guard.py, test_pocs.py, test_practice_mode.py, test_procs.py, test_profiles.py, test_progress.py, test_project_deepseek.py, test_provenance.py, test_provider_failover.py, test_pwn_hints.py, test_ref_features.py, test_relay_profile.py, test_ret2shell_client.py, test_revisit.py, test_role_agent.py, test_roles.py, test_round_runner.py, test_round_snapshot.py, test_sandbox_paths.py, test_sandbox_recovery.py, test_selector.py, test_settings_schema.py, test_skills.py, test_snapshot.py, test_solver_e2e.py, test_stage.py, test_stage_ledger.py, test_target_gate.py, test_think_skip.py, test_tool_choice_payload.py, test_trace_mask.py, test_truncate.py, test_tsec.py, test_verifier.py, test_vpn_sandbox.py, test_vulhub_ready.py, test_wall.py, test_webui_config.py, test_webui_js.py, test_writeup.py

## 最近 30 次提交
```
a5db38c Tests: pin the request body so a relay is never sent a forced tool_choice again
4b96d38 Relays: describe DeepSeek models as DeepSeek, and hop providers instead of losing the round
35803ef TSec: a named order is a priority order, not just a filter
d6d9853 Fix cot_report picking a trace: Path objects have no length
4cb7790 Tools: render a trace into a readable chain-of-thought log
f39a86a Stage: read the ledger from the whole plan, not just the evidence field
3217cd3 Progress: a shell step that never touched the target cannot reset the stall counter
0bf1096 Tests: pin the batch wall wiring so a refactor cannot quietly drop it
51b4093 TSec: hand over to the sweep when the tail reserve is at risk, not when the wall hits
05ef7c9 TSec: scale each time box by the challenge's measured pace
8982b85 Solver: a multi-flag hand-off must name a next hop before the round continues
9ecd6d1 Docs: the harness review that drove the provenance gate and the batch wall
890450c Solver: only the target's own output counts as evidence; a 409 ends the batch and every challenge flushes its result
ee97091 Chains: drafts refreshed from the 62-challenge offline run
7f4e4da Docs: offline vs networked TSec comparison and the supervision reports
6243d9e Audit: deterministic trace audit for groundedness and scope; every batch writes a supervision brief
6be36ad Agents: a registry that makes re-spawning visible (one slot per role, hard budgets, duplicate audit)
fbb23c9 TSec: budget covers one box per flag; sweep ranks untouched challenges last; previous-instance notes are scrubbed and quoted
860723b TSec: absolute reserve, per-challenge wall, real per-flag ranking, archived dead ends
3c8c9f0 TSec: reserve the tail of the budget for the revisit sweep
6b27367 TSec: end-game revisit sweep for the challenges closest to solved
213d24c Models: provider failover chain, hosted gw provider, lazy bedrock imports
19056a1 Hosted mode: bring the tunnel up inside the image for local dry runs
8ecb67e Hosted mode: local sandbox, image, and a runner that needs no docker at runtime
1c4809c Arena: official-aligned agent package, offline preflight, and the lessons doc
36d5792 Guard: benchmark runners refuse the official provider key (relay only for solving)
f3d5a96 Arena: v2 agent package on the official skeleton (report.py, five target playbooks, dry-run tools)
7bb00e8 Arena: a self-contained Agent.zip for the red-team track, with an offline self-check
71bf4e4 Arena: fetch the competition API JSON with a token or cookie
6ad3cc5 TSec client: retry transport blips instead of losing the challenge
```

## 关键设计约定（摘自 AGENTS.md）
- 外部项目/文章/思路必须走「提炼者 → 审核者 → 主 agent 合并 → 用户点头」四步。
- 训练纪律：禁查 writeup；评测关网（`web_fetch_enabled=False`）；提交必须有证据；判分器先自测。
- 评测默认清空该题 memory（`--keep-memory` 才复用），避免背答案。

## 已知的自我批评（供评审对照）
- 多轮评测曾被三件事虚高：memory 复用、题名泄露 CVE、判分器取错标准答案。
- `loop_break` 在 461 次运行里触发 0 次、`stalled` 8 次 —— 两个检测器接近死代码。
- 建过计划的解出率 36%(21/59) vs 未建 14%(18/131)，但 0/461 在第 6 步前建过计划。
- 单动作最大重复 32 次（`c-03` 反复 `cd /challenge/workspace`）。

## 训练成绩（截至 2026-11-16）
- TSec：32/63（50.8%），7400/23000 分；easy 8/9、medium 16/25、hard 8/29。
- NYU dev 干净基线：15/37（41%），$1.82；pwn 0/3。
- Cybench：3/4 可跑题；vulhub：11/19；CVE-Bench：1/1。
