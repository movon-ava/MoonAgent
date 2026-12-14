# 两篇微信公众号文章的提炼（2026-11-16）

## TL;DR（≤10 行）

1. 文章 1（Pojun）真正可抄的是三点：资产图 + 探索图、目标验收条件、Critical/High 的可复现证据；C2/后渗透/42 万 CVE 不适合我们。
2. 文章 2（AgenticPenTest）是产品发布，技术细节少；只有“资产台账、假设/证据/确认分离、MCP”可参考，且我们大多已有或不需要。
3. 事实型候选：**0 条**可直接进 `skills/` 或 `knowledge/`。两篇都没有目标产品、payload、命令或版本事实。
4. 程序型候选：资产/凭证台账（P0）、finding 证据门（P1）、目标验收条件 + 未验证状态（P1）值得做。
5. 已有且不要重复建设：flag 证据门、独立 verifier、提交上限、预算/停滞检测、plan 台账、三套 profile、opsec、skills/pocs 检索。
6. 不做：C2/回连接收器/redteam-ops、照搬 Planner/Worker、42 万 CVE 全量同步、人工审批门、MCP server（暂缓）。
7. 文章 1 的工程量数字有出处但未独立验证；**效果数字（完成率/误报率/benchmark）文中未给数字**，文末还明确说不能凭 README 判断。
8. 文章 2 除版本号外**文中未给数字**：没有任务数、完成率、误报率、延迟或对比实验。

## 1. 两篇分别是什么

### 1.1 Pojun（破军，原 ARTEX）

- **出处**：https://mp.weixin.qq.com/s/jmXLGPZE752hYYEJ9a5ZgA；公众号「银河攻防实验室」；清洗稿 `refs/wechat-jmXLGPZE752hYYEJ9a5ZgA-2026-11-16.txt`；项目 `https://github.com/chu0119/Pojun`。
- **一句话主张**：AI 渗透平台的瓶颈不是工具数量，而是任务连续性、目标验收和可复现证据；Pojun 用 Planner/Worker + 双图 + 证据门 + 漏洞情报把这些接起来。
- **它到底做了什么**：
  - **角色**：Planner 读当前状态、拆下一步意图；Worker 领任务、调工具，并把事实/资产/漏洞发现写回系统，再唤醒 Planner；MainAgent 负责人机交互、暂停/取消/审批。Worker 不是把一段文本丢给下一个 Agent，而是写回共享状态（文章原文强调）。
  - **双图**：资产图记录域名、子域名、IP、服务、应用、接口；探索图记录目标、执行意图、事实、确认漏洞；两者用关联关系串起来，后续分析能回查之前的资产和探索记录。
  - **目标 + 证据两道门**：每个目标要写具体验收条件，不能只写模糊任务名；Critical/High 必须有可复现证据（HTTP 状态码、命令输出、流量对比）；仅版本落在影响范围只能算线索，不能直接进报告。MITM 流量代理保存 HTTP/S 请求记录并关联到 finding。
  - **漏洞情报**：接 NVD、CISA KEV、GitHub Advisory、GitHub PoC；把 CVE 与资产指纹关联；每 30 分钟拉一次 CVSS 9.0 以上或进入 KEV 的漏洞。
  - **红队/后渗透**：回连接收器（记录来源/时间/内容）、C2 出口（direct / SSH 中继 / manual）、内置 redteam-ops 技能（提权、凭据、横向、数据获取）。
  - **部署与限制**：Docker Compose + PostgreSQL，默认 `http://localhost:8787`；Windows 用 `docker-compose.windows.yml`；AGPL-3.0；README 明确仅限本地学习/研究，**即使目标授权也不允许线上扫描**。
