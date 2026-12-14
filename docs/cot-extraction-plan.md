# CoT 提取与记录方案（提炼者产出 · 2026-11-18）

> 输入材料：`AGENTS.md`、`docs/SESSION-HANDOFF.md`、`docs/optimize-review-2026-11-17.md`、`docs/cheat-audit-2026-11-16.md`、`docs/arena-lessons-2026-11-17.md`、`docs/subagent-lifecycle-plan.md`；
> `backend/{tracing,metrics,loop_detect,progress,memory,plan,config,agents/solver,round_runner}.py`、`scripts/{cot_export,cot_report,harvest_chain,failures_report,tsec_run,audit_traces}.py`；
> 全量 **805 个 `logs/trace-*.jsonl`（75 MB）** + `logs/memory/*.md`(283) + `logs/failures/*.json`(25) + `chains/`(11 正式/79 草稿) + `writeups/`(70)。
> 本文所有数字都是按 trace 现算的，复现命令见 §4。**没有引用任何二手结论。**

---

## 0. 三句话结论

1. **最值钱的发现**：长跑题的失败几乎全是"不写计划"造成的。按跑长分层后，≥60 步的题里 `plan<15 步` 解出 **23/46 = 50%**，`从不计划` 解出 **2/47 = 4%**（12.5×）；20–60 步段是 **71% vs 28%**。而 `plan_guard` 在所有实跑里是 `off`（`backend/config.py:179`，`.env` 无覆盖），`tool_rejected` 事件全库 **0 次** —— 这个闸门从来没执行过一次。
2. **最便宜的修**：`backend/tracing.py` 是**先截断再掩码**（`:114` 内存里切 2000，`:93-94` 才 `_mask_value`），已确认 `logs/trace-2048_master-deepseek-flash-20261113-105128.jsonl:71` 的 `thinking` 字段里**明文躺着真实 flag** `moectf{Y0u_4re_a_2048_m4st3r!!!!`（模型没写右花括号，`_FLAG_RE` 匹配不到 → 漏掩）。同一个 run 的 submit args 是掩好的 `moectf{Y0u_…owhu}`，证明开关是开的、是正则漏了。改 5 行。
3. **CoT 方案的核心机制**：不新建第 9 个存储。新增 **`scripts/cot_index.py`（~150 行，纯本地 0 token）** + **`logs/cot/index.jsonl`（一行一 run）** + **`logs/cot/<batch>/<code>.md`（≤150 行/run）**，把已有 8 个存储统一成"一份原始证据 + 各自的投影"。抽取对 805 个 trace 全量跑一次约 **1–2 分钟、+12 MB 磁盘、0 token**；真正的成本是人工归因 20 分钟/批。

---

## 第一部分 项目优化意见（7 条，按性价比排序）

| # | 问题一句话 | 证据强度 | 改动量 | 优先级 |
|---|---|---|---|---|
| O1 | 长跑题不写计划 → 解出率 4% vs 50%，而闸门从未开启 | 805 trace 分层统计 | ~30 行 + 1 个配置 | **P0** |
| O2 | 先截断后掩码 + 正则要右括号 → 明文 flag 进 trace | 已抓到现场 | ~5 行 | **P0** |
| O3 | `round_runner` 的 trace 链接恒为空字符串 | 根因已定位 | 1 行 + 回填 | P1 |
| O4 | 失败语料 84% 是 infra 噪声，归因表等于没归因 | 25/25 逐条查过 | ~60 行 | P1 |
| O5 | 三套"停滞/重复"信号互相矛盾且都测错对象 | 全库量化 | ~40 行 | P1 |
| O6 | thinking 源头截断 2000 → 23% 的推理缺后半段 | 3761/16383 | ~10 行 | P2 |
| O7 | 抽取产物过剩、消费端为零（79 草稿 0 晋升） | 目录盘点 | 本文第二部分 | P2 |

---

### O1 计划闸门从未生效，而"不计划"是长跑题第一死因（P0）

- **问题**：`plan_guard` 默认 `"off"`（`backend/config.py:179`），`.env` 只覆盖了 `TRACE_MASK` 和 `CTF_MODEL_CHAIN`，**没有任何 PLAN_GUARD 覆盖**；`plan_gate()`（`backend/agents/solver.py:303-328`）只在 `plan_guard in ("shadow","on")` 才起效 → 805 个 trace 里 `tool_rejected` 事件 **0 次**，闸门一次没跑过。
- **证据**（自算，按跑长分层消掉短题选择偏差）：
  - 步数 20–60（n=221）：首个 `update_plan` 在 <15 步的 run 解出 **64/90 = 71%**，从不计划的 **30/108 = 28%**；
  - 步数 ≥60（n=102）：**23/46 = 50%** vs **2/47 = 4%**；
  - 全库：228/805 有 `update_plan`，首次计划步数中位数 11，**第 6 步前建计划仅 7/805**（7/7 解出，样本小，只作方向不作因果）。
  - 反向证据（很重要，防止误判）：`repeat_max` 最高的两个 run 都解出来了 —— `logs/trace-b-01-deepseek-flash-20261117-085650.jsonl` step100 `repeat_max=75` 却 `finish=flag_found`（$0.1632）；`logs/trace-e3-04-...-20261117-153108.jsonl` `repeat_max=62` also `flag_found`。所以**不能**拿"重复多"当失败判据，只能拿"没计划"。
