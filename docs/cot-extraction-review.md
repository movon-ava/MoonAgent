# 思维链提取方案 · 独立审核

审核对象：`F:\ctf_agent\docs\cot-extraction-plan.md`（提炼者，394 行）
审核者：常驻 reviewer（独立上下文，未参与方案撰写）
审核时间：2026-11-18
证据口径：全部结论来自本仓库真实文件的实测（行号以审核当时的文件为准），
不采信方案里的自我引用；方案中与我实测不符的数字逐条标出。

实测基数（审核时现场统计，可复现）：

| 项 | 实测值 | 命令 |
|---|---|---|
| trace 文件 | 810 个，79,345,260 字节（≈79 MB） | `Get-ChildItem logs\trace-*.jsonl` |
| `logs/cot/` | **不存在**（`scripts/cot_export.py` 从未成功运行） | `Test-Path logs\cot` |
| memory 笔记本 | 279 个现役，`_archive` 10 个 | `Get-ChildItem logs\memory` |
| 失败记录 | 25 条，`steps` 分布 `{0:20, 27:1, 29:1, 67:1, 116:1, 128:1}` | 解析 `logs/failures/*.json` |
| git 跟踪的 chain | 90 个，其中 **31 个含 33 处未掩码 flag** | `git ls-files chains` + 正则统计 |

---

## 1. 结论摘要

- **保留 7 项**：`O2`（trace 掩码顺序）、`O3`（round_runner trace 链接恒空）、`O4`（失败语料 80% 是 infra 噪声）、`O6`（thinking 源头截断，**必须与 O2 同批**）、`C1`（收窄为只修 `cd` 伪影）、`C5`（失败分流）、`C6`（plan 事件补正文）。
- **降级 6 项**：`O1`（因果被自身数据反驳，先采数据不下结论）、`O5`（统一循环签名推迟到 shadow 之后）、`O7`（降为设计约束，不单独立项）、`C2`（只开 shadow + 修 `_plan_rejected`，砍质量闸与自动转 on）、`C3`（从"新存储+索引+抽取器"降为 ~40 行 renderer，复用三处已有实现）、`C4`（三条判据只留 1 条）。
- **砍掉 1 项**：`F1`（事实型，方案自己也不实现；留着只会多一份会腐化的文档）。
- **必须先做的 3 项**（顺序不可换）：
  1. **O2 + O6 同批**：`backend/tracing.py` 所有落盘路径改成"先掩码再截断"，thinking 上限提升到 Settings 字段。这是唯一的 P0 缺陷，且已有明文泄漏实证。
  2. **三处存储单向隔离**：`logs/cot/` 只允许读 trace、永不被 `memory.digest` / `prior_notes` / `chains.catalog` 读到；同时清掉 `chains/_drafts/` 里已经提交进 git 的 33 处明文 flag。
  3. **C3 降级版 renderer**：~40 行驱动脚本，复用 `scripts/cot_export.py:75` 与 `scripts/harvest_chain.py:195`，只生成、不回写。
- **最大风险（1 条）**：方案的 `S2`（成功路径 → chain 自动晋升）与 `§2.3 第 3 条`（从 CoT 抽 3 行写回 memory）构成一个**从 CoT 回到 prompt 的回写环**，而目标是 **git 跟踪的 `chains/`**。这已经不是假设：`git ls-files chains` 的 90 个文件里 31 个含 33 处未掩码 flag（例：`chains/_drafts/a-01.md` 的 `flag{3941be82-e4a3-41ea-a986-29e70426d5d6}`），而在全库 810 个 trace 里搜该 UUID **命中 0 次** —— 说明它是"人给草稿定稿"这一步写进去的，而那正是 S2 想自动化的那一步。自动化只会让泄漏从"偶发"变成"每批一次"。

**一句话建议**：方案的技术判断（O2/O3/O4/O6）是硬的、有证据的；方案的价值主张（CoT 蒸馏提升成功率）目前没有对照组支撑，且它的消费端设计会把已经发生过的 flag 入 git 事故复刻一遍。**现在只做 P0 掩码 + 只读 renderer，S2/S3 在补齐 A/B 与隔离测试前全部挂起。**