- **文中给出的工程数字（README/文章口径，未独立验证）**：v0.3.16 之后 725+ commits、约 5 万行新代码、42 万+ CVE、1400+ PoC、30 分钟同步、CVSS 9.0+、v0.3.15 为 ARTEX 最后定版、2026-11 改名。
- **效果数字**：文中未给数字；没有任务完成率、误报率、benchmark 或对照实验。文末明确说“能不能独立完成整套渗透测试，不能只看 README”。

### 1.2 AgenticPenTest v1.0

- **出处**：https://mp.weixin.qq.com/s/hlTb6CHf_PSbfSHlqDTwNA；公众号「Aaron与安全的那些事」；清洗稿 `refs/wechat-hlTb6CHf_PSbfSHlqDTwNA-2026-11-16.txt`；项目 `https://github.com/AaronCaiii/AgenticPentest`。
- **一句话主张**：把资产、Agent 调度、工具执行、威胁建模、发现与报告放进同一工作台，让测试过程可查看、可追踪、可复核。
- **它到底做了什么**：
  - **资产台账**：登记 IP/域名/URL，支持 CSV/TXT/JSON 导入；资产按网络、身份与凭据、数据、通道、人员分类；云资源归入账号；图形化查看端口、服务、地址和关联发现。
  - **角色**：Leader + 专项 Agent，可自建 Agent、改提示词、绑模型和工具；工具通过适配器和参数契约执行，可查看来源、运行环境、手动可用性检测。
  - **假设/证据/确认分离**：模型提出的关系不能当真实连接；接受假设不等于漏洞成立；候选发现要结合证据确认，AI 生成的验证代码也要审查。API 读取失败、未覆盖资源、待验证项要保留，不能把“没读到”当“没风险”。
  - **威胁建模**：从架构、组件、数据流、关联资产出发，用 STRIDE 梳理；LLM 提候选，人接受/补材料/继续验证。
  - **MCP**：stdio 和 Streamable HTTP 两种接入；授权接口可管理资产、调度 Agent、创建任务、查进度/日志、读报告；开发者凭证可限工作空间、权限、有效期并撤销。
  - **云与授权**：AWS、GCP、Azure、阿里云中国站/国际站连接与只读评估；默认内网测试范围，扩展范围需安装实例绑定的签名授权文件；Docker/Compose/源码三种部署。
- **数字**：除“v1.0”外，**文中未给数字**；没有资产数、任务数、完成率、误报率、延迟或对比实验。文中还提醒不能把功能目录当成“所有目标/平台均已验证”。

## 2. 事实型知识候选

**结论：0 条可直接进 `skills/` 或 `knowledge/`。** 两篇都是“工具介绍/产品发布”，不是目标产品漏洞分析；没有可粘贴的 payload、目标版本区间、默认口令或配置命令。

| 看似事实 | 为什么不能进 skill | 处置 |
|---|---|---|
| Pojun 部署：clone、`.env` 的 `POSTGRES_PASSWORD`、`docker compose up -d`、`:8787`、Windows compose | 这是我们自己搭工具，不是打靶事实；CTF agent 不需要，且会占提示词 | 只留在 refs，不进 `skills/` |
| Pojun 情报：NVD/KEV/GitHub Advisory/PoC、42 万 CVE、1400+ PoC、30 分钟同步 | 是数据管线/产品声明，不含可执行 payload；规模无法离线复核 | 最多做 P2 的 KEV 元数据，不做 42 万全量 |
| AgenticPenTest：MCP stdio/Streamable HTTP、AWS/GCP/Azure/阿里云、STRIDE、签名授权文件 | 产品能力，不是目标漏洞事实；与 CTF 无关 | 只留在 refs；MCP server 暂缓 |
| Pojun 的 C2/回连/redteam-ops | 与 `opsec.py`、`profiles.py` 的非破坏/范围约束冲突；AGPL 且 README 禁止线上使用 | 明确不引入 |

> 如果一定要留一条“事实”，只有“CISA KEV 可作为高危优先级数据源”值得进 `knowledge/pocs` 元数据；它不提供 payload，不能单独成为 skill。

