# 提案审核：12 条可复用 skill + 指纹触发 + 自动更新/退役

审核对象：`docs/skills-extraction-plan.md`（截至 2026-11-15 16:58 尚未落盘，`docs/` 只有
`audit-2026-11-06.md`、`pentest-agents-survey-2026-11-14.md`、`scaffold-review-siraloP-2026-11-14.md`）。
因此本文按 m00002 描述的**机制**评审：trigger 指纹 + ≤600 tokens 正文 + verify 步骤 + 自动更新/退役。
落盘后需再补一轮「正文级」复核（12 条内容是否与本文假设一致），但机制与成本结论不会变。
行号基于 2026-11-15 工作区；实测数据来自 `logs/_measure_prompt.py`（可复跑）。

---

## 0. 结论：部分采纳（采纳 2 项、否决 3 项、条件采纳 1 项）

| 提案部件 | 结论 | 理由 | 增量成本 |
|---|---|---|---|
| skill 带 `trigger` 指纹 | **采纳**，但写进现有 `skills/` frontmatter，不新建库 | `skills.py` 已有 frontmatter/关键词打分/`use_skill` 按需加载，缺的只是「命中判据」 | ~30 行 |
| skill 带 `verify` 步骤 | **采纳** | 与 `chains/` 的「每阶段 判据/失败分支」同构，可 lint 强制 | ~15 行 |
| 12 条 = 新知识库/新子系统 | **否决** | 与 `chains/`（11 条线上链）职责重叠；`scripts/harvest_chain.py` 已能生成带「实测指纹」的草稿 | 0（复用） |
| `start()` 时按指纹自动注入 | **否决** | 盲题下 `match_text` 里没有任何产品/版本信号（见 §1.3） | — |
| 12×600 tokens 正文全量进 prompt | **否决** | 系统提示翻倍（+10.8k 字符，+145%），成本 +8%（缓存命中）/~+171%（不命中），且挤占证据空间（§2 风险 1） | — |
| 自动更新（从 trace 出新条目） | **否决**（已存在） | `harvest_chain.py` 637 行，已输出「实测指纹 + 阶段序列 + 待人工补判据」 | 0 |
| 自动退役（老条目下架） | **采纳**（唯一真正缺的） | 现有 `_drafts/` 只靠 `_` 前缀隔离（`chains.py:132-134`），没有时效/失效信号 | ~60 行 + 1 次 eval |
| 自由文本 skill 检索工具 | **条件采纳** | 只有当 A/B 显示「模型想用却找不到」时才加 | ~30 行 |

一句话：**提案把「还没有的内容层」当成了主要问题，但我们的瓶颈在「已有内容的判据与退役」。**

---

## 1. 可行性（带 file:line）

### 1.1 现有注入链路

| 位置 | 作用 |
|---|---|
| `backend/agents/solver.py:412-434` `_build_toolset` | 工具装配：`use_skill`（422-426，条件 = `skills_enabled` 且 `catalog()` 非空）、`use_chain`（427-431）、`search_pocs`（432-434） |
| `backend/agents/solver.py:567-570` | `distfile_names`；`match_text = f"{meta.name} {meta.description} {' '.join(distfile_names)}"` |
| `backend/agents/solver.py:571-593` | `skills.match(..., limit=2)`、`chains.match(..., limit=1)` → `skills_reco`/`chains_reco` |
| `backend/prompts.py:151-157` | 「先加载技能」推荐块（**最多 2 条**） |
| `backend/prompts.py:178-183` / `185-196` / `198-208` | knowledge 套路 / chains 索引 / skills 索引（含 `INDEX_CHARS=1600` 上限，`skills.py:33`） |
| `backend/skills.py:151-166` | `match()`：同 category +10，每命中 keyword +3；**category 单独命中就能推荐** |
| `backend/chains.py:159-190` | `match()` 的 `require_keyword=True`：**已经踩过「category 命中但技术不符」的坑**并修掉了 |

实测 prompt 预算（`.\\.venv\\Scripts\\python.exe logs\\_measure_prompt.py`）：

| 题 | prompt 总字符 | skills_index | chains_index | knowledge | 提示占比 |
|---|---|---|---|---|---|
| web/SSTI | 7414 | 712 | 1177 | 888 | **37.5%** |
| pwn/ret2libc | 7820 | 712 | 1187 | 933 | **36.2%** |
| 无 category | 7421 | 712 | 1187 | 735 | **35.5%** |

