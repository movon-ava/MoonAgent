# 榜单三个开源项目的机制提炼（2026-11-16）

来源（已 clone 到 `F:\dsh\ctf\leaderboard-repos\`）：

| 仓库 | 是什么 | 榜单成绩 |
|---|---|---|
| `Yean-Sec/StrikeAgent_AtkBrain-Flash` | Python + Rust，攻击图驱动，TSecBench v1 第 1 | 97.89 |
| `RUOJI6/ARTEX`（`RuoJi6/ARTEX`） | Go + React，多任务编排 + Planner，百度 Agent+ 冠军 | 榜单 74.8 档 |
| `n1majne3/CyberPenda` | Go，Blackboard v2 语义黑板 + Runtime | v1 前 10，78.6 |

> 说明：本文件由主 agent 直接读源码整理（提炼 role agent 走中转模型太慢，跑了 40 分钟无产出后被叫停）。
> 每条都带证据；没有证据的一律不写。「评审」由独立审核 agent 另出一份，然后合并。

---

## 最该抄的 3 条

1. **事件驱动重规划**（ARTEX `agent/planner.go`：`type TriggerEvent`、`func (p *Planner) Plan(ctx, taskID, as, ts, goal, triggers []TriggerEvent, emit) (met bool, reason string, err error)`）——plan 不是按轮次重写，而是**被具体事件触发**重写：某个 worker 打完了、加了 hint、目标被改了、意图被取消。
2. **事实与假设分型**（CyberPenda `docs/adr/0010-remove-observation-and-hypothesis-record-types.md`）——不把 Observation/Hypothesis 当持久记录类型；可复用结论一律是 **Project Fact（tentative / confirmed）**，待查问题是 **Exploration Objective**。
3. **关系化证据**（CyberPenda `docs/adr/0012-use-eleven-blackboard-relationship-types.md`）——十一种关系 `about / part_of / tests / produced / evidences / supports / contradicts / derived_from / depends_on / satisfies / supersedes`，其中只有 `supports / contradicts / depends_on` 允许带一句理由。

---

## 候选（按可落地性排序）

### C1 事件驱动重规划（程序型）

- **机制**：`Planner.Plan` 收 `triggers []TriggerEvent`；`TriggerEvent.Kind` 取 `finished_worker / finding / hint / goal / goal_edited / cancelled`，结构体里带 `IntentID / Detail / Summary / Goals / OldGoal / NewGoal / Hints`（`ARTEX/agent/planner.go`）。`renderTriggers` 把「这轮为什么重跑」写成正文喂给 planner，而不是让它自己猜。
- **证据**：`ARTEX/agent/planner.go`（`type TriggerEvent` 与 `Plan(...)` 签名）；`server/orchestration.go` 的 `toolSpawnTask / toolPauseTask / toolAddHint / toolGetTaskGraph` 是这些事件的产生方。
- **对应我们的失败模式**：长题 60+ 步时假设不切换（实测 `c-02` 108 步只有 27 种动作、`a-05` 8 次运行里 5 次没写过计划）。我们的 `plan_injected` 是**每 5 步**时间驱动，池子里没新证据也照发，模型学会无视它。
- **最小改动**：`backend/agents/solver.py` 的 `TracingToolset.call_tool` 里加事件计数：`submit_flag → CORRECT/INCORRECT`、`bash → 出现新服务/新凭据/新报错类型`、`check_findings → 有兄弟 finding`、`stall notice → 触发`，任一发生才在结果后追加一行「[事件 · 需要重规划] …」并要求 `update_plan`。
- **成本/风险**：约 80 行 + 测试；风险是误触发太多，用现有 `progress.digest` 去抖即可。

### C2 事实/假设分型（程序型，改数据结构）

- **机制**：可复用正面/负面结论 = Project Fact，带 `tentative | confirmed` 置信度；一次性原始结果只留在 Task Event/日志/Evidence；待查问题 = Exploration Objective（`docs/adr/0010-...md`）。
- **证据**：同上 ADR 原文；配套 `0012` 的关系矩阵。
- **对应我们的失败模式**：`plan.HYPOTHESIS` 与 `plan.EVIDENCE` 都是自由文本，模型常把「猜测」和「已验证」混着写，证据门只能查「字符串是否在输出里出现过」，查不出「这条证据支撑的是哪个假设」。
- **最小改动**：`backend/plan.py` 的 evidence 项改成 `{text, kind: fact|guess, confidence: tentative|confirmed, supports: hypothesis_id|none}`；`render()` 里把 confirmed/tentative 分开列。
- **成本/风险**：约 120 行（含渲染与解析兼容）；风险是模型嫌麻烦不填，需要 `update_plan` 的 schema 强制。

### C3 关系化证据（程序型，可只做 3 种关系）

- **机制**：十一种关系有**闭合端点矩阵**，不支持的类型组合直接拒绝，避免退化成「万能图边」（`0012`）。
- **证据**：`0012` 原文的枚举与端点矩阵规则。
- **对应失败模式**：多 flag / 多主机题里「哪条证据属于哪一跳」丢失，`b-02` 只拿 1/6 就是这个症状。
- **最小改动**：只在 plan 内部建 `evidence --supports/contradicts--> hypothesis`、`todo --depends_on--> todo` 三种，不进数据库。
- **成本/风险**：40 行；风险是与 C2 重复，应该一起做。

### C4 续跑只带紧凑语义快照（程序型）

- **机制**：Runtime Continuation 只拿「Task Goal + Scope + Working Snapshot + open Attempt checkpoints + 未消费的 steering + 清单」，明确删掉 Task Summary 之类重复物；快照是**拓扑完整**的视图而不是存储的完整 dump（`0004-use-compact-semantic-runtime-blackboard-snapshots.md`、`0009-resume-from-blackboard-state-not-task-summaries.md`）。
- **证据**：两篇 ADR 原文。
- **对应失败模式**：我们的 `compact_messages`（`backend/compact.py`）重建时丢了 todo 历史与证据谱系，只留 plan 渲染。
- **最小改动**：`backend/compact.py:build_state_text` 增加「开放 objective 列表 + 每条 objective 的一跳依赖」。
- **成本/风险**：20 行；几乎无风险。

### C5 结论义务与收工判定分离（程序型）

- **机制**：Blackboard 的「结论义务」（conclusion obligation）与「派发」（dispatch）分离，收工要等 work turn 结算（`0021-separate-blackboard-conclusion-obligations-from-dispatches.md`、`0022-defer-blackboard-finish-until-work-turn-settlement.md`）。
- **证据**：两篇 ADR 标题与摘要。
- **对应失败模式**：多 flag 题拿第一个 flag 就收工（TSec `b-02` 1/6、`e3-04` 39 步但只报一个）。
- **最小改动**：`backend/tools/plan_tool.py` 增加 `note_obligation(text)`；`solver.py` 在 `submit_flag` 判 CORRECT 且 `flag_count > 1` 时把剩余义务列进注入文本，未结算不允许 `final_result`。
- **成本/风险**：60 行；风险是强拦会导致空转，建议只做提示不做硬拦（与 `flag.py` 的既有哲学一致）。

### C6 每个 objective 独立 todo 表（程序型）

- **机制**：`Planner.todoFor(expID int64) *actool.TodoStore`——todo 按 experiment 分表，而不是全局一个列表（`ARTEX/agent/planner.go`）。
- **对应失败模式**：我们的 `MAX_TODOS=7` 在多目标题里被挤爆，`rule_out` 与 todo 混在一起。
- **最小改动**：`backend/plan.py` 的 todos 支持 `#tag` 前缀分组，渲染时按 tag 分段。
- **成本/风险**：30 行；收益中等，排在 C1/C2 之后。