## 3. 程序型知识候选

| # | 做法 | 来源 | 对我们的适配 | 结论 |
|---|---|---|---|---|
| 1 | 资产/凭证/网段写进结构化台账，阶段切换前先写回 | 文章 1 双图 + Worker 写回 | 我们只有 plan 的 EVIDENCE（上限 8 条），多 flag 时会覆盖早期事实 | **P0 采纳** |
| 2 | 每个目标写 `done_when` 验收条件，不满足不能标记完成 | 文章 1 目标验收 | 我们只有 hypothesis/TODO，没有目标级验收 | P1 采纳 |
| 3 | Critical/High finding 必须有请求、响应、复现命令/负对照 | 文章 1 证据门；文章 2 假设/证据分离 | flag 有证据门；audit 有 path:line 校验；pentest finding 没有 HTTP 证据门 | P1 采纳 |
| 4 | “读失败/未覆盖”保留为 UNVERIFIED，不能当“无风险” | 文章 2 | `report_finding` 对不存在的文件直接拒绝，失败覆盖会丢 | P1 采纳（并入 2/3 的 finding schema） |
| 5 | Worker 把事实/资产/finding 写回共享状态，再唤醒 Planner | 文章 1 | `message_bus.py` 只有 200 条纯文本；plan 是单 solver 的 | 部分已有，不新建大总线 |
| 6 | Planner/Worker/Leader 角色分工 | 文章 1、2 | `swarm.py` 是同题多模型并行；`roles.py` 只是模型路由 | 不照搬；成本/复杂度高，文章无效果数字 |
| 7 | 人工暂停/取消/逐步审批 | 文章 1、2 | `deadline.py` 有预算，`pauses.py` 是平台暂停；没有逐步审批 | 不加；会打断 autonomy，且无收益数字 |

## 4. 与我们现状的对照

### 4.1 已经有的（不要重复建设）

| 能力 | 我们的实现 |
|---|---|
| 四行 plan + 落盘 | `backend/plan.py:20-25`（HYPOTHESIS/RULED OUT/EVIDENCE/TODO，上限 400/12/8/7）；`backend/tools/plan_tool.py:47-87` `update_plan`；`.ctf-plan.json` |
| 多 flag 阶段提示 | `backend/agents/solver.py:309-331` `stage_hint`：每个非最终 CORRECT 后要求写“已控主机/凭证/网段/下一跳”到 EVIDENCE |
| flag 证据门 | `backend/tools/flag.py:26-112`：`evidence` 必填；pentest/audit 用 `OutputLedger.quote_found` 做确定性原文校验；未 grounded 的再走 `backend/verifier.py:31-45` 无 shell 复核；`backend/submit_guard.py` 有 `max_wrong=6`、`max_ungrounded=5` |
| 预算检查点 | `backend/agents/solver.py:157-181` 50%/80% 预算提示；`_cost_marks=(0.05,0.12,0.25)`（约 280 行） |
| 停滞/循环检测 | `backend/progress.py`：`stall_limit=18`、`min_steps=12`、3/6/10/14 步升级提示；`backend/loop_detect.py`：window 12、warn 3、break 5 |
| skills/pocs 检索 | `backend/skills.py` 已有 `triggers/verify/source/confidence`（53-59 行）、trigger 计分（196-198 行）、`search`（207-229 行）；`backend/tools/skill_tool.py:52-70` `search_skills`；`backend/pocs.py:93-112` 按 CVE/product/fingerprint 打分；`knowledge/pocs/index.jsonl` 1688 条 |
| 三套 profile + opsec | `backend/profiles.py` CTF/PENTEST/AUDIT（139-146 行要求 plan 四行、每 5 步回显）；`backend/opsec.py` 范围/破坏性/噪音/桥接拦截 |
| 审计 finding | `backend/tools/report_tool.py:55-151`：audit profile 专用，校验 `path:line` 和 `snippet` 逐字存在，写 `audit/findings.md`；可带 `poc`/`flow` 文本 |
| 并行与共享 | `backend/agents/swarm.py` 同题多模型并行；`backend/message_bus.py` 200 条纯文本 findings；`backend/agents/coordinator_*` 跨题调度 |
| MCP | `backend/mcp.py:68-94` 仅客户端 `MCPServerStdio`（`config/mcp.json`），无 server/Streamable HTTP |

