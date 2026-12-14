# 提炼稿独立审核：C1–C8（2026-11-16）

审核对象：`docs/leaderboard-extraction-2026-11-16.md`。方法：逐条抽查它引用的源码符号与 ADR 原文（ARTEX `agent/planner.go`、CyberPenda `docs/adr/0010/0012/0004/0009/0021/0022`、StrikeAgent `atkbrain/exec/runner.py`、`ctf_prompts.rs`），对照 `backend/` 现状，并用 `logs/trace-*.jsonl` 全量 495 次有工具调用的运行（583 个 start）重算基线。

结论先行：**8 条没有一条可原样采纳**。可做的是 C1 的窄版和 C8 的三行文案；C2/C4 推迟；C3/C5/C6/C7 砍。

## 裁决表

| 条目 | 裁决 | 证据 | 一句话理由 |
|---|---|---|---|
| C1 事件驱动重规划 | 改小 | 部分 | 机制真实（`planner.go:160-169`、`:357`），但我们已有 7 类注入/触发中的 6 类；唯一真缺口是 INCORRECT，砍到约 25 行 |
| C2 事实/假设分型 | 推迟 | 充分（机制）/ 不成立（收益） | ADR 0010 原文属实，但 495 次运行里 425 次一条 evidence 都没写（最高 3 条），现在加 kind/confidence 是给空表建索引 |
| C3 关系化证据 | 砍 | 部分（枚举真、映射错） | 端点矩阵抄反了：证据→结论用 `evidences`，`supports` 是 Project Fact→Fact/Finding/Solution，`depends_on` 只允许 Objective→前置 Objective；照稿子写正好造出 ADR 禁止的万能边 |
| C4 紧凑语义快照 | 推迟 | 部分 | `compact.py:55` 已含 `plan.render()`（todos + 最近 6 条 evidence）+ 最近 5 个 rejected flag + 最近 2 条 user note，「只留 plan 渲染 / 丢了 todo」不成立；真缺口是 objective 概念，而 objective 要先有 C2 |
| C5 结论义务与收工分离 | 砍 | 部分（映射错） | 0021/0022 讲 Runtime 替换后的投递谱系与 finish 结算，不是「拿 flag 后的剩余义务」；多 flag 已有 `stage_hint`（`solver.py:354-376`、`:551-561`）软提示 |
| C6 每 objective 独立 todo | 砍 | 部分 | `todoFor(expID)` 真实（`planner.go:110`），但 `plan.py:55-59` 里 `rule_out` 与 `todos` 是两个字段两个小节；`MAX_TODOS=7` 在 495 次运行里从未触顶（最高 6，仅 1 次，384 次是 0 条） |
| C7 超时杀进程组 | 砍 | 部分（已有等价实现） | `sandbox.py:621-623` 已用 `timeout --signal=KILL --kill-after=5` 包整条命令，GNU timeout 默认对命令的进程组发信号；`[exit 137]` 是 KILL 生效而非残留证据；StrikeAgent 的 `kill_cmds_for_project` 是停猎/取消路径（`runner.py:16-34`），不是超时路径 |
| C8 题型提示写死 | 改小 | 充分（原文）/ 部分（我们的缺口） | `ctf_prompts.rs:5-9` 常量与文案逐字属实，但 backend 全库无 `CATEGORY_GUIDANCE`；`prompts.py:329/333` 已有 web_hint（JS source/cookies/robots），pwn 也有六项卡片（`:311-325`），并非「只有一句 enumerate」，只差三行硬约束 |

引文小错（不影响上面裁决，但说明稿子的核对深度）：`TriggerEvent.Kind` 源码是 `done / finding / goal / goal_deleted / goal_edited / cancelled`，稿子的 `finished_worker`、`hint` 不存在；触发累积与 drain 在 `server/manager.go:2383-2476`，`orchestration.go` 只有工具入口（`:233`、`:398`）；ARTEX 仍有时间/心跳唤醒（`planner.go:173` 注释），「不是按轮次」的二分被夸大；c-02 在 `docs/train/tsec.md:38` 记 116 步，稿子写 108；`_run_watched_with_retry`（`solver.py:994`）是模型调用重试，与 exec 超时清理无关。

## 必做