- **建议改法**（三步，每步都可独立回滚）：
  1. `PLAN_GUARD=shadow` 跑一批：只在 `tracer.event("tool_rejected", …)` 记录"此刻会拦哪一步"，不改行为（当前这个事件名已经存在，`solver.py:509` 附近）。
  2. 加 `plan_guard_max_rejects`（默认 2）。现在 `self._plan_rejected` 是 bool（`solver.py:301`、`:314`），**整场只拦一次** → 拦一次后模型写个空壳计划就永久放行。
  3. 把 `plan.is_empty()`（`solver.py:316`）换成**质量闸**：`hypothesis` 去空白后 <25 字符、或不含任何"前序 tool_result 里出现过的 token"（IP/路径/参数名）→ 视为空计划。基线：326 条 hypothesis 里 20 条（6.1%）<25 字符，中位 62 字符。
- **预期收益**：若因果成立且只兑现一半，≥60 步题解出率 4%→27%，按 102/805 的长跑题占比折算 ≈ **每批多解 8–15 题**（TSec 63 题批次当前 32 解出）。
- **成本**：shadow 阶段 0 token 增量；`on` 阶段每次拦截多一轮 thinking（约 3–5K tokens），按每批 20 次触发 ≈ **+0.1M tokens/批**。代码 ~30 行 + 1 个配置项 + 离线单测。
- **风险**：中。拦 bash 会让"卡在最后一步"的 run 空转；历史上出现过循环注入导致长跑烧 token 的事故，**必须**同时上限 `max_rejects`，并对 `submit_flag`/`update_plan` 永不拦截（现有注释已写明，`solver.py:308-310`）。另：因果可能是反向的（"会计划的模型本来就强"）→ 验收必须 A/B（§2.6）。

---

### O2 先截断后掩码 + 正则要求右花括号 → flag 明文落盘（P0，合规问题）

- **问题**：`SolverTracer.thinking()` 先 `text[:2000]`（`backend/tracing.py:114`），`tool_result()` 先 `result[:MAX_RESULT_CHARS]`（`:105`），`_write()` 里才 `_mask_value(payload)`（`:93-94`）。于是：(a) 被截断打断的 flag 不闭合；(b) 模型自己写 flag 时不写右花括号（很常见，它在推理里念 flag）——两种都让 `_FLAG_RE`（要求 `}` 收尾，`tracing.py:36-44`）匹配失败，**原文落盘**。
- **证据**：`logs/trace-2048_master-deepseek-flash-20261113-105128.jsonl:71` 的 `thinking.text`（1287 字符）含 `moectf{Y0u_4re_a_2048_m4st3r!!!!"` 明文；同文件 `:73` 的 `tool_call.args` 是 `moectf{Y0u_…owhu}`（已掩）。同一 flag、同一 run，一个漏一个没漏。风险窗口量化：4240 个撞上限的 `text`/`args` 字段里有 **14 个**尾部带未闭合 flag 前缀。
- **建议改法**：① 先 mask 再 truncate（把截断挪进 `_write`，mask 后切）；② `_FLAG_RE` 补一条"未闭合"分支：`[A-Za-z0-9_]{3,20}\{[^}\n]{4,}$` → 掩成 `前缀{xxxx…`；③ `thinking`/`tool_result` 加 `truncated: bool` 字段，让下游知道"这里不是原文"。
- **预期收益**：消除明文 flag 落盘（`AGENTS.md` §3 精神 + 后续 trace 可外发/共享）；顺带修掉"截断后掩码"的整类问题。
- **成本**：~5 行 + 1 个离线单测（构造"flag 被切在中间"的输入，断言输出无明文）。
- **风险**：低。mask 后截断会让长文本长度略短（不影响语义）；`chars` 字段已单独记原始长度，不受影响。

---

### O3 `round_runner` 写的 trace 链接恒为空，按 run 汇总的工具全都丢 trace（P1）

- **问题**：`backend/round_runner.py:783` 写 `trace=str(getattr(entry, "log_path", "") or "")`，但 `entry` 是 `results[name]` 这个 **dict**（`solve_one` 里只存了 `{"flag":…, "status":…}`）→ `getattr` 恒为 `""`。`log_path` 字段本身是好的（`backend/solver_base.py:29`；`backend/agents/solver.py:1601`、`codex_solver.py:544`、`claude_solver.py:378` 都会填）。
- **证据**：`logs/runs/20261118-165657/state.json` 里 3 道 solved（unipickle / Poop Challenge / Pretty Delicious Food）**全部 `"trace": ""`**；而 `scripts/tsec_run.py:175` 写的是 `"trace": result.log_path`（正确）→ 同一仓库两套写法，只有后者能用。
- **建议改法**：`results[name] = {"flag": …, "status": …, "log_path": getattr(result, "log_path", "")}`，再把 `:783` 改成 `str(entry.get("log_path") or "")`；补一个一次性回填脚本，按 `(code, model, started±5min)` 唯一匹配时回填历史 `logs/*-run-*.json`（149 个）里为空的 trace。
- **预期收益**：`scripts/cot_report.py`、`harvest_chain.py`、`audit_traces.py` 对 `logs/runs/` 可用（现在只能喂 `tsec-run-*.json`）；CoT 索引能覆盖非 TSec 平台。
- **成本**：3 行 + ~40 行回填脚本，跑一次 ~10 秒。零 token。
- **风险**：低。回填只在唯一匹配时写；不唯一就留空并记 `ambiguous`。

---

### O4 失败语料 84% 是基础设施噪声，归因表等于没归因（P1）