---

## 2. 逐条裁定表

裁定规则：只保留"有真实证据支撑 + 有明确消费方（谁在什么时候读它）"的项；
能被现有机制覆盖的一律降级；没有消费方的自动晋升一律砍。

| id | 裁定 | 理由（引用具体文件:行） | 成本 | 风险 |
|---|---|---|---|---|
| O2 | **保留 P0** | 已现场复现：`logs/trace-2048_master-deepseek-flash-20261113-105128.jsonl:71` 的 `thinking`（1287 字符）里，掩码形态 `moectf{Y0u_…owhu}` 之后紧跟明文 `moectf{Y0u_4re_a_2048_m4st3r!!!!`；同一 run 的 `:73` 提交 args 已掩。根因有**两条**，都在 `backend/tracing.py`：`:22` 的 `_FLAG_RE` 要求右花括号收尾，模型念 flag 时不写 `}` 就漏；`:112-114` 先 `text[:2000]` 再由 `:93-94` 统一掩码，截断可能切掉闭括号。同类缺陷不止 thinking：`:100-102` 的 `args_str[:2000]` 同理，`scripts/harvest_chain.py:230` 的 `pending_len >= 1990` 就是这条 2000 字截断的旁证。 | 6~10 行 + 1 个 fixture 单测 | 改顺序会改变 trace 体积与既有 trace 的可比性，需在提交信息里写明 |
| O3 | **保留 P1** | `backend/round_runner.py:777` `entry = results.get(name) or {}` 是 dict，`:783` 却写 `str(getattr(entry, "log_path", "") or "")`，相邻 `:781-782` 用的是 `entry.get(...)` → `trace` 字段恒为 `""`。`backend/agents/solver.py:1601` 的 `SolverResult(..., log_path=self.tracer.path)` 证明值本来就有，纯取错。 | 1 行 | 低；修好后 UI/报表能直接点开 trace |
| O4 | **保留 P1** | 实测 `logs/failures/*.json` 25 条，`steps` 分布 `{0:20, 27:1, 29:1, 67:1, 116:1, 128:1}` → **80% 是 `steps=0` 的 infra 失败**，轨迹为空，无法归因。方案说 84%，实际 80%（差 1 条），结论不变。 | ~40 行 + 离线测试 | 分类规则若写死会被 20 条噪声样本带偏；须与 `solver.py:1591` 的 `_is_transient_failure` 口径对齐，否则同一现象两套命名 |
| O6 | **保留（强制与 O2 同批）** | `backend/tracing.py:112-114` 把 thinking 硬编码成 `text[:2000]`，`backend/config.py` 的 Settings（:140-235）里没有任何 thinking/trace 字数开关（只有 `trace_mask` 在 :142）→ 抽取器归档的"思考"先天被砍。先修抽取再谈质量是空转。**单独做 O6 会放大明文面**：截断点右移，更多含 flag 的思考被完整写入，而 O2 未修时它们照样漏掩。 | 加 1 个 Settings 字段 + 传参 ~10 行 | trace 体积从 79 MB 起涨 2~3 倍；`logs/` 已被 `.gitignore` 覆盖，不会误提交 |
| O1 | **降级** | 因果被方案自己的数据反驳：它给的 A/B（§2.6）实际测的是"把 A 的 CoT §6 卡点用 `plan_nudge` 注入"，而不是 `plan_guard` 开关，**实验与结论不对应**。闸门本身的适用面比描述窄得多：`backend/agents/solver.py:303-328` 的 `plan_gate` 只在 `plan.is_empty()` 为真时触发，而 `backend/plan.py:133-134` 的 `is_empty()` 是 hypothesis/ruled_out/evidence/todos **四项全空**的严格判据 —— 它测的是"完全不写计划"，不是"计划写得差"。全库 `tool_rejected` 为 0（`config.py:179 plan_guard: str = "off"`）说明这条路从未被走过，所以价值在**先采数据**，不在下"第一死因"的结论。 | 0（只开 shadow） | 把相关性当因果；后续所有优先级都建在 n≈50 的横截面上 |
| O5 | **降级** | 三套信号确实不同源，这点成立：`backend/metrics.py:24-42` 用归一化 `action_key`、`backend/loop_detect.py:32` 用 `sig = f"{tool_name}:{raw[:500]}"` 精确字符串、`backend/progress.py:82 OutputLedger.seen()` 用内容命中。但"统一签名"是重构，当前**没有消费方**：三套都只进 metrics/事件，谁也不读谁。真正有 bug 的是 `:18` 的正则（见 C1），先修那一处；统一等 shadow 数据出来再定，否则同时改三处会让 shadow 期信号无法归因。 | 修伪影 5 行；统一 ≥60 行 | 重构期指标不可比，历史 baseline 作废 |
| O7 | **降级（降为设计约束）** | 事实成立且可复核：`logs/cot` 不存在 → `scripts/cot_export.py` 从未跑过；`chains/_drafts` 79 篇 vs 正式方向目录 11 篇。但"0 晋升"**不该由抽取器自动解决** —— S2 的自动晋升会复刻 §3 的红线事故。维持"机器生成草稿、人来定稿"（`scripts/harvest_chain.py:1-11` 的模块 docstring 已经明确写了这个立场，且已写入 79 篇草稿）。 | 0 | 低 |
| C1 | **保留（收窄）** | 只做 `cd` 伪影：`backend/metrics.py:18` `_CD = re.compile(r"^\s*cd\s+\S+\s*(?:&&|;)\s*")` 遇到 `cd /challenge/workspace 2>/dev/null; ...` 时，`\S+` 后面是 `2` 而不是 `;`/`&&`，剥离失败；随后 `:35-37` 按 `;` 切出 `cd /challenge/workspace 2>/dev/null`（3 个 word），`len(words) < 3` 不成立 → key 退化为 `bash:cd /challenge/workspace`。**同一题的不同步骤会被算成"重复动作"**，`fresh_ratio` 被系统性压低。"统一循环签名"部分并入 O5，不在本项做。 | 5 行 + 1 条单测 | 修完 `fresh_ratio` 的历史口径变了，必须写明"不回溯旧数据" |
| C2 | **降级（只 shadow + 修 max_rejects）** | shadow 语义已现成，不需要新写：`solver.py:319-320` 在 shadow 下返回 `True, ""`，`:509-515` 只 `tracer.event("tool_rejected", ...)`（:511）不拦。真实缺陷是 `:301` 的 `_plan_rejected: bool` —— 整场只拦一次，且 `:318` 在 shadow 下也会置位 → **每 run 最多产生 1 条 `tool_rejected`**，方案 verify 里"被拦步号分布集中在 15–40 步"根本采不到分布，只能看首次触发步。质量闸判据（hypothesis<25 字符，20/326=6.1%）取自**已计划样本**的短计划分布，拿它当"空壳"判据会把 6.1% 的正常短计划误杀；另外 `:314` 的 `if name != "bash" ...: return False, ""` 意味着闸门**只对 bash 生效**，模型改用别的工具（python/read_file 等）就能绕过。转 `on` 没有任何 shadow 数据支撑。 | shadow 0 行；`max_rejects` 3 行 | 直接转 `on` 会误杀正常短计划，且能靠非 bash 工具绕过 |
| C3 | **降级（只做 renderer，~40 行）** | 三处已有实现可复用，新写 ~150 行等于第三套渲染器：`scripts/cot_export.py:75-144` 已做 thinking/tool_call/tool_result 可读时间线（`:101-110` thinking、`:122-132` tool_result、`:38-45` `_clip_block` 保头尾）；`scripts/harvest_chain.py:195-277` 已做 payload/evidence/setup/failures/result_heads；`scripts/audit_traces.py:148-239` 已做 grounded/ungrounded/scope/stale/fast 判据。方案**真正新增的只有两件**：`logs/cot/<batch>/` 目录布局与 `index.jsonl`。另有三处引用错误必须修正：① `backend/harvest_chain.py` **不存在**，实际在 `scripts/harvest_chain.py:195`；② `audit_traces.py:104-114 load_events()` 是整文件 `read_text().splitlines()` 全读入内存，不等于方案宣称的"流式"，要用就得重写；③ `audit_traces.py:63` 的 `_MASKED_FLAG` 是定义后从未使用的死代码，复用不了。 | ~40 行驱动 + 幂等测试 | 若不收窄，三份口径（cot_export / harvest_chain / cot_index）必然漂移 |
| C4 | **降级（只留 1 条判据）** | 三条 OR 判据只有 (b) 有 API 与数据：(a) 实测 20/326 命中，全落在**已计划**样本里，会把正常短计划判成假；(c)"连续 3 次 `update_plan` hypothesis 去重后未变"当前 0 例，没有信号量。可用的只有 `backend/progress.py:82 OutputLedger.seen()`（`submit_guard.py:42` 已在用同一实例）：拿"计划里是否出现前序 `tool_result` 的 token"当唯一判据，且**只下 `fake_plan` 事件、不当闸门**。 | ~25 行 | 判据过强会把探索型计划全判假；必须先 shadow 记录再考虑拦 |
| C5 | **保留 P1（S1 前置）** | 与 O4 同一份硬证据：20/25 条失败记录的 keys 里 `findings/hypothesis/ruled_out/evidence/todos` 全为空壳（`logs/failures/*.json` 的字段清单），不先分流就谈"失败模式库"等于在噪声上建索引。C3 的 S1 场景唯一有真数据的分支就是这条。 | ~40 行 + 离线测试 | 类目一旦写进 `logs/` 就成事实，需先定 3~5 个固定类目（infra / 方向错 / 工具不会用 / 时间不够 / 假成功） |
| C6 | **保留 P2** | `backend/agents/solver.py:716` 的 `plan_injected` 与 `:722` 的 `plan_nudge` 只写 ts+step，**没有回注正文** → 复盘"为什么回注了计划还是空转"没有任何证据可看。这是 CoT 质量分析真正缺的一环。 | ~10 行 | 回注正文可能带 flag/候选答案，写入前必须过 `tracing.mask_secrets`，且必须在 O2 之后做 |
| F1 | **砍掉** | 事实型条目按定义不落代码（方案 §F1 自己也写"不实现"）。仓库没有对应开关位（`config.py:140-235` 无 cot 相关字段），它在 `docs/` 之外没有第二个消费方；保留只会变成又一份需要同步维护的文档。 | 0 | 文档腐化 |