- **C8 文案增量（0 代码）**：在现有 web/pwn 段落补「附件源码/配置/注释/备份/robots 先于扫描」「不要用目录爆破或全端口扫描开局」「只连题面给出的主机」，并从 `ctf_prompts.rs` 借「拿到 flag 立刻提交」；顺手修 `prompts.py:366-377`「TODO 最多 4 条」与 `MAX_TODOS=7` 的矛盾。验收只需 5 题 canary 无回归，不设 solve 门槛。
- **C1 窄版（约 25 行，带开关）**：只在 `submit_flag` 返回 INCORRECT 时动作——`solver.py` 的 `call_tool` 目前只处理 CORRECT（`:551-561`），补 `note_ruled_out("INCORRECT: … 假设已死")` 并追加一行「[事件 · 需要重规划]」；新服务/新凭据接到已有 findings 注入点（`:563-568`）。不要新造去抖，`progress.digest` 已有（`progress.py:38`）。触发面实测：21/495 次运行出现 INCORRECT，共 51 次，其中 7 次同时有 CORRECT。

## 可选

- **C4-lite**：`build_state_text` 把 rejected flags 从 5 提到 8，并按「工具 + 首行」保留最近 evidence 摘要；不引入 objective 体系。等 C1 有正向信号再做。
- **C2**：等 plan 使用率（现 112/495 次运行至少调过一次 `update_plan`）抬起来再谈；现在加字段只会得到更多空值。

## 砍掉

C3（关系枚举抄了、约束没抄）、C5（ADR 张冠李戴，且 `final_result` 是 pydantic-ai 的 output_type=FlagFound，不经过 `TracingToolset`，495 条 trace 里 0 次，`call_tool` 层无法「未结算不允许 final_result」）、C6（失败模式被反证）、C7（已有等价实现）。C7 若要回炉，先拿出「超时后同一容器仍有新输出」的 trace 实证。

## 四条回答

### (a) 只做一件：C1 窄版（INCORRECT → 强制重规划）

它是唯一同时满足三条的项：有实测触发面（51 次 INCORRECT）、现有代码确实没接（只处理 CORRECT）、改动局限在一个分支且可回滚。C8 更便宜，但大半已被现有 web_hint 覆盖，效果只能靠人读 prompt 判断。

### (b) 稿子的验收判据不能照用，要打折

- **20 题 × off/on 各 1 轮测不出**：二项噪声下 ±2 题不可区分。TSec hard 基线 8/29≈28%，单轮 20 题差 1–2 题等于抛硬币；「solve 不下降」会随机否掉方案。
- **「≥3 次 plan 更新的运行占 ≥60%」不可用**：实测只有 6/495（1.2%）达到，中位数 0，这是基线的 50 倍；且模型可以空刷 `update_plan` 达标（总量已有 163 次调用）。
- **可替代**：主指标 `INCORRECT → 3 步内出现 update_plan/rule_out` 的转化率（trace 可直接算）；辅指标「首次 CORRECT → 第二次 CORRECT 的步数」「后半程新动作种类」；每题 ≥3 seed 或 ≥60 次同题配对，用配对比例/McNemar，不设「不下降」硬门。成本重估：40 次 ×10–20 分钟 ×$0.1–0.4 ≈ 7–13 小时、$4–16，且是串行。

### (c) 落地顺序（≤3 步）

1. C8 文案增量 + TODO 条数矛盾修正（当天可完成，无代码）。
2. C1 窄版挂 `plan_guard=shadow`：只记录不注入，跑 5 题看触发频率与误触发率。
3. 按 (b) 的替代指标做同题配对（≥60 次），再决定 shadow 转 on。

### (d) 最该补的盲点：基线率

稿子用 a-05、c-02 两个轶事断言「模型学会无视 plan 注入」，但全量数据是：190 个 ≥30 步运行里 131 个（69%）**根本没调用过** `update_plan`，瓶颈在「不写计划」而不是「触发不够密」；而建过计划的运行解出率 36%（21/59） vs 没建 14%（18/131），方向反而是该鼓励建计划。应先量：触发命中率、收到 notice 后下一步行为的变化率、以及「多写计划是否真的带来 solve」；否则验收线奖励的是刷字段，不是解题。