- **问题**：`scripts/tsec_run.py:151-181 write_failure()` 不分青红皂白把任何失败写进 `logs/failures/<code>.json`，`findings` 还要 `[:600]`（`:169`）。于是 503/429 这种"根本没开始跑"的失败和"跑了 128 步方向错了"的失败混在一起。
- **证据**：`logs/failures/*.json` 25 条里 **21 条 `status=error` 且 `steps=0`**，`findings` 是 `"Error: status_code: 503, model_name: …"`（131 字符，12 条**逐字节相同**）；真正跑过的只有 b-02(29 步)、c-02(116)、c-09(67)、drupal(27)、e2-04(128)。`e2-04` 的 `findings` 正好 600 字符 = 被截断。`scripts/failures_report.py:104-143` 会把 21 条 error 打头 → 输出"停因：error×21"，主题分布被噪声主导。
- **建议改法**：在 `write_failure` 里加 `classify_failure(status, steps, findings)`：`steps==0 and re.search(r"status_code: (429|5\d\d)", findings)` → `infra`，写 `logs/failures/infra/`；`failures_report.py` 的 `THEMES` 只吃 `solver` 类。同时把 `findings` 上限从 600 提到 2000（或改成"首 800 + 尾 400"）。
- **预期收益**：归因信噪比从 4/25 提到可用；下游"下一批选哪几题"不再被 503 误导。这是 CoT 方案 S1 场景的**前置条件**，不修则 S1 的输出一半是假的。
- **成本**：~60 行（含分类函数 + 报表过滤）+ 10 行离线测试。零 token。
- **风险**：低。infra 仍计数、仍可查，只是不进主题归因。

---

### O5 三套"停滞/重复"信号互相矛盾，而且都在测错对象（P1）

- **问题**：三个检测器各用一套签名，谁也没命中真实病理。
  - `LoopDetector.check()` 用 `f"{tool}:{json.dumps(args,sort_keys=True)[:500]}"` **精确字符串**匹配（`backend/loop_detect.py:30-32`，window=12/warn=3/break=5）→ 全库 `loop_break` 只有 **4 次/1 个文件**。
  - `metrics.action_key` 做归一化（`backend/metrics.py:35-41`），但 `_CD` 正则 `r"^\s*cd\s+\S+\s*(?:&&|;)\s*"`（`:18`）匹配不到 `cd /challenge/workspace 2>/dev/null; …`（`\S+` 吃完路径后遇 `2>` 没有 `&&`/`;`）→ 切成 3 个词 `cd /challenge/workspace`，不满足 `len(words)<3` 的 `bash:nav` 条件（`:21`），最终 key 全是 `bash:cd /challenge/workspace`。**全库 21779 次调用里 1535 次（7.0%）是这种伪影**；最重的：`trace-b-01-...-085650.jsonl` 78/105=74%、`trace-e2-02-...-20261115-214316.jsonl` 31/41=76%、`trace-b-03-...-092141.jsonl` 52/74=70%。
  - `ProgressTracker`（`backend/progress.py`，`stall_limit=18`）的 `stalled` 只在"靶机侧无新行"时累加 → 全库 `stalled` 仅 **25 次/18 文件**，三条最病的长跑 trace 里 **0 次**，而它们的 `metrics.fresh_ratio` 已掉到 0.167–0.083（12 窗口只剩 1 个 distinct key）。`should_abort()` 要求 `steps>=12 and stalled>=18`，全库最大 stalled 事件只有 25 → `stall_abort` **0 次**，也是死代码。
- **建议改法**：① 修 `_CD` 为 `r"^\s*cd\s+\S+\s*(?:2>\S*\s*)?(?:&&|;|\|\|)\s*"`，并把裸 `cd` 单独记 `bash:cd`（不进 repeat 计数）；② 统一签名：`loop_detect` 直接复用 `action_key`，再叠一个"语义签名"（去数字/IP/临时路径），窗口 12 内 ≥5 → `break`；③ `stalled` 判据补一条"`last_target_side_step` 距当前 ≥10 步"，让"能连通但一直无效探测"也计入。
- **预期收益**：循环闸门从"4 次/10 天"变成可触发；`repeat_max` 不再虚高（b-01 的 75 有 74% 来自同一个 cd 前缀），指标重新可解释。
- **成本**：~40 行 + 单测。零 token。
- **风险**：中。改 `stalled` 语义会联动 `should_abort`（`stall_limit=18`）→ 可能把 445 步的长跑题提前掐死。必须先 `shadow` 只记不 abort 跑一批，确认不会误杀 ≥60 步且最终解出的 run（这批有 102 个，样本足够）。

---

### O6 thinking 在源头被切到 2000 字符，23% 的推理缺后半段（P2）

- **问题**：`backend/tracing.py:114` `text[:2000]` 写死；而 `tool_result` 已经有可配的 `CTF_TRACE_RESULT_CHARS`（默认 32000，`:27`），thinking 没有对应开关。
- **证据**：16383 个 `thinking` 事件里 **3761 个（23.0%）长度正好 2000**；按日 11-12 683、11-15 639、11-16 895、11-17 642，**11-18 仍有 10 个**。`tool_call.args` 撞 2000 的 471/21754（2.2%，可接受）。
- **建议改法**：加 `CTF_TRACE_THINKING_CHARS`（默认 8000）；事件里补 `chars`（原始长度）与 `truncated`（bool），与 `tool_result` 的 `chars` 字段对齐（`:106` 已有先例）。
- **预期收益**：CoT 归档才有"完整推理"可复盘；当前 23% 的样本只能看到开头。
- **成本**：磁盘增量 ≈ 3761 × 6KB ≈ **23 MB/全量历史**，单批 63 题 ≈ **1.7 MB**；渲染慢一点。零 token。
- **风险**：低，但**必须与 O2 一起改**（mask-before-truncate），否则放大明文落盘面。