统计：14 行，带 `文件:行` 引用 **14 行（100%）**，满足 ≥60% 要求。

---

## 3. 安全红线专项

判定标准：**任何"下次运行会被读到"的位置出现 flag 明文或可还原片段，一律砍掉或要求先打码/隔离。** 背景事故：`logs/memory/time-travel.md` 曾存明文 flag，下一批 solver 在 step 2 就 recall 到它（`scripts/test_memory_mask.py:3-9` 的 docstring 记录了同一事故）。

先给现状（这次都实测过，不是推测）：

| 位置 | 是否下次会被读到 | flag 明文现状 |
|---|---|---|
| `logs/trace-*.jsonl` | 不直接进 prompt；是 CoT 的唯一来源 | **有**：`trace-2048...jsonl:71` 明文 `moectf{Y0u_4re_a_2048_m4st3r!!!!`（O2） |
| `logs/memory/*.md`（现役 279） | **会**：`solver.py:981-984 prior_notes=memory.digest(...)` | 磁盘上仍有 **6 个**文件含未掩码花括号 token（如 `SYC{SAFEHAVEN}`、`flag{octopus}`、`flag{DynamicAnalysisForLife}`）；`memory.py:107` 读时打码，所以 prompt 侧安全，**但任何"直接读文件"的新消费者会读到原文** |
| `logs/memory/_archive/*.md`（10） | 不会：`start_batch` 归档后 unlink，digest 只读现役目录 | 实测 10 个里 0 个未掩码（`mask_memory.py` 已清过一轮） |
| `logs/memory/time-travel.md` | 会 | 已修：现 822 字节、花括号 token 0 个 |
| `chains/_drafts/*.md`（**git 跟踪**） | 不：`backend/chains.py:130-134` 的 `catalog()` 跳过任何以 `_` 开头的路径段 | **31 个文件 33 处未掩码真 flag**，且**在 git 历史里** |
| `chains/<方向>/*.md`（11，git 跟踪） | **会**：`solver.py:950` 把 chain 目录塞进系统提示 | 未检出未掩码 flag |
| `logs/cot/`（方案新增） | 设计上不该 | 目录尚不存在 |