### C7 超时要杀进程组（事实型，工程细节）

- **机制**：`StrikeAgent/backend/atkbrain/exec/runner.py:kill_cmds_for_project()` 用 `os.killpg(pid, SIGKILL)`——注释写明「取消 await 会漏」。
- **对应失败模式**：我们 `_run_watched_with_retry` / sandbox exec 超时后，容器里仍留着挂住的 curl/nc（TSec `ish` 的 `[exit 137]`、vulhub 里残留容器）。
- **最小改动**：`backend/sandbox.py:exec` 超时分支先 `kill -9 -<pgid>` 再返回。
- **成本/风险**：15 行；纯收益。

### C8 题型提示里写死「禁止开局爆破」（事实型，可直接抄文案）

- **机制**：`StrikeAgent_AtkBrain-Flash/rust/atkbrain-core/src/ctf_prompts.rs` 的 `WEB` 常量：「先读附加信息和 workspace/challenge/ 里的源码、配置、注释、备份、robots」「不要用目录爆破或全端口扫描开局」「附件里的源码优先于扫描」「拿到 flag 立刻 report_flag」；PWN/MISC/CRYPTO 同理，都写了「只连题面给的主机」。
- **对应失败模式**：我们 `c-03`（Dify）反复全量目录扫描、`f2-01` 超时；`CATEGORY_GUIDANCE` 目前只有一句「enumerate」。
- **最小改动**：`backend/prompts.py` 的分类段按上面对齐（每类 3–4 句，中文）。
- **成本/风险**：0 行代码，只改文案；风险是与既有 guidance 冲突，需要去重。

---

## 不要抄的

| 看起来厉害 | 为什么不抄 |
|---|---|
| Blackboard v2 全套（Go 93 KB 的 `session_blackboard.go`、版本化语义状态、图存储、拓扑完整快照、迁移工具） | 我们是单进程 Python solver，一个 `Plan` dataclass 就够；引入图存储等于重写运行时，ROI 为负。 |
| 多 Runtime / 子 agent 分页会话（`0036-page-subagent-conversations-independently.md`） | 我们的实测结论是「同题并联同类 agent 负收益」（siraloP 3 lane 共享预算 18 turns 未解）；要并行先要有预算隔离。 |
| hosted image / FGS / 审批与 steering 协议（`0026`、`0035`、`0023`） | 那是产品化平台的形态，与解题能力无关。 |
| StrikeAgent 的攻击图 Rust 核心（`atkbrain-core/src/graph.rs` 279 KB） | 用来做「跨主机攻击链编排」，我们的题 90% 是单主机；等有 L2 链式靶场再说。 |
| ARTEX 的 MCP server 与工具市场（`server/mcp_server_tools.go`） | 我们的工具集已经覆盖；MCP 解决的是接第三方工具，不是能力短板。 |

---

## 若只能做一件

**C1（事件驱动重规划）**。它直接对着我们最大的失败模式（长题不换假设），改动只在 `solver.py` 的 `call_tool`，可回滚（加开关），且能复用已有的 `progress` 去抖与 `plan` 渲染。

验收判据（可测）：

- 取 20 个 60+ 步的 TSec / NYU 未解题，开关 off/on 各跑 1 轮；
- 指标：`plan_updates_per_run`（应从 <1 升到 ≥3）、`distinct_actions_after_midpoint`（后半程动作种类）、solve 数；
- 通过线：**plan 更新次数 ≥3 的运行占比 ≥60%，且 solve 数不下降**；solve 数上升 ≥2 题算显著。