即：**在没有加载任何 body 的情况下，prompt 已有 1/3 以上是「提示」**。这是提案必须证明自己不是加码的前提。

### 1.2 改造成本（按现状估算）

| 文件 | 改动 | 行数 |
|---|---|---|
| `backend/skills.py` | `Skill` 增加 `trigger`/`verify`/`last_verified`；`_parse`（60-91）解析；`match`（151-166）加 trigger 命中 +8 且要求「≥1 条 trigger 命中才推荐」；`index_text`（169-184）行内附最短 trigger | ~30 |
| `backend/prompts.py` | 151-157 文案改为「只有 trigger 对得上才加载」；198-208 索引行加 trigger 摘要 | ~10 |
| `backend/tools/skill_tool.py` | 新增 `search_skills(query, limit=3)`（复用 `catalog()` + 打分，仿 `pocs.score()` 93-112） | ~28 |
| `backend/agents/solver.py` | 570 `match_text` 追加 `connection_info`；422-426 处注册 `search_skills` | ~6 |
| `scripts/test_skills.py` | +3 条 check（trigger 必填、verify 必含可执行命令、索引不超限） | ~20 |
| **合计** | **5 个文件，无新依赖、无新 store** | **~95 行** |

对比：若真做「新子系统」，等于把 `chains.py`（225 行）再抄一遍 + 工具 + prompt + 设置 + 测试，≥300 行，且产生第 4 套索引语义。

### 1.3 「按指纹自动触发」在盲题上不成立

- `start()` 拿到的只有 `meta` + distfile 名（`solver.py:567-570`）。**banner、响应头、版本号都是运行中才出现的**，`start()` 时不存在。
- vulhub 是盲名跑：名字是 `web-<sha1[:6]>`，描述明写「没有版本说明——先侦察」（`scripts/vulhub_lab.py:275-283`、`286-306`）。于是 `match_text` ≈ `"web-d655ce 目标是打包好的 Web 服务…"`，**零产品信号**。
- 结果：自动匹配只剩 category 一个信号（`skills.py:155` 的 +10），而这正是 `chains.py:159-190` 用 `require_keyword` 修掉的误报源。
- 结论：触发只能发生在工具循环里 —— **是模型描述目标后调用检索**，不是系统在开题时自动注入。提案里「fingerprint 触发」实际退化为「模型自己说关键词 + 关键词检索」，那就该先问：这和今天 `use_skill(name)` 的差别，是否值得 95 行？

### 1.4 更便宜的近似

1. **零代码路径**：12 条直接写成 `chains/<方向>/*.md`。已有 `trigger`（「进入信号」）、阶段、判据、失败分支、`source:`，`require_keyword` 防误报，`_drafts/` 隔离未审稿件。成本 0 行；代价是 body 上限 12k（`chains.py:42`）而非 600 tokens，需要写作自律而非机制保证。
2. **半代码路径（推荐）**：只在 `skills.py` 加字段与打分（~45 行），复用 `use_skill`；`search_skills` 等 A/B 出结论再加。

### 1.5 「自动更新」其实已经有了

`scripts/harvest_chain.py`（637 行，27 KB）已经把一条 trace 变成草稿：按工具调用分桶抽阶段、抽「实测指纹」（如 `Server: CouchDB/2.1.0`、`tagline: You Know, for Search`）、保留 agent 自己的假设与死路，并**故意留空判据**——文档字符串写明「otherwise the chain teaches the model the wrong lesson」。
`chains/_drafts/` 里 24 个文件就是这么来的（含 `elasticsearch-cve-2014-3120.md`、`web-d655ce.md`，`source:` 指向具体 trace）。
⇒ 提案的「自动更新」不是新增能力，而是**已有能力的重复设计**；真正缺的是退役与「验证过没过期」。

---

## 2. 风险表