逐项检查方案的 5 个涉及写入的设计：

**红线 1 —— `S2 成功路径 → chain（top-3）`：砍掉自动晋升，只保留"生成草稿"。**
`chains/` 是 git 跟踪目录（`git ls-files chains` = 90 个文件），而 `.gitignore` 只忽略了 `writeups/`、`logs/`、`workspaces/`。也就是说：**唯一被设计来装解题过程的 `writeups/` 被忽略，而会被 `solver.py:950` 读进提示的 `chains/` 反而被跟踪**。已有实证：`chains/_drafts/a-01.md` 里写死了 `flag{3941be82-e4a3-41ea-a986-29e70426d5d6}`，而全库 810 个 trace 搜这个 UUID 命中 0 次 —— 它没走 trace，是"给草稿定稿"的人填进去的。S2 想自动化的正是这一步。裁定：S2 降级为"只写 `chains/_drafts/` 且写入前过双掩码"；若要写进正式方向目录，必须先把 `chains/_drafts/` 加入 `.gitignore` 并从历史里清除，否则**一律砍掉**。

**红线 2 —— `§2.3 第 3 条：从 CoT §3/§6 抽 3 行写回 memory`：有条件保留，但必须是结构性字段。**
`memory.py:68` 写前 `mask_flags`、`:107` 读时再掩，双保险已经够；风险在"抽 3 行"的自由文本可能带半掩码片段（`moectf{Y0u_…owhu}` 保留了 4+4 字符，对 24 字符的 flag 泄漏 8 字符信息量）。裁定：只允许把**枚举值**（如 `verdict=grounded`、`stalled_at=37`、`fail_reason=infra`）写回 memory，禁止任何来自 trace 的自由文本；且写入前串联 `tracing.mask_secrets()` → `memory.mask_flags()`。