---

### O7 抽取产物过剩、消费端为零（P2，这是第二部分要解决的）

- **问题**：机器一天能产出的"套路"远超人工能消化的量，于是全堆成死库存。
- **证据**：`chains/_drafts/` **79 篇**（11-13 起：11-13 10、11-15 5、11-16 8、**11-17 一天 56 篇**）vs 正式 `chains/<方向>/` **11 篇**，全部写于 11-12/11-13 → **11-13 之后 0 晋升**；`backend/chains.py:133` 明确写 `_drafts` 是"machine-written skeletons"，不进 prompt、不被 selector 选中。`scripts/cot_export.py`（185 行，能渲染 thinking）**从未运行过 —— `logs/cot/` 目录不存在**。`writeups/` 70 篇，但 `backend/writeup.py:91` 只取 `thinking[:220]` 字符 → 成品里根本没有推理。
- **建议改法**：不扩产能，**建检索与排序**：`logs/cot/index.jsonl` 一 run 一行，按 `(status, steps, grounded)` 出 top-K 清单，人工只审 top-3/批（详见第二部分）。
- **预期收益**：79 篇草稿从死库存变成每批 3 条可晋升候选；`writeups` 可改为读 CoT md 而不是 220 字符摘要。
- **成本**：`scripts/cot_index.py` ~150 行，无 LLM；一次性回填 805 个 trace ~1–2 分钟。
- **风险**：索引与 trace 不同步 → 用 `sha1(trace)[:16]` 做幂等指纹（跑两次 index 字节级相同）。

---

## 第二部分 思维链提取与记录方案

**设计原则**：CoT 的唯一目的是"让下一次解题变好"，不是留档。所以每个字段都必须能回答一个决策问题（该不该重跑这题 / 这条路径能不能固化成 skill / 这个计划是不是假的）。**不建第 9 个存储**——`logs/cot/` 是"原始可复盘证据"这一层，其他 8 个存储都是它的投影。

### 2.1 采什么（事件取舍）

全库事件分布（805 trace）：`tool_call` 21750、`tool_result` 21664、`thinking` 16380、`model_response` 8540、`plan_injected` 1487、`message` 1455、`metrics` 538、`plan_nudge` 410、`budget_checkpoint` 204、`stalled` 25、`loop_break` 4、`tool_rejected` 0。

| 事件 | 处置 | 理由 / 具体剪法 |
|---|---|---|
| `start` | **入**，做 header | 含 `challenge/model/category/difficulty/value/profile/compact_window`，是唯一可靠的元数据源 |
| `thinking` | **入，主体** | 每 run 只留 ≤12 段；按"与上一段 diff 最大 / 紧跟工具失败 / 紧跟计划改写"挑；单段 ≤1200 字（源头已 2000 截断，见 O6） |
| `tool_call` | **入**，只留 `tool` + `command` 首行 | args 撞 2000 的 471/21754；`bash` 只留第一条命令，长 payload 留首 200 字符 + `len` |
| `tool_result` | **入**，头部 12 行 + 命中窗口 | 17344 条、17.9 MB、median 437 字符。命中窗口 = 含 `flag`/`error`/`denied`/`200 OK`/`uid=`/新 IP 的行，最多 6 行；其余整段丢 |
| `update_plan` 的 `args` | **入，全量** | 每 run ≤4 次（全库 360 次），是无正文计划事件之外**唯一**的计划快照 |
| `plan_injected` / `plan_nudge` | **只入计数 + 首次 step** | 事件本身只有 `ts`+`step`（`solver.py:716`、`:722` 发的 `{"ts":…,"type":"plan_injected","step":15}`），1487 次全是空壳 → 想复盘"回注了什么"必须补正文（候选 C6） |
| `plan_ruled_out` | **入** | 27 次，死路清单，直接可读 |
| `flag_confirmed` / `submit_flag` | **入，含 evidence 全文** | 这是 grounded 判据的唯一来源（`audit_traces.py:174-188` 靠它反查） |
| `stalled`/`loop_break`/`tool_rejected`/`stall_abort`/`target_down`/`bump` | **入，一行一条** | 判据事件，用来做"检测器有没有在该触发时触发"的对账 |
| `metrics` | **入，成表** | 538 次，每 10 步一条：`step/fresh_ratio/repeat_max/distinct/has_plan/hypothesis/ruled_out/evidence/todos` |
| `usage` | **只入最后一条** | 371 个 trace 有；input 合计 315.4M、output 6.84M，中位 191.8K/6.1K |
| `model_retry`/`provider_failover`/`key_rotated`/`output_retry`/`context_compacted`/`context_rebuilt` | **汇总成一行 infra 计数** | 74/2/—/7/55/438 次；单个事件无信息量，但"这批有多少次 failover"要能一眼看到。`context_rebuilt` 438 次却只在 2 个文件 → 单独标异常 |
| `skill_hint`/`use_skill`/`use_chain`/`check_findings`/`recall`/`remember` | **只入 tool 名 + 名字参数** | 720/290/94/189/284/312 次；内容进正文会淹掉推理 |
| `error` | **入，首 400 字符** | 154 次，失败归因要 |
| `web_fetch`/`web_search` 结果 | **不入正文**，只记 URL/query | 99 次；正文是外部噪声，审计只需要"查过什么" |
| `message`（模型旁白） | **只在非空且与上一条不同时入** | 1455 次，大量重复；它是"给用户的话"不是"推理" |
| `view_image` 的二进制 / base64 块 / `nc` 原始字节 | **丢** | 纯噪声，且是体积大头 |