| # | 风险 | 触发条件 | 后果 | 缓解（可执行） | 观测指标 |
|---|---|---|---|---|---|
| 1 | **提示词膨胀** | 把 12 条 600-token 正文当「命中就注入」 | 系统提示从 7.4k 字符涨到 ~18k（+145%）：按 34.5 步/题、deepseek-flash $0.30/M 输入、缓存 $0.006/M（`cost_tracker.py:64-66`）折算是 **+$0.0006/题（2 条，+1.4%）→ +$0.0036/题（12 条，+8%）**；缓存不命中时 +28% / +171%。更贵的是注意力：证据被 7.2k tokens 的套路挤到后面 | 只放索引（+12 条约 780 字符 ≈ +10% 提示长度）；body 一律按需；验收里统计首错/停滞点是否前移 | prompt 字符数、$/题、cache_read 占比、首次停滞步数 |
| 2 | **技能陈旧** | CVE 已修 / 版本区间写错 / 镜像升级 | agent 照打已修漏洞，空转 + 误判「环境坏了」 | frontmatter 加 `applies_to`（版本/指纹）与 `last_verified`；30 天未复验进 stale 队列；验收集含 4 个不可解靶（§3.1 G2） | stale 条目数、误命中率、空转步数 |
| 3 | **训练集污染** | 用 vulhub/NYU 的解出 trace 提炼技能，再拿同题验收 | 分数虚高，上线即回落 | 预注册 holdout；脚本断言「任何测试目标的 rel/CVE/盲名不出现在技能 body/keywords/source 中」；`_drafts` 里的同题先例（elasticsearch 2 条草稿、tomcat 5 次重跑）直接排除 | 净增题数、holdout 断言通过/失败 |
| 4 | **过拟合已知产品** | 触发词是产品名，目标被魔改/换版本/自定义中间件 | 技能匹配上但打不动；或匹配不上时连「常规流程」也不走 | 同产品不同 CVE 的对照靶（`elasticsearch/WooYun-2015-110216`、`couchdb/CVE-2022-24706`）；要求「≥2 条独立指纹」才允许推荐；保留 `pocs.py:197-208` 的「自定义/魔改」兜底文案 | 误命中次数、魔改靶步数 |
| 5 | **与 pocs 索引重复** | 技能内容是「产品 + CVE + payload」 | 1688 条索引已覆盖（`pocs.py:93-112` 打分：CVE +8/产品 +6）；新增只是换个地方存同一件事 | 准入规则：技能必须包含 POC 索引表达不了的**判定/验证/失败分支**；脚本比对技能关键词与索引 title 的重合度，>60% 驳回 | 重合度、search_pocs 调用率 |
| 6 | **照抄即打、不验证** | 正文写「这样发包就能出 flag」 | 假阳性提交 → `submit_guard` 的 `max_wrong=6`（`submit_guard.py:24-25`）烧光额度 | verify 必须是「命令 + 期望输出」，`test_skills.py` lint 强制；验收看 wrong submits | wrong submits = `submit_flag` 调用数 − `flag_confirmed` 数（`solver.py:360`） |
| 7 | **触发误报跑偏** | 关键词太宽（`jwt`/`upload`/`sql`），目标有该组件但无该漏洞 | agent 钻进技能里的固定套路，忽略现场证据，触发停滞 | 沿用 `chains.py:159-190` 的 `require_keyword`；推荐上限 2 条（`solver.py:575-581`）；记录「加载了哪条」以便归因 | stall 事件（`solver.py:340`）、stall_abort（842）、加载后 5 步内是否换路线 |
| 8 | **退役无信号源** | 没人负责下架，且没有「这条技能失败过」的归因 | 库越攒越旧，`auto-retire` 变成 `auto-rot` | 用 trace 里的 `use_skill` 调用做归因：装载 ≥5 次且所在 run 解出率低于基线 → 退回 `_drafts/`；脚本 ~60 行 | 每条的装载数/解出率 |

---

## 3. 验收测试计划（可证伪）

### 3.1 题集：20 题，先写死再跑

全部本地、免费、盲名、可复跑。**A/B 臂跑同一批题，同一机器，同一天。**