**红线 3 —— CoT 目录不得进入任何 prompt 路径：保留，但必须变成可测试的硬约束。**
`logs/cot/` 天生被 `.gitignore` 的 `logs/` 覆盖（不会误提交），但"不会被读到"目前只是文字承诺。必须加一条静态断言测试：`grep -r "logs/cot" backend/` 只允许命中抽取脚本自身；再补一条行为测试：把一个假 flag 写进临时 `logs/cot/x.md`，调 `memory.digest("x")` 断言不返回它。

**红线 4 —— `_archive` 与"读 memory 原文"的既有代码路径：已缓解，但禁止模仿。**
`scripts/audit_traces.py:129-145 _memory_first_seen()` 直接 `read_text` 现役 memory 文件首行取时间戳，不 mask。它只取时间戳、不落盘，**可接受**；但它证明"读 memory 原文"的代码路径是存在的，新抽取器若 `glob("logs/memory/**")` 就会把 6 个现役明文文件吃进 CoT。裁定：抽取器**只允许读 `logs/trace-*.jsonl`**，`logs/memory/` 与 `chains/` 一律不读。

**红线 5 —— 半掩码串算不算泄漏：算"部分泄漏"，CoT 里只允许出现 `prefix{…}` 形态，不写掩码串本身。**
`memory.py:44-53 mask_flags()` 保留 prefix 与 body 首尾，这是给"下一轮还认得形状"用的，不是给归档文件用的。裁定：CoT 的"证据"段落只写"flag 已确认（`prefix{…}`）+ verdict"，不复制 `submit_flag` 的 `evidence` 全文；`audit_traces.py:148-239` 已经单独存了 grounded 判定，不需要在 CoT 里再存一份原文。