**噪声清单（明确丢）**：重复的 `ls`/`pwd`/`cat` 输出、base64 blob、图片字节、`nc -v` 的 banner、`pip install` 的滚屏、以及**所有 `tool_result` 里长度 >4000 且不含判据关键词的前 2000 字符之后的部分**。

### 2.2 怎么抽（`logs/trace-*.jsonl` → 结构化记录）

**一条命令、纯本地、零 LLM、可重入：**

```pwsh
.\.venv\Scripts\python.exe scripts\cot_index.py --since 2026-11-01 --out logs\cot
```

管道分四步（全部在 `scripts/cot_index.py`，约 150 行；**复用现有代码，不重写**）：

1. **流式解析**：逐行 `json.loads`，不整文件读入（有 121 个 >200KB 的 big trace）。按**事件顺序**维护 `pending_calls` 队列做 `tool_call` ↔ `tool_result` 配对 —— **不能按 `step` 排序**：并行调用会让事件顺序非单调（`b-02` 实测：step1/step2 的 call 都出现后，才来 step1 的 result）。
2. **复用而非重写**：渲染用 `scripts/cot_export.py` 的 `_clip_block()`；死路/指纹/payload 用 `scripts/harvest_chain.py` 的 `collect_facts()`（`:195-277`）；`grounded`/`verdict`/`stale` 直接 import `scripts/audit_traces.py` 的 `analyse_trace()`（`:148-239`）与 `_memory_first_seen()`（`:129-145`）→ **保证索引与审计口径永远一致**（这也是 §2.6 的验收判据）。
3. **去重**：同一 `(code, model, sha1(trace)[:16])` 只入一次；同题多次 run 全部保留，但 index 里给 `best_run`（`grounded=true` 且 `steps` 最小）。全库 805 个 trace 其实只有 **352 个不同的 `(challenge, model)` 组合、125 个 code 前缀** → 平均每题每模型 2.3 次重跑，天然有大量重复，不去重索引会立刻膨胀 2 倍以上。
4. **掩码（三层，必须都做）**：
   - 源头：`TRACE_MASK=1` 已生效（`tracing.py:36-44` 掩 `_JWT_RE/_SK_RE/_AK_RE/_SESSION_RE/_FLAG_RE`）；
   - 抽取器：对输出文本再跑一遍同一套正则（幂等），并**补一条未闭合分支**（见 O2）；
   - **memory 段绝不进 CoT 正文**：`logs/memory/c-02.md` 首行就有明文 `flag{e8893ef3-…}` —— 只允许记"memory 有 N 行、首见时间"，不允许贴内容。

**输出格式**

`logs/cot/index.jsonl` —— 一行一 run，字段固定（供 `grep`/`jq`/pandas）：

```json
{"code":"c-02","platform":"tsec","model":"deepseek-v4.1-flash","trace":"logs/trace-c-02-...jsonl","sha1":"9f2ab1c4de77a012","status":"flag_found","steps":116,"cost_usd":0.0521,"started":"2026-11-18T10:15:26","planned_at_step":11,"plan_revisions":4,"first_target_step":7,"grounded":true,"verdict":"OK","stalled_events":0,"loop_breaks":0,"repeat_exact_max":2,"thinking_chars":84210,"thinking_truncated_events":5,"submit_evidence":"...","cot_path":"logs/cot/tsec-20261118/c-02-deepseek-v4.1-flash-20261118-101526.md","memory_lines":37}
```

`logs/cot/<batch>/<code>-<model>-<stamp>.md` —— 每 run ≤150 行，六节固定骨架：

```markdown
---
code: c-02  platform: tsec  model: deepseek-v4.1-flash
status: flag_found  steps: 116  cost_usd: 0.0521  grounded: true
planned_at_step: 11  plan_revisions: 4  first_target_step: 7
---
## 1 元数据与结果      # start 事件 + finish + usage 一行
## 2 时间线            # 按事件序，T+step；每条 [think]/[call]/[out hit]
## 3 计划轨迹          # 每次 update_plan 的 hypothesis 与 ruled_out 增量，标"第 n 次改写"
## 4 判据与证据        # submit_flag 的 evidence + grounded 反查命中的 tool_result 序号
## 5 检测器对账        # stalled/loop_break/metrics 表；"该触发却没触发"的步号
## 6 一句话归因        # 规则生成：卡点=…；最后有效动作=…；缺的一环=…
```

### 2.3 怎么存（布局与索引，以及和现有 8 个存储的关系）

```
logs/cot/
  index.jsonl                      # 一行一 run；唯一索引入口
  tsec-20261118/                   # batch = <平台>-<批次日>
    c-02-deepseek-v4.1-flash-20261118-101526.md
  _reviewed/                       # 人工/agent 审过、且已晋升到 chains/ 的，移到这里
```