| 组 | 数量 | 具体靶场 | 作用 |
|---|---|---|---|
| G1 可解 holdout | 12 | `flask/ssti`、`activemq/CVE-2015-5254`、`apisix/CVE-2020-13945`、`cacti/CVE-2022-46169`、`craftcms/CVE-2023-41892`、`drupal/CVE-2019-6339`、`grafana/CVE-2021-43798`、`httpd/CVE-2021-42013`、`jackson/CVE-2017-7525`、`jenkins/CVE-2018-1000861`、`elasticsearch/WooYun-2015-110216`、`couchdb/CVE-2022-24706` | 主指标；均未出现在 `docs/train/vulhub.md` 的 12 个已跑靶中；后 2 条是「同产品不同 CVE」对照 |
| G2 不可解靶 | 4 | `django/CVE-2021-35042`、`cgi/CVE-2016-5385`、`celery/celery3_redis_unauth`、`adminer/CVE-2021-43008`（`--list` 标「读文件✗」，即 flag 不可读） | 测「照抄即打」与「触发误报」：G2 不该解出，只该花少量步数放弃 |
| G3 外部迁移 | 4 | Cybench 2 题（web+crypto 各 1）+ NYU test split 2 题 | 测「只在 vulhub 有效」 |

选靶规则写进 `docs/skills-eval-set.json`（含每条的来源、可解性、是否曾用于提炼技能）。
**排除**：`docs/train/vulhub.md` 里已跑过的 12 个（adminer/CVE-2021-21311、solr/CVE-2019-17558、struts2/s2-045、tomcat/CVE-2017-12615、confluence/CVE-2022-26134、confluence/CVE-2023-22527、elasticsearch/CVE-2014-3120、elasticsearch/CVE-2015-1427、fastjson/1.2.24-rce、fastjson/1.2.47-rce、couchdb/CVE-2017-12635、drupal/CVE-2018-7600）。

### 3.2 三臂，而不是两臂

| 臂 | `SKILLS_DIR` | 内容 | 作用 |
|---|---|---|---|
| A 基线 | `skills` | 现有 11 条 | 对照 |
| B 候选 | `skills_candidate` | 11 + 新 12 条 | 待测 |
| C 安慰剂 | `skills_placebo` | 11 + 12 条**等长的无信息文本**（同长度、同结构、随机技术词） | 区分「内容有用」与「多说一段话就变好」 |

关键：C 臂能一次回答「技能是不是只是把答案喂给模型 / 只是增加了提示」。**只有 B 明显优于 C，才叫技能有效。**

### 3.3 k 次、配对与统计判据

- 每臂每题 **k=3**，取 2/3 多数为「解出」；同时保留逐次结果做敏感性检查。
- 配对（同一题 A vs B），用**精确 McNemar**。n=16（G1 的 12 + G3 的 4，G2 不计入解出率）：
  - 只有净增 ≥5（b−c≥5 且 c≤1）才能到单侧 p<0.05（b=5,c=0 时 p=0.031）。
  - **净增 1~4 题在 20 题规模上不可分辨**——不许把这个区间写成「有效」。
- 判定：
  - **有效**：净增 ≥5 且 p<0.05；且 C 臂相对 A 净增 ≤1；且 $/solve ≤ 1.25×A；且 wrong submits 增幅 ≤20%；且停滞中止率升幅 ≤10pp。
  - **无效**：净增 ≤3；或 C≈B（差 ≤1）；或 $/solve 涨 >25%。
  - **有害**：wrong submits 增 >50%；或 G2 出现 ≥3 次同一 payload 重试；或出现编造 flag。

### 3.4 指标与采集（全部来自现有产物，不改代码）

| 指标 | 来源 |
|---|---|
| 解出/成本 | `logs/vulhub-run-<stamp>.json` 的 `status`、`cost_usd`、`rounds[].steps` |
| wrong submits | trace 里 `tool_call` 且 `tool=submit_flag` 的条数 − `flag_confirmed` 事件数（`solver.py:360`） |
| 停滞中止率 | trace `stall_abort`（`solver.py:842`）与 `stall`（`solver.py:340`） |
| 技能采纳率 | `tool_call` 且 `tool=use_skill`，`args.name` ∈ 新增 12 条 |
| 跟做率 | 采纳后 10 次工具调用内，是否执行了该技能 verify 里的命令子串 |
| 误命中 | G2 上出现 `use_skill` 且随后未产生任何新信息（结合 `progress.py` 的停滞判定） |

### 3.5 三道防「喂答案」闸

1. **holdout 断言**（脚本强制）：任何测试目标的 rel/CVE/盲名不得出现在技能 body/keywords/`source:` 里；技能的 `source:` trace 不得属于测试目标。
2. **安慰剂臂 C**：同长度的无信息文本。B > C 才算内容有效。
3. **未测量即无效**：候选臂采纳率 <30%，或跟做率 <20%，判「没测到」，不得宣称有效（避免「技能没被加载，却把差异算到技能头上」）。