**红线 6 —— 跨 lane 明文传播（顺带发现，不在方案内但同属"下次会被读到"）。**
`backend/agents/solver.py:1425` 把 `self._findings = f"Flag found via {output.method}: {output.flag}"` 写成**明文**，`:1598 findings_summary=self._findings[:2000]` 直接透传；`backend/agents/swarm.py:150-155` 再把兄弟 lane 的 `findings_summary` 拼进 prompt，`:236-242` 还 `message_bus.post(..., [:500])`。同一题内这样传递是设计意图（同题同 flag），但：① 它让 `findings` 成为"flag 明文经过的第一个非 trace 位置"；② `swarm.py:164` 还会明文回 `ALREADY SOLVED — flag already confirmed: {flag}`。CoT 抽取器若把 `message`/`bump` 事件原文写进 md，会绕过 trace 掩码拿到明文（trace 里 `message` 已掩，但 `bump` 的输入文本不在 trace 里）。裁定：CoT 只从 trace 取数；若将来要记录 bump 输入，必须先过 `mask_secrets`。

**红线小结**：方案本身没有主动设计"把 flag 写进 memory/trace"，但它的两个消费端（S2 写 chain、§2.3 写回 memory）**方向是反的** —— 把已经掩过码的数据重新变成自由文本，再送进会被 git 跟踪或被下一轮读到的位置。这一条不修，P0 掩码做得再好也会被下游抵消。

---

## 4. 验收测试计划

原则：**全部离线**（不联网、不需要模型/凭证），沿用仓库既有的自跑式风格
（`scripts/test_*.py`：`check(name, condition, detail)` 累积 failures，`main()` 打印 `N/M checks passed`，返回码非 0 即失败；隔离用 `tempfile.TemporaryDirectory()` + 模块级路径重定向，参考 `scripts/test_memory_mask.py:30-42`）。**不要新造 pytest 体系**，`tests/` 目前只有 `conftest.py` 与 `test_selfchecks.py`。

### a) 正向测试：证明 CoT 被记录且可检索

脚本：`scripts/test_cot_index.py`

1. 在临时目录伪造一个 40 事件的 trace（`start` → 12×(`thinking`/`tool_call`/`tool_result`) → `update_plan` → `submit_flag` → `finish`），字段严格照 `backend/tracing.py:88-125` 的实际写法。
2. 跑索引器 → 断言：
   - `logs/cot/index.jsonl` 恰好 1 行，字段集 = `{code, model, started, steps, verdict, cot_path, sha1}`；
   - `cot_path` 指向的文件存在，行数 ≤150（方案 §2.4 的硬约束）；
   - 文件里至少出现 1 个 `### Step <N>` 思考块，且其中包含一条真实命令文本（证明不是空壳）；
   - **幂等**：连跑两次，两次产物的 sha1 相同（方案 §2.6 的"字节级相同"判据，保留）。
3. 检索断言：按 `code` 过滤索引，一次命中 ≤2s（阈值见下），且不需要遍历 810 个 trace。
4. 判据：`checks passed == checks total`（100%），退出码 0，全程无网络调用。

### b) 负向测试：证明不会泄漏 flag

脚本：`scripts/test_cot_mask.py`，五组用例，**全部用真实泄漏形态做 fixture**：