| 存储 | 定位 | 与 CoT 的关系 |
|---|---|---|
| **`logs/cot/`**（新） | **原始可复盘证据**，机器生成、不手改、一 run 一份 | 本方案新增的**唯一**目录 |
| `logs/trace-*.jsonl` | 原始事件流（75 MB，机器可读） | CoT 的**上游**；CoT 是它的可读投影，trace 永不删 |
| `logs/memory/<code>.md` | ≤12000 字符、进 prompt 的摘要（`DIGEST_CHARS=2200`） | 从 CoT §3/§6 抽 3 行写回；**反向不读**（memory 有明文 flag，不进 CoT 正文） |
| `chains/_drafts/<slug>.md` | 机器写的套路骨架（79 篇） | `harvest_chain.py` 的产出；**CoT 是它的输入**，但不改它的格式 |
| `chains/<方向>/<slug>.md` | 人工审过的套路（11 篇） | 晋升门：**只从 `logs/cot/_reviewed/` 出**，且必须带 CoT 链接 |
| `skills/<方向>/<slug>.md` | 跨题指令（16 篇） | 从 chains 晋升，一级一级来，不跳级 |
| `knowledge/<cat>.md` | checklist | 不动 |
| `writeups/<方向>/*.md` | 给人看的成品（70 篇） | 可改成读 CoT md 重渲染（现在 `writeup.py:91` 只取 220 字符 thinking） |
| `logs/failures/<code>.json` | 失败判定（25 条） | index 里 `status != flag_found` 子集的 30 行投影；**先修 O4** 否则一半是 503 |

一句话：**CoT 是唯一存"完整推理"的地方，其他都是它的投影；能省掉的目录一个都不加。**

### 2.4 怎么用（3 个消费场景，输入 → 输出）

**S1 失败归因（最省钱，先做）**
- 输入：`logs/cot/index.jsonl` 里 `steps >= 40` 且未解出 —— 全库共 **115 个 run / 64 个不同 code**（cancelled 105、gave_up 9、target_down 1）。**按 code 去重后每批只审 12 条**，不是一次审完。
- 输出：一张 12 行表 —— `code | 卡在第几步 | 最后一次 hypothesis | ruled_out 条数 | 最后 10 步有没有 target 侧输出 | 一句话卡点`；再聚成 3 类：**①无入口 ②入口对但 payload 错 ③多 flag 卡在下一跳**。
- 成本：0 token（纯规则）；人工 20 分钟/批。治的是"下一批该重跑哪几题、该给哪类题加时间盒"。
- 依赖：O4 必须先修，否则 §4 的"卡点"一半是 503。

**S2 成功路径 → chain/skill（只推 top-3）**
- 输入：index 里 `grounded=true and status=flag_found and steps <= 40` 且 `code` 不在现有 chains。
- 输出：`chains/_drafts/<code>.md`（`harvest_chain.py` 已会，`--latest N --status solved`）+ **3 条**候选 skill 六件套（见 §3）；每批只推 3 条，防止 79 篇变 200 篇。
- 成本：0 token；审阅 1 条约 10 分钟。治的是"11-13 之后 0 晋升"。

**S3 假计划检测（PLAN_GUARD=on 之后必须同时上线）**
- 输入：该 run 所有 `update_plan` 的 args + 每个计划步之前累积的 `tool_result` 文本。
- 输出：`fake_plan: true`，当且仅当 **(a)** `hypothesis` 去空白后 <25 字符，或 **(b)** `hypothesis` 不含任何"前序 tool_result 里出现过的 token"（IP / 路径 / 参数名；用 `progress.OutputLedger.seen()` 现成能力），或 **(c)** 连续 3 次 `update_plan` 的 hypothesis 去重后未变。
- 基线（说明阈值有依据）：326 条 hypothesis 里 20 条（6.1%）<25 字符；**当前全库 (c) 命中 0 例** —— 所以现在的主要矛盾是"不计划"（O1），不是"假计划"；S3 是为了在闸门开启后**防止模型学会写空壳计划**，属于配套的对抗监控，不是当前热点。
- 成本：0 token，~30 行规则。

### 2.5 成本（量级）

| 项 | 量级 | 算式 |
|---|---|---|
| 抽取 CPU | **1–2 分钟/全量**，<10 秒/63 题批 | 75 MB JSONL 流式解析，纯 Python |
| 抽取 token | **0** | 全本地规则，无 LLM |
| 磁盘（index） | **~1 MB** | 805 行 × ~1.2 KB |
| 磁盘（CoT md） | **~10 MB / 805 run**，**~0.8 MB / 63 题批** | 12 KB/run |
| 磁盘（O6 的 thinking 提到 8000） | **+23 MB / 全量历史**，**+1.7 MB / 批** | 3761 个截断事件 × 6 KB |
| 磁盘占比 | 现有 `logs/` 约 75 MB trace + ~10 MB 其他 → 新增 **<15%** | — |
| 可选 LLM 归因 | **72 K tokens / 批** | 只对 30 条失败样本：30 ×(2 K in + 0.4 K out)；flash 价 <$0.02 |
| **真实成本** | **人工 20 分钟/批** | 这才是瓶颈；所以 S2 限 top-3、S1 出 12 行表 |

对比参照：一次 TSec 63 题批的 input 合计就有 **315 M tokens**（371 个 trace 的 `usage` 累加）、单题最大 13.76 M（`logs/trace-e2-04-deepseek-flash-20261116-210201.jsonl`）。**CoT 方案的成本比它小 3–4 个数量级，可以忽略；真正的风险是没人看，所以一切设计围绕"输出必须短"。**

### 2.6 验收（对照组 + 判据）