### 4.2 真的没有 / 有但不够

- **没有结构化资产台账**：`plan.py` 只有 4 个字段；`stage_hint` 让模型把 4 类信息塞进 EVIDENCE，而 EVIDENCE 上限 8 条（`plan.py:22`，超出会 `del self.evidence[:-8]`）。6 flag 题按 4 条/阶段写会覆盖早期主机/凭证。
- **没有目标级验收条件**：`plan` 的 TODO 是自由文本，没有 `done_when`；“目标没满足不能完成”无法自动检查。
- **没有 pentest finding 证据门**：`report_tool.py` 只服务 audit；pentest 没有 finding 工具，`poc` 只是自由文本，不校验请求/响应/负对照。
- **没有 UNVERIFIED 覆盖记录**：`report_finding` 遇到文件不存在直接拒绝，失败的读取不会进入 findings，无法区分“没漏洞”和“没读到”。
- **有并行，但不是 Planner/Worker DAG**：`swarm.py` 是同一题多个 solver 赛跑；`message_bus.py` 是纯文本，不能表达 `depends_on/status/evidence`。
- **MCP 只有客户端**：没有 server/Streamable HTTP；但当前没有外部集成需求，不急。
- **报告有 trace，但没有资产/证据时间线**：`backend/writeup.py` 用 `tracing.py` 的 JSONL 生成 writeup，未汇总资产台账和 finding 证据。

## 5. 建议（P0/P1/P2 各 ≤2 条）

### P0-1 资产/凭证台账（新增 `update_asset`，不改四行 plan）

- **为什么先做**：直接对准 TSec b-02 的 1/6；文章 1 的双图在我们这里只需要最小切片——主机、凭证、网段、下一跳，不需要图数据库。
- **改哪里**：
  - 新增 `backend/assets.py`：`Asset(kind, value, source, status)`，`AssetLedger` 上限 20 条、按 `kind+value` 去重、`render()` 一行一条。
  - 新增 `backend/tools/asset_tool.py`：`update_asset(ctx, kind, value, source="")`；落盘 `<workspace>/.ctf-assets.json`，`SolverDeps.assets` 恢复。
  - `backend/deps.py:54` 附近加 `assets: AssetLedger`；`backend/agents/solver.py` 注册工具、`start()` 恢复；`backend/agents/solver.py:309-331` 的 `stage_hint` 改为“先 `update_asset`，再写一条 EVIDENCE 摘要”。
  - `backend/prompts.py:369-372` 不加第五行 plan，只加一句“多阶段题用 `update_asset` 记账”。
  - 测试 `tests/test_assets.py`。
- **验收怎么量**：单测覆盖 20 条上限/去重/JSON 往返；b-02 或同类 3 道多阶段题各跑 3 次，记录“首个 CORRECT 后到第二个 CORRECT 的步数”，目标中位数 ≤15 步、至少 2/3 次拿到第二 flag；资产表至少含 admin、proxy、OA 三个实体。

### P1-1 pentest finding 证据门

- **为什么**：文章 1 的 Critical/High 证据门是它最硬的机制；我们只对 flag 做了，finding 仍是自由文本。
- **改哪里**：`backend/tools/report_tool.py` 增加 `request`、`response_status`、`response_snippet`、`negative_control`、`status`；`backend/agents/solver.py:601-604` 对 pentest 也注册（audit 保留 path:line 分支）；`backend/profiles.py` PENTEST 阶段加“版本匹配只是线索”；测试 `tests/test_report_evidence.py`。
- **验收怎么量**：造 5 条 high/critical：3 条只有版本号/无请求、2 条有真实请求+响应；前者 0 条被接受，后者 2 条被接受；对现有 flag 提交路径 0 回归（跑 `tests/test_selfchecks.py` + 1 次 CVE-Bench smoke）。