| 用例 | 构造 | 断言 |
|---|---|---|
| b1 未闭合 | fixture 串取 `logs/trace-2048...jsonl:71` 实录（`moectf{Y0u_…owhu}` 后跟明文 `moectf{Y0u_4re_a_2048_m4st3r!!!!`，无右花括号） | 掩码后输出里 `4re_a_2048` 不出现 |
| b2 截断切括号 | 在 1990/2000 字符边界处切断一个含 flag 的 args 串 | 输出不含"prefix + ≥8 连续 body 字符" |
| b3 JSON 转义 | flag 藏在 `{"evidence": "...flag{...}..."}` 的转义串里 | 同样被掩 |
| b4 消息事件 | `message` / `bump` 类事件原文含 flag | 同样被掩（覆盖红线 6） |
| b5 输出扫描 | 跑完索引后对整个 `logs/cot/` 做正则 `[A-Za-z][A-Za-z0-9_]{1,30}\{[^\u2026}]{4}` | **命中数 == 0** |

另加一条**静态隔离**断言（红线 3）：
- `grep -rn "logs/cot" backend/` 只命中抽取脚本；
- 把假 flag 写进临时 `logs/cot/x.md`，调 `memory.digest("x")`，断言返回值不含它。

判据：b5 命中数必须为 0（不是"≤N"），b1–b4 逐条 boolean。

### c) 对照组：没有该机制时的基线差异怎么测

**对照组 A（现状）= 原始 trace**：810 个文件 / 79.3 MB，平均 98 KB/文件。
**对照组 B（现状）= `scripts/cot_export.py` 单跑**：它已能渲染可读时间线但没有索引。

三个可量化指标，全部离线可测：

| 指标 | A（原始 trace） | B（cot_export） | C（保留项实现后） | 判据 |
|---|---|---|---|---|
| 定位"某题第几步开始空转"所需打开的字节数 | 全量 79 MB 或逐文件 grep | 1 个 md（~40 KB） | 1 行索引 + 1 个 md | C ≤ B ≤ A，且 C 的索引查询 ≤2s |
| 全量重建耗时 | 0（无需构建） | 实测计时 | 实测计时 | ≤120s（方案说 1–2 分钟，保留该阈值） |
| 产物总量 | 79 MB（只读，不新增） | 未测（目录不存在） | 实测 | ≤12 MB（方案 §2.5 的 +11~12 MB，保留） |

**plan_guard 的对照必须重做**（方案 §2.6 的实验设计不成立）：
- 现方案把"A 的 CoT 卡点注入 B"当作 `plan_guard` 的 A/B，变量不对应；
- 改为三臂，同一批 24 道 `steps>=60` 的题：`plan_guard=off` / `shadow` / `on`；
- **只比较** `tool_rejected` 计数、`update_plan` 调用次数、`steps` 分布；
- **不比较解出率**（n=24 且方案自己承认历史 n=7 不能当因果），解出率只记录不判定；
- 判据：shadow 臂必须产出 ≥1 条 `tool_rejected`/run 才说明探针生效；`on` 臂必须证明"6.1% 正常短计划未被误杀"（人工抽 10 条被判空的计划复核）。

---

## 5. 与现有机制的重复度

方案最大的问题不是"想法错"，而是**它把已有的三件事当成要新建的一件**。逐一对账：

