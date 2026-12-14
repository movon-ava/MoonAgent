# 任务：为「子 agent 生命周期与角色复用」设计一套可执行的制度与工具

你是一名流程与工具设计审核者。下面是真实事故，请给出一份能落地的方案（不是口号）。

## 事故事实（全部可核实）
- 我们在一个 DSH（DeepSeek Harness）会话里，两天内开了 **10 个子 agent**，全是 depth=1 的直接子 agent：
  - 调研：`Survey open-source pentest agents`（1.8M tok）、`Survey AI-security benchmarks`（0.8M tok）
  - 监督：`Supervise CoT recording pipeline`（14.3M）、`Audit runs for cheating`（11.8M）
  - 提炼：`提炼 skills 方案`（15.6M）、`提炼 pwn harness 方案`（3.0M）
  - 审核：`审核 skills 方案可行性`（3.8M）、`审核 pwn harness 方案`（8.6M）、`Review extraction doc`（1.2M）、`Review revisit-sweep design`（1.6M）
- 合计约 **6200 万 tokens**。审核角色重复 4 个、提炼 2 个、调研 2 个。
- 仓库里 `AGENTS.md` §1.1 已经写了「角色常驻，新项目优先 `send_message` 给现有提炼者/审核者」，但主 agent 仍然每个新话题新开一对。
- 根因（主 agent 自述）：DSH 子 agent 完成任务后状态变 `inactive`，主 agent 误以为「不能再用」，于是新建；实际 `inactive` 的子 agent 仍可用 `send_message` 唤醒续做（同一上下文）。
- 现在 `AGENTS.md` 新增了 §1.2「常驻角色名册」，写死 4 个 id（提炼/审核/调研/监督），并规定「同一时刻活跃子 agent ≤ 2」。但这只是文档约束，**没有强制机制**，靠自觉。

## 你需要在方案里回答的问题
1. **角色名册怎么设计才不会被绕开**：固定 4 个角色够吗？「审核」和「监督」是否需要分开？同一角色同时承担多个项目时，上下文会不会串味（一个项目结论污染另一个）？给出你的角色划分与隔离策略。
2. **复用协议**：`send_message` 续做时，交接消息必须包含哪些字段（任务、验收判据、上下文增量、是否允许遗忘旧项目）？如何避免「续用旧 agent 但它已经被上一个项目带偏」？给出可判定的切换条件（例如上下文使用率、项目相关度、结论冲突检测）。
3. **强制机制**：在没有框架级 hook 的前提下，怎么让主 agent 真的遵守？可选手段：仓库级脚本（读写一个 `logs/agents.json` 台账 + 启动前检查）、`AGENTS.md` 里的检查清单、每次开新 agent 必须先在台账里登记并说明理由、事后审计脚本。请选一套**最小可行**的，并说明它怎么在「主 agent 想偷懒时」仍然生效。
4. **成本护栏**：给出具体的预算阈值（单个子 agent 的 token 上限、单日总上限、超限时的动作），以及如何在事后发现「同一职责开了多个 agent」——给一个可自动运行的重叠检测规则。
5. **验收测试**：给出 3–5 条可执行的检查（脚本级断言优先），证明这套制度落地了，而不是又写一段文档。

## 约束
- 不要建议修改 DSH 框架本身（我们无法改宿主程序）。
- 方案必须能在 `F:\ctf_agent` 仓库里用 Python 标准库实现，不引入新依赖。
- 输出中文，结构清晰，不要超过 1200 字；先给「结论摘要」再给细节。
- 你可以读取 `F:\ctf_agent\AGENTS.md` 与 `F:\ctf_agent\docs\SESSION-HANDOFF.md` 了解现有约定（但不要试图读整个仓库）。