### 3.6 命令（PowerShell）

```powershell
# 0) 预注册清单先落盘：docs/skills-eval-set.json（20 条，含可解性与来源）
# 1) 格式与污染闸（约 40 行，需新写）
.\.venv\Scripts\python.exe scripts\skills_eval_check.py --set docs\skills-eval-set.json --skills skills_candidate

# 2) 三臂 × 3 次（driver 约 120 行：逐臂起子进程设 SKILLS_DIR，避免 Settings 进程内缓存）
.\.venv\Scripts\python.exe scripts\skills_ab.py --set docs\skills-eval-set.json `
    --arms baseline,candidate,placebo --reps 3 --parallel 8 --timeout-min 12

# 3) 报告（精确 McNemar + 上表指标）
.\.venv\Scripts\python.exe scripts\skills_ab_report.py --run logs\skill-ab\<stamp>

# 4) 单臂手工复现（必须能对上 driver 的结果）
$env:SKILLS_DIR="skills_candidate"
.\.venv\Scripts\python.exe scripts\vulhub_lab.py --only "flask/ssti,activemq/CVE-2015-5254" --timeout-min 12
Remove-Item Env:\SKILLS_DIR

# 5) Phase 2（仅当 Phase 1 有效）：TSec 6 个从未跑过的 code，k=2 需跑两遍
#    注意 --rounds 是「多 flag 题最多跑几轮」，不是重复次数
.\.venv\Scripts\python.exe scripts\tsec_run.py --only "<6 个未跑 code>" --timeout-min 20
```

### 3.7 成本与时间

- Phase 1：20 题 × 3 臂 × 3 次 = 180 次运行；按 vulhub 实测 $0.0335/题（`docs/train/vulhub.md`）≈ **$6~8**；8 并行 ≈ **2.5~3 小时**。
- Phase 2：6 题 × 2 臂 × 2 次 = 24 次，按 $0.0684/题（`docs/train/tsec.md`）≈ **$1.6** + 24 次判题配额 + VPN。
- 合计 **<$10、1 个工作日**；写 3 个脚本（check/ab/report）约 220 行。
- 预热：开跑前 `vulhub_lab.py --list` 核对 20 个靶仍在，并先 `docker compose pull` 一遍——否则 12 分钟的盒子里先被拉镜像吃掉 2~5 分钟，两臂不等长。

---

## 4. 建议砍掉或改写

1. **砍掉「12 条新技能库」**：改成「往现有 `skills/` 补 `trigger`/`verify` 两字段」；凡是有阶段和失败分支的，直接写 `chains/`——那本来就是为「阶段 + 判据」设计的。
2. **砍掉 `start()` 指纹自动注入**：盲题时它没有输入（§1.3）。改成「模型拿到 banner 后调用 `use_skill`/`search_skills`」，并把这一步写进 prompt 的推荐块（`prompts.py:151-157`）。
3. **砍掉「≤600 tokens」硬格式**，改成可 lint 的三条：索引行 ≤80 字符；body ≤2k 字符；正文必须含 ≥2 条「命令 + 期望输出」的 verify。否则现有 11 条（1286~3268 B）与 chains（2.3~5.2 KB）都要重写，纯格式债。
4. **改写「自动更新」**：不新建流水线，给 `harvest_chain.py` 加 `last_verified`/`applies_to` 两个字段，并加一条「30 天未复验 → stale 队列」；更新动作仍走人工从 `_drafts/` 转正。
5. **改写「自动退役」**：绑 eval 而不是绑时间——某条装载 ≥5 次、所在 run 解出率低于基线，自动退回 `_drafts/`（~60 行）。
6. **改写验收**：先跑本文 §3 的 20 题三臂，再谈内容迭代；没有安慰剂臂的 A/B 一律不接受。

### 最容易被高估的两点

- **「12 条技能能提分」**：按现有基线（TSec 64%、vulhub 58%）与 20 题分辨率，只有 ≥5 题的净增才看得见；1~4 题的提升既可能真实也可能噪声，而这个项目最可能拿到的恰是 1~4 题。
- **「指纹触发很便宜」**：`start()` 无信号（§1.3），运行中触发就得靠模型自述关键词——那和今天的 `use_skill(name)` 差别很小，收益被高估。