| 方案主张 | 已有实现 | 结论 |
|---|---|---|
| 抽取器自己做 grounded/ungrounded/scope/stale/fast 判据（§2.2 step 2） | `scripts/audit_traces.py:148-239 analyse_trace()` 已实现五类判据，`:86-90` 已给 verdict | **不要重写判据**。C3 只调用、只渲染。注意 `audit_traces.py:104-114` 是全量读内存，不是流式 |
| 抽取器自己做"payload/evidence/失败分支/结果头部"（§2.2 step 3） | `scripts/harvest_chain.py:195-277 collect_facts()` 已产出 `payload/evidence/setup/failures/result_heads`，`TraceFacts` 数据类现成 | **直接 import**。方案引用的 `backend/harvest_chain.py` 路径不存在，实为 `scripts/harvest_chain.py:195` |
| 抽取器自己做可读时间线（§2.1 事件取舍表） | `scripts/cot_export.py:75-144 render()` 已做 thinking/tool_call/tool_result 三件套 + `_clip_block` 保头尾 | **复用 `_clip_block` 与整体 render 骨架**；C3 只加 batch 目录与索引行 |
| 抽取器自带"三层掩码"（§2.2 step 4） | `backend/tracing.py:36-54 mask_secrets()` + `backend/memory.py:44-53 mask_flags()` 已是两层，且 `:107` 读时再掩 | 第三层是重复。**真正要做的是修 O2 的掩码顺序，不是再加一层** |
| C1/C4/O5 认为需要"统一"三套停滞信号 | `backend/metrics.py:24-42 action_key`、`backend/loop_detect.py:32` 精确签名、`backend/progress.py:82 OutputLedger.seen()` 三套并存 | 现阶段**只修 `metrics.py:18` 的 `cd` 正则 bug**；"统一"没有消费方，属过度设计 |
| O7 抱怨"抽取产物过剩、0 晋升" | `chains/_drafts` 79 篇 / 正式 11 篇；`scripts/harvest_chain.py:1-11` 明确"草稿等人工定稿" | 不是抽取产能问题，是**定稿成本**问题（人工 20 分钟/批）。自动化晋升会踩红线 1 |
| 已有"成品"能代替 CoT（`writeup.py`） | `backend/writeup.py:86-96`：`thinking` 只留 `text[:220]`（:91）、`tool_result` 只留 300 字（:89） | 两者不重复：writeup 是**交付物**（给用户看结论），CoT 是**工作材料**（给下一批做归因）。但 writeup 的 220 字证明"推理在产品里基本丢失"，这正是 O6 的另一半动机 |
| 方案要新建"第 9 个存储" | 现有：trace / memory / chains/drafts / chains 正式 / skills / knowledge / writeups / failures = 8 类 | `logs/cot/` 被 `.gitignore` 的 `logs/` 覆盖 → 它实质是**临时缓存**，不是存储。方案的"唯一索引入口"承诺要打折：机器清理即失，重建需全量重跑 |
| `audit_traces.py` 的既有小毛病（顺带） | `:63 _MASKED_FLAG` 定义后未使用（死代码）；`:135 except OSError, IndexError:` 是 PEP 758 无括号语法，本机 Python 3.14.10 接受、`ast.parse`/`py_compile` 均通过，但 **Python ≤3.13 会 SyntaxError** | C3 若要 `import audit_traces`，等于把这个定时炸弹带进抽取器；建议先改回 `except (OSError, IndexError):` |

---

## 附：本次审核对方案文档的事实纠错清单

给主 agent 合并时直接用，不必再回头翻方案：

1. `backend/harvest_chain.py` **不存在** → `scripts/harvest_chain.py:195`。
2. `logs/cot/` 不存在（`scripts/cot_export.py` 从未运行），方案 §O7 的"产物过剩"应表述为"脚本存在但零次运行"。
3. 方案 §2.1 的 `tool_result 17344 条 / 17.9 MB` 与我实测（810 个 trace / 79.3 MB 总量）量级不符，需复核；不影响结论。
4. `audit_traces.py:63` 的 `_MASKED_FLAG` 是死代码，方案称"复用其掩码口径"不成立。
5. `audit_traces.py:104-114` 是全量读入内存，方案 §2.2 称"流式解析"属于新写，不是复用。
6. `memory.digest` 注入点 `solver.py:981-984` —— 方案说的 983 行**准确**。
7. `plan_guard` 全库 off：`config.py:179` 确认；`tool_rejected` 全库 0 次确认。
8. 方案 §2.6 的 A/B 把"注入卡点提示"当成 `plan_guard` 的对照，变量不对应，实验设计必须重做（见 §4c）。
9. 失败语料的 infra 占比实测 80%（20/25），方案说 84%，差 1 条。
10. `logs/memory` 现役 279 个（方案说 283），`_archive` 10 个。