**A/B 设计（1 批即可，省钱版）**
- 从 index 选 **12 道历史 `steps>=60` 且未解出**的题（全库 102 个 ≥60 步的 run 里筛）。
- 组 A（对照）：照旧跑，不注入任何东西。
- 组 B（处理）：同 12 题，**只做一件事** —— 把 A 的 CoT §6"卡点"一行，用**现有的** `plan_nudge` 注入点喂进 prompt（`solver.py:722` 附近）。不改代码、不加 token 预算。

**判据（任一达成即算有效）**
1. B 的解出数 ≥ A + 2（12 题里 +2 = +17pp）；
2. B 的 `first_target_step` 中位数比 A 早 ≥5 步；
3. 单题归因成本从"读 8000 行 trace"降到"读 ≤150 行 CoT"，实测 ≤15 分钟/题。

**机器判据（回归用，必须全绿）**
- `cot_index.py` 的 `grounded`/`verdict` 与 `audit_traces.py` 对 805 个历史 trace **一致率 100%**（因为直接 import 同一函数，不一致就是接错线）；
- 100% 的 `flag_found` trace 都有对应 CoT md；`grep -c 'flag{' logs/cot/**` 只允许命中掩码形态（含 `…`）；
- **幂等**：连跑两次，`index.jsonl` 字节级相同；
- 单测：构造"flag 被切在 2000 边界中间"的输入，断言 CoT 输出无明文（覆盖 O2）。

---

## 3. 候选项（六件套）

> 类型：**程序型** = 需要写代码才能验证；**事实型** = 已由本地数据证实的结论，作为触发条件。

**C1 · 修 `action_key` 的 cd 伪影 + 统一循环签名**
- `id`: C1 ｜ **类型**: 程序型
- `trigger`: `metrics.repeat_max >= 20` 或准备用 repeat 类指标做任何闸门/报表时
- `body`: `backend/metrics.py:18` 的 `_CD` 正则补 `(?:2>\S*\s*)?`；裸 `cd` 记 `bash:cd` 且不进全 run Counter（`metrics.py:35-41`）；`backend/loop_detect.py:30-32` 改为复用 `action_key` + 语义签名（去数字/IP/临时路径），窗口 12 内 ≥5 → break
- `verify`: 对 `logs/trace-b-01-...-085650.jsonl` 重算，`repeat_max` 从 75 降到个位数；对全库 805 trace 重算，"`bash:cd` 伪影占比" 从 7.0% 降到 <1%
- `source`: `backend/metrics.py:18,21,35-41`；`backend/loop_detect.py:30-32`；实测 b-01 78/105、e2-02 31/41
- `cost`: ~40 行 + 单测，0 token

**C2 · PLAN_GUARD 三步启用（shadow → 质量闸 → on）**
- `id`: C2 ｜ **类型**: 程序型
- `trigger`: 长跑题（`steps>=40`）连败，且 `tool_rejected` 计数为 0
- `body`: ① `PLAN_GUARD=shadow` 只记 `tool_rejected`；② 加 `plan_guard_max_rejects`（默认 2）替换 `_plan_rejected: bool`（`solver.py:301,314`）；③ `plan.is_empty()` 换成"hypothesis <25 字符 / 无靶机 token"的质量闸（`solver.py:316`）；`submit_flag`/`update_plan` 永不拦
- `verify`: §2.6 的 A/B；另加"shadow 批里被拦步号分布"应集中在 15–40 步（若不集中说明 trigger 阈值错）
- `source`: `backend/config.py:179-180`；`backend/agents/solver.py:303-328`；分层统计 4% vs 50% / 28% vs 71%；`tool_rejected`=0
- `cost`: ~30 行 + 1 配置；shadow 0 token，on 约 +0.1 M tokens/批

**C3 · `scripts/cot_index.py` + `logs/cot/`**
- `id`: C3 ｜ **类型**: 程序型
- `trigger`: 需要复盘任何一次 run（失败归因、找可固化套路、回答"它当时在想什么"）
- `body`: 见 §2.2/§2.3；复用 `cot_export._clip_block`、`harvest_chain.collect_facts`、`audit_traces.analyse_trace`；输出 `index.jsonl` + 每 run ≤150 行 md
- `verify`: 805 个历史 trace 全量产 index，覆盖率 100%；与 `audit_traces.py` 判定一致率 100%；两次运行字节级相同；单题 md ≤150 行且含 §4 evidence
- `source`: `scripts/cot_export.py`（185 行，从未运行，`logs/cot/` 不存在）；`scripts/harvest_chain.py:195-277`；`scripts/audit_traces.py:148-239`
- `cost`: ~150 行；一次性 1–2 分钟；+11 MB 磁盘；0 token

**C4 · 假计划检测（`fake_plan`）**
- `id`: C4 ｜ **类型**: 程序型（依赖 C2 上线后才有意义）
- `trigger`: `PLAN_GUARD=on` 启用之后，或 `update_plan` 次数 ≥3 的 run
- `body`: 三条 OR 判据（hypothesis <25 字符 / 不含前序 tool_result 里出现过的 token / 连续 3 次未变），写进 index 的 `fake_plan` 字段
- `verify`: 对 224 个有 hypothesis 的 run 回放，`fake_plan` 命中率 ≤10%（当前基线 6.1% 短文本，0 例重复）；若 >30% 说明判据过严
- `source`: 326 条 hypothesis 中位 62 字符、20 条 <25；`progress.OutputLedger.seen()` 现成；当前 0 例重复计划
- `cost`: ~30 行，0 token