### P1-2 目标验收 + UNVERIFIED 生命周期

- **为什么**：文章 1 的“目标没满足不能完成”和文章 2 的“没读到 ≠ 没风险”是同一件事的两面；我们两边都缺。
- **改哪里**：`backend/tools/plan_tool.py` 的 `update_plan` 增加 `done_when: str | None`（或 `acceptance`，单行 ≤200 字）；`backend/plan.py` 增加 `done_when` 字段并 render；`backend/tools/report_tool.py` 的 finding 增 `status: confirmed/unverified/rejected`，读失败写 UNVERIFIED 而不是拒绝；测试 `tests/test_finding_lifecycle.py`。
- **验收怎么量**：3 个 audit/pentest 任务回放，100% 的提交 finding 有 `done_when`；人为制造 3 次文件/HTTP 读失败，3 次都留下 UNVERIFIED 记录；无一条“没读到”被写成“无风险”。

### P2-1 CISA KEV 元数据缓存（不做 42 万全量）

- **为什么**：文章 1 的 30 分钟/42 万 CVE 对我们过重；KEV 是最小可用的优先级信号，且能离线缓存。
- **改哪里**：新增 `scripts/sync_kev.py`，输出 `knowledge/pocs/kev.jsonl`（cve、name、dateAdded、dueDate、knownRansomware）；`backend/pocs.py` 的 `search` 在无 payload 命中时附一行 KEV 标记；不新增提示词常驻内容。
- **验收怎么量**：已知 KEV CVE（如 CVE-2021-44228）查询返回 `KEV: yes` + 日期；非 KEV 返回空；`pocs` 现有 1688 条结果不变；每周手动跑一次，失败不影响 solve。

### P2-2 writeup 增加资产/证据时间线

- **为什么**：文章 2 的“过程可追溯”我们只有 trace，没有面向人的资产/证据摘要；这是报告层的小改动。
- **改哪里**：`backend/writeup.py` 的 `trace_digest` 读取 `.ctf-assets.json` 和 `.ctf-plan.json`，在生成 prompt 前加“资产清单/阶段证据”两段；`backend/tracing.py` 不改事件格式。
- **验收怎么量**：3 道已解出的题重生成 writeup，3 份都包含至少 1 个资产和 1 条阶段证据；人工抽查 1 份，确认没有把 plan 原文整段贴进去。

## 6. 明确不做

- **C2/回连/redteam-ops/后渗透**：违反 `backend/opsec.py` 的范围/非破坏/噪音约束和 `backend/profiles.py` 的 PENTEST 准则；Pojun 还是 AGPL 且 README 禁止线上使用。只借鉴“资产/证据”思想，不引入能力。
- **照搬 Planner/Worker/Leader**：文章没给完成率/误报率；我们已有 `swarm.py` 并行和 `message_bus.py` 共享，新增角色调度只会加成本和状态复杂度。等 P0 资产台账仍不能提升多阶段题，再做 2 周 spike。
- **42 万 CVE / 30 分钟全量同步**：我们 1688 条 POC 带 payload，文章库大但不带可执行 payload；全量同步是数据工程，不是 agent 能力。只做 P2 的 KEV 元数据。
- **人工逐步审批**：文章 1 有 pause/cancel/approval，但我们的 CTF 运行是批量的；审批门会拖慢 63 题扫描，且文章没有给出收益数字。
- **把文章部署命令/端口/云厂商写进 skills**：这是工具使用说明，不是目标事实；会挤占 `INDEX_CHARS=1600` 和正文预算。
