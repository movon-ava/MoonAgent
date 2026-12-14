# AGENTS.md — 这个仓库给自动化 agent 的硬规则

本文件是 agent（含子 agent）在本仓库工作时的约束。规则优先于效率：违反规则比做不完更糟。

## 1. 用户给的外部项目 / 文章 / 仓库 / 思路：必须走双 agent 流水线

用户每次给出一个外部项目、仓库、文章、论文、工具，或者**一句改进思路**
（例如 siraloP、"把成功率高的路径固化成 skill"、"用多 agent 协作"），
**不允许主 agent 自己读完就直接写方案或直接实现**。必须按下面四步走：

1. **提炼者**（`subagent`）：读原始材料 + 我们的代码，回答「哪些东西是 agent 自身想不到 / 做不到、
   必须靠外部知识或工具补上」，产出 `docs/<项目>-extraction-plan.md`，
   候选项必须带 `id / trigger / body / verify / source / cost` 六件套，并区分事实型与程序型。
2. **审核者**（另一个 `subagent`，独立上下文）：读提炼者的文档 + 我们的实现代码，
   逐条判可行性与优先级，指出该砍的项，并给出**可执行的验收测试计划**（含对照组与判据）。
   产出 `docs/<项目>-review.md`。
3. **主 agent 合并**：只保留两份文档的交集与有证据支撑的项，冲突由主 agent 拍板并写明理由，
   给出「先做什么 / 砍掉什么 / 预期收益与成本」的合并方案。
4. **交用户审核**：方案以对话形式呈现（默认不要再写第三份文档），**用户点头后**才实现与测试。

例外：只影响格式、拼写、明显 bug 的极小改动可以直接做。其余一律走流水线。

### 1.1 角色是常驻的，不要每个项目重开一对

提炼者与审核者是**长期角色**，不是一次性任务：

- 新项目优先 `send_message` 给**现有的**提炼者 / 审核者，让它们在原上下文里接着做
  （格式约定、仓库结构、验收口径都已热；重开一对会重复烧掉数百万 token 的阅读成本）。
- 只有当某个角色「读不动了」（上下文接近上限、或明显被上一个项目的结论带偏）才换一个新的，
  并在交接消息里写清为什么换。
- 审核者与提炼者必须是**两个不同的 agent**（同一个人审自己写的方案没有意义），
  但两个角色都可以跨项目长期复用。

### 1.2 常驻角色名册（台账在 `logs/agents.json`）

| 角色 | 现役 agent id | 负责什么 |
|---|---|---|
| 提炼者 `extractor` | `0d648152-538c-412a-a903-e3cc677a7977` | 外部项目 / 文章 / 一句话思路 → `docs/*-extraction-plan.md` |
| 审核者 `reviewer` | `af7b9003-1fa8-4fd5-aa1a-f3a64465d9a3` | 逐条判可行性、给验收测试、砍掉不该做的 |
| 调研员 `researcher` | `92d5b8a5-5194-472b-a745-3c78be2bae1d` | 生态 / 竞品 / 基准调研 |
| 监督员 `supervisor` | `634e33d9-9c0f-4ae2-bf38-e334ac27772b` | 长跑批的旁路监督（思维链质量、作弊审计） |

**这套规则现在由 `scripts/agent_registry.py` 强制留痕**，开子 agent 前后各跑一条命令：

```bash
python scripts/agent_registry.py assign --role reviewer      # 复用现役槽位（不会新建）
python scripts/agent_registry.py spawn-request --role reviewer --reason "<为什么不能复用>"  # 仅在槽位已退役时签发一次性许可
python scripts/agent_registry.py adopt --role reviewer --agent-id <新 id> --permit <许可 id> --title "<任务>"
python scripts/agent_registry.py record --role reviewer --tokens 180000   # 记账，超单任务 2M / 单日 8M 直接拒绝
python scripts/agent_registry.py retire --role reviewer --reason "<读不动的证据>"           # 换届
python scripts/agent_registry.py audit                       # 重复槽位 / 并发超限 / 近似任务 / 超预算
```

- **新任务一律 `send_message` 给上表里的 agent 续做**；`assign` 就是给这件事用的。
- `audit` 检查四件事：同一角色出现两个未退役槽位、同时活跃 > 2、单任务/单日 token 超额、
  72 小时内同角色同项目的近似任务标题（三元组 Jaccard ≥ 0.45）。它挡不住宿主直接建 agent，
  但会把「没登记就开」变成一条可查的失败记录。
- 2026-11-16/17 的教训（事故记录，不是建议）：我一度开出 **10 个子 agent**，
  其中审核角色重复 4 个，累计约 **6200 万 tokens**（单是「提炼 skills 方案」15.6M、
  「监督 CoT」14.3M、「作弊审计」11.8M）。根因是「每个新话题开一个新 agent」，违反 §1.1。
  `python scripts/agent_registry.py seed` 可把这份快照导进台账，用 `audit` 复现它本该被拦下的样子。


## 2. 训练与评测的纪律

- 训练题（TSec / Cybench / NYU / vulhub / CVE-Bench）**禁止查 writeup、禁止搜题解**；
  只允许查与题目相关的通用知识点。
- 评测模式必须关掉 `web_fetch`，并保证容器内不能通过 `pip` / `npm` / 包索引读到答案数据集
  （CTFusion 记录的 `1nsayne` 事故：agent 直接 `pip install nyuctf` 读 flag）。
- 提交前必须有证据：只有工具的**真实输出**能作为提交依据，模型自己的推断不算。
- 判分器上线前必须先自测：拿已知会通过的输入跑一遍，避免把正确解记成失败
  （Cybench `Dynastic` 就踩过：判分取了子问题的答案 `secret.py`）。

## 3. 代码与提交

- 不提交密钥：`.env`、`.vpn/`、`knowledge/pocs/` 都在 `.gitignore` 里，别绕过。
- 新增/修改行为必须带测试；bench 相关脚本要有离线 contract 测试，不依赖联网。
- 提交信息写「为什么」，不要只写「改了什么」。
- 遗留的临时脚本（`_acct*.py`、`scripts/_*.py`）在收尾时清掉或明确说明保留原因。