**C5 · 失败分流 `classify_failure`**
- `id`: C5 ｜ **类型**: 程序型
- `trigger`: `failures_report.py` 输出里 "error×N" 占比 >30%
- `body`: `scripts/tsec_run.py:169` 附近加 `classify_failure()`，`steps==0 and status_code in {429,5xx}` → `infra`，落 `logs/failures/infra/`；`findings` 上限 600 → 2000；`failures_report.py:29-39` 的 `THEMES` 只吃 solver 类
- `verify`: 现有 25 条重跑分类，21 条进 infra、4 条进 solver；报表首行从"error×21"变成"无入口×2 / payload 错×1 / 多 flag 卡点×1"
- `source`: 25 条 failures 逐条查过；12 条 findings 完全相同（131 字符）；`e2-04` findings 正好 600 字符
- `cost`: ~60 行 + 10 行测试，0 token

**C6 · 计划事件补正文**
- `id`: C6 ｜ **类型**: 程序型
- `trigger`: 想回答"它第 15 步被回注的计划到底写了什么"
- `body`: `solver.py:716/722` 的 `plan_injected`/`plan_nudge` 事件加 `hypothesis`/`todos_len`/`revisions`（不贴全文，贴长度 + hypothesis 首 200 字符），保持事件体积可控
- `verify`: 新 trace 里 `plan_injected` 事件含 `revisions`；1487 个历史事件的空壳率从 100% 降到 0
- `source`: 1487 次 `plan_injected` 全部形如 `{"ts":…,"type":"plan_injected","step":15}`
- `cost`: ~10 行；每事件 +200 字节，全库 +0.3 MB

**F1 · 事实型结论（作为 C2 的 trigger 依据，无需实现）**
- `id`: F1 ｜ **类型**: 事实型
- `trigger`: 任何"要不要强制计划"的讨论
- `body`: 按跑长分层后，≥60 步题：`plan<15` 50% vs `从不计划` 4%；20–60 步：71% vs 28%；全库第 6 步前建计划仅 7/805
- `verify`: 用 §4 命令可从 805 个 trace 重现；换批次/换平台重跑应同向
- `source`: 805 个 `logs/trace-*.jsonl` 现算
- `cost`: 0

---

## 4. 明确不做（含理由）

- **不新建第 9 个存储**（不建数据库、不建 `docs/cot/`）：已有 8 个，再加只会更没人看（O7）。
- **不引入 embedding / 向量检索**：805 条记录，`grep` + `jq` 足够；向量库会引入依赖与不可复现性。
- **不每批跑 LLM 归因**：72 K tokens 不是问题，问题是**没有消费端**；先建索引，等人真的看。
- **不做"逐 token 回放"**：trace 已经全量保留，再压一层只会丢信息。
- **不在 thinking 里再加一层加密/摘要**：`docs/optimize-review-2026-11-17.md` 第 5 节已否决同类（"不要再加密 `stage_hint` 文案"）。
- **不用 `repeat_max` 当病理判据**：反例就在库里 —— b-01（75）、e3-04（62）都 `flag_found`。
- **不拿"第 6 步前建计划 7/7 全解出"当因果**：n=7，只有方向意义。

---

## 5. 复现命令（全部本地、只读）

```pwsh
cd F:\ctf_agent; $env:PYTHONIOENCODING="utf-8"

# (1) 计划时机 vs 解出率，按跑长分层
@'
import json,glob
rows=[]
for p in glob.glob("logs/trace-*.jsonl"):
    first=None; fc=False; sc=None
    for l in open(p,encoding="utf-8",errors="replace"):
        l=l.strip()
        if not l: continue
        try: e=json.loads(l)
        except Exception: continue
        t=e.get("type")
        if t=="tool_call" and e.get("tool")=="update_plan" and first is None: first=int(e.get("step") or 0)
        elif t=="stop": sc=e.get("step_count")
        elif t=="flag_confirmed": fc=True
    rows.append((first,fc,sc))
for lo,hi in ((0,20),(20,60),(60,10**9)):
    seg=[r for r in rows if r[2] and lo<=r[2]<hi]
    g=lambda f:[r for r in seg if f(r)]
    e1=g(lambda r:r[0] is not None and r[0]<15); n1=g(lambda r:r[0] is None)
    print(f"{lo}-{hi}  plan<15 {sum(r[1] for r in e1)}/{len(e1)}   never {sum(r[1] for r in n1)}/{len(n1)}")
'@ | .\.venv\Scripts\python.exe -

# (2) thinking 截断率 / 事件总量
@'
import json,glob,collections
c=collections.Counter(); cut=0; tot=0
for p in glob.glob("logs/trace-*.jsonl"):
    for l in open(p,encoding="utf-8",errors="replace"):
        try: e=json.loads(l)
        except Exception: continue
        c[e.get("type")]+=1
        if e.get("type")=="thinking":
            tot+=1
            if len(e.get("text") or "")==2000: cut+=1
print(dict(c)); print(f"thinking {cut}/{tot} = {100*cut/tot:.1f}% capped at 2000")
'@ | .\.venv\Scripts\python.exe -

# (3) 失败语料的 infra 噪声占比
@'
import json,glob,collections
c=collections.Counter()
for p in glob.glob("logs/failures/*.json"):
    d=json.load(open(p,encoding="utf-8"))
    c[(d.get("status"), d.get("steps")==0)]+=1
print(c)
'@ | .\.venv\Scripts\python.exe -
```
