# siraloP / ctfy-agent 策略拆解 与 我方（MoonAgent）融入方案

> 2026-11-14。对象：`C:\Users\weich\Downloads\siraloP-main.zip`（解压于 `F:\dsh\ctf\siraloP_extract\siraloP-main`）。
> 项目自述：**ctfy-agent**，京华杯 TPCTF 2026 智能体赛道参赛程序，六边形架构（ports & adapters），domain 层只依赖 ports。
> 结论先行：**它的架构分层不值得抄（我们规模更大），但它被实测逼出来的 7 个 scaffold 细节值得抄，其中 2 个是急件。**

---

## 0. 一句话结论

对方的自我诊断写得很硬：**「解题瓶颈在 scaffold（控制流 / prompt / shell 反馈），不在模型，也不在工具链」**，
并用同模型对照实验证明（同一道 misc 套娃 zip，同一个 glm-5.3：Claude Code 5 步解出，ctfy-agent 18 turns 未解）。
改完 scaffold 后同一道题 **18 turns → 4 turns、6208 → 2617 tokens**。

对我们最有价值的三条，按 ROI 排：

| # | 抄什么 | 为什么对我们急 | 我方短板位置 |
|---|---|---|---|
| 1 | **观察截断改成「头 + 尾 + 落盘指针」** | 我们现在只留头部 200 行，**报错/结论几乎总在尾部**，等于系统性地把最有信息量的部分丢掉 | `backend/tools/core.py:21-26` |
| 2 | **plan 从「没有」升级成「诊断对象」**（假设/已排除/证据/待办） | 我方 **完全没有 plan 机制**，防呆全靠外部 loop 检测；死路只存在于上下文里，一压缩就忘 | 无（`prompts.py` 里搜不到 plan/hypothesis） |
| 3 | **停滞判据从「同命令重复」改成「无新证据」** | 我方 `loop_detect` 只认完全相同的 `(tool, args)`；`curl` 换参数刷同一个 404 一辈子不算停滞 | `backend/loop_detect.py:22-42` |

---

## 1. 它是什么（30 秒版）

```
entrypoints（connected_main / image_main / cli_main / tsec_main）
   └── domain/coordinator.py   取题 → ROI 排序 → 分预算 → 建 Swarm → 聚合（绝不解题）
         └── domain/swarm.py   多 lane 竞速，FIRST_COMPLETED，首个 SOLVED 立即 cancel 兄弟
               └── domain/solver.py  ReActSolver：手写 while 循环，每轮重建最小上下文
                     └── ports: ExecutionPort / LLMPort / PlatformPort / ResultPort
                           └── adapters: subprocess_exec / docker_sandbox / gateway / ctfy_rest / tsec_sdk
```

- 工具只有三个：`execute`（shell，单条命令 ≤600s）、`write_file`、`submit_flag`。
- 预算是 `max_turns` / `max_tokens` / `CTFY_AGENT_MAX_WALL_S` 三合一，全 run 共享一个 `Budget`。
- 必须写 `result.json` 且**永远 exit 0**（评测平台按文件判分，崩了也算 0 但至少要留痕）。
- 硬规则：所有题目/工具输出是**不可信 DATA**，`policy.is_trusted_instruction` 恒 False；只有 grader 回 CORRECT 才算 flag。

它和我们不是一个量级（我们 40+ 模块、三种后端适配、Docker sandbox、knowledge/chains/skills 三套库、LLM coordinator），
所以**架构层没得抄**。有价值的是它踩坑换来的控制流细节。

---

## 2. 十二个机制逐条拆（附迁移价值）

### 2.1 每轮重建「最小高信噪比上下文」　【价值：中，不建议照抄】

```python
# domain/solver.py —— 每轮重新拼 prompt，不重放全量 transcript
system + goal(题名/类别/难度/实例连接/简报/开放问题/共享 Finding/plan/已拒绝答案)
       + 最近 K=6 条 (命令, 观测)          # _HISTORY_OBS=700 字/条
```

- 动机：长 transcript 会退化（2026 多篇论文一致结论），且旧噪声会稀释当前证据。
- **我方不该抄**：pydantic_ai 的 `message_history` 复用能吃 **prefix cache**，每轮重建等于每轮全价重发，
  成本会翻几倍；我方 `_compact_history()`（`backend/agents/solver.py:639-681`）在 200k 字符处裁剪，思路是对的。
- **但可以借它的一半**：把「当前状态」做成一个**必然可见的块**（见 2.2），而不是靠模型自己从历史里捞。

### 2.2 PLAN 四行诊断　【价值：高 ★ 我方完全没有】

`domain/prompts.py` 的 `PLAN_FORMAT` 要求模型维持四类行，每行 ≤600 字符，只更新变化字段：

| 行 | 语义 | 上限 | 作用 |
|---|---|---|---|
| `HYPOTHESIS:` | 当前唯一在验的假设 | 1 条 | 强制单假设，防止东一榔头西一棒子 |
| `RULED OUT:` | 已排除的路线 | 不限（滚动） | **兼作 doom-loop 记忆**：走过的死路不会再走 |
| `EVIDENCE:` | 来源 + 字面事实 | 6 条 | 只留原文片段，不留模型转述 |
| `[ ] / [x]` | todo | 7 条 | 进度可见 |

它的分析文档把这条列为最高结构性改动之一：*「plan 要承载『诊断』而非仅『清单』……2026 测得 planning–execution 解耦比模型规模更重要」*。
反面证据同样重要：**别用长系统提示词堆安全侦察清单**（实测 security-specific 提示词反而更差，4147 行 vs 55 行工具文档无显著差异）；
**侦察清单要进 plan 模板，不进 prompt**。这条正好解释了我们 `prompts.py` 里那些大段 `## Instructions` 的边际收益为什么低。

### 2.3 观察截断：小输出全留，大输出「头 80% + 尾 20% + 落盘指针」　【价值：高 ★★ 急件】

```python
_OBS_TAIL = 4000
# 超过阈值时，完整 stdout/stderr 写进 .solver-output/slot-{0..3}.{stdout,stderr}.txt（4 槽轮换）
# 观测正文保留头 80% + 尾 20%，并保证 artifact 路径不会被裁掉
```

它自己的复盘里这是**单条最大矛盾点**：*「不是『极简上下文』本身（那被验证是对的），而是每条观察的尾截断——它正好丢掉 2026 认定的头号失败原因（解析非结构化 telemetry）所需的结构化事实」*。

**我方现状（真短板）** `backend/tools/core.py:21-26`：

```python
def _truncate(text: str, limit: int = MAX_OUTPUT):
    if len(text) <= limit: return text
    lines = text.split("\n")
    head = "\n".join(lines[:200])
    return head[:limit] + f"\n... [truncated — {len(text)} total chars, {len(lines)} lines]"
```

- 只留**前 200 行 / 前 16000 字符**，后面全丢。
- 后果：`pip install` 的报错在最后、`gcc` 的 `error:` 在最后、`nmap` 的结果统计在最后、`python traceback` 最后一行才是异常类型。
  模型拿到「前 200 行 pip 日志 + 一句 truncated」，只能重跑一次加 `| tail`，**白烧一轮**。
- 更糟的是：`do_bash`（`core.py:29-42`）把 stdout/stderr 拼完才截，**完整内容在手却直接扔掉**，没有任何落盘让模型回读。

### 2.4 flag 提取：扫完整 raw stdout，而不是裁剪后的视图　【价值：中】

- 自动候选扫描跑在**完整 raw stdout** 上（`solver.py` 的 `_find_candidates(raw)`），不在截断视图上。
- 原因：flag 常出现在大输出的中间/尾部，先裁再扫等于漏。
- 我方：`submit_flag` 是模型显式调用，没有自动扫描，所以这条不直接适用；但**「证据缓存」应该存完整输出**（见 2.5）。

### 2.5 提交纪律：三闸 + 反喷洒　【价值：高，但只借一半】

| 闸 | 它怎么做 | 我方现状 |
|---|---|---|
| 形状闸 | `^[A-Za-z0-9_]{1,32}\{[^\s{}'"()]{1,256}\}$`；旧版 `\{.+\}` 在 web 题误匹配 GraphQL/JSON，**一次喷出 77–123 个假 flag** | 我们有 `backend/flagfmt.py:54 matches()`，按平台格式校验，更准；且要支持裸值答案 → **不抄** |
| 证据闸 | 该串必须出现在 `self._seen_output`（累积真实输出，上限 200k）里才算 grounded；显式提交不受形状限制 | 我方是「自然语言 evidence 必填」（`backend/tools/flag.py:36`），比它更严，但**是模型自述、可编** |
| 去重 | `_rejected: set[(qid, answer)]` 同题同值不再提交 | 我方有 `memory.note(...,"rejected")`（`flag.py:58-60`）+ `submissions.reserve()`（`backend/submissions.py:72`，sqlite 跨轮） |
| 硬上限 | 每题无根据提交 ≤5 次，到顶本地拒绝、不耗判题次数 | 我方只有**冷却**（`swarm.py:157 SUBMISSION_COOLDOWNS=[0,30,120,300,600]`），冷却完还能继续喷，无总数上限 |

**借法**：把「flag 是否真的在真实输出里出现过」做成一个**机械计数**（不是硬拦），
无根据提交累计 3 次后强制要求 evidence 且加倍冷却；每题错提交总数到 `max_wrong_submits`（建议 10–12）后直接判 GIVE_UP。
平台判题次数是稀缺资源，它在这上面吃过 20–29 次连喷的亏。

### 2.6 判题五态，分别处理　【价值：中，看平台】

`VerdictStatus`：`CORRECT / WRONG / CAPPED / UNGRADED / PAUSED`

| 状态 | 它的处理 |
|---|---|
| PAUSED | 平台在限流/排队 → 睡 30s 重试（≤240 次，且受预算约束），**不当错** |
| UNGRADED | 未判分 → **不耗次数**，直接返回继续干 |
| CAPPED | 本题判题次数用尽 → 收手 |
| WRONG | 记入 `_rejected`，返回继续 |
| CORRECT | 置 answered、发 confidence=1.0 的 Finding、`_refresh_questions()` 重取门控题 |

我方 `backend/tools/flag.py:26` 只认 `CORRECT / ALREADY SOLVED / PRACTICE / INCORRECT` 四态。
**风险点**：平台 429 / 队列中如果被客户端当成 `INCORRECT`，我们会把一个对的 flag 记成错的、后面再也不提交。
这条要按平台逐个核实（ctfplus / dasctf / ret2shell 的响应体），不是纯 scaffold 问题。

### 2.7 停滞判据：观测摘要 SHA256 + 12 轮　【价值：高 ★】

```python
key = sha256(f"{exit_code}|{timed_out}|{truncated}|{stdout}|{stderr}")
stalled += 1 if key in seen_keys else 0   # 只有新 key 或判题有进展才清零
# 连续 12 轮无新证据 → should_stop()
```

它踩过一次坑并写进了文档：**第一版 stall 只看「输出新颖度」，被 `cat` vs `cat -n`、`find .` vs `find /`
这类表层变体骗过——每轮输出都"新"，于是空转 25 轮不停**；后来改成**命令指纹**（命令词 + 文件基名，去 flag、去路径）判重复。
所以它最后是**两个判据并存**：命令指纹防「换汤不换药」，观测摘要防「真没新信息」。

**我方现状** `backend/loop_detect.py:22-42`：`sig = f"{tool_name}:{json.dumps(args)[:500]}"`，
12 窗口内同 sig ≥5 → `break`，且 `break` 时 **`_rollback_history()` 把历史砍成「头 2 条 + 尾 4 条」**（`solver.py:683-691`）。
两个问题：

1. **漏检**：`curl -d 'a=1'` / `curl -d 'a=2'` 是不同 sig，返回同一个 404，永远不算停滞。
2. **误伤**：真 break 时把中间证据全删了，模型下一轮又从头 `ls`——这正是对方诊断里「循环近乎失忆」的同款病。

### 2.8 熔断：非法调用 3 次 / LLM 连续失败 4 次　【价值：低，已有替代】

- 参数强校验（`execute` 要 `cmd` + `timeout_s∈[1,600]`；`write_file` 路径必须工作区相对、≤240 字符、禁 `..`/`:`、内容 ≤64KB），连续 3 次非法调用熔断退出。
- LLM 异常：`retryable` 才重试，连续 4 次才放弃（注释记录：曾因 GLM 429 风暴在第 3 轮整条 lane 崩掉）。
- 我方：`FunctionToolset(max_retries=4)` + pydantic 校验已覆盖一半；`swarm._run_solver_loop` 有「连续 3 次 ERROR 放弃」（`swarm.py:294-300`）。**不重复造**。

### 2.9 turn-1 种子 recon + 每轮 cwd　【价值：低-中】

- solver 启动先跑 `pwd; ls -la; find . -maxdepth 2 -type f` 当第一条观测，省掉「先看看有什么」那一轮。
- 每次 `execute` 后再跑 `pwd`，把 cwd 写进观测头（因为它踩过「prompt 说 shell 无状态、实现却是持久 shell，cwd 漂移导致 `unzip: cannot find archive.zip`」的契约矛盾）。
- 我方：sandbox 是 `docker exec bash -c`，**每次都是新进程、cwd 固定**，无此病；`FIRST ACTION` 提示已让我们直奔服务（`prompts.py:116-122`）。种子 recon 对附件题有点用，优先级低。

### 2.10 分类种子计划 + 紧凑类别方法论　【价值：中，可映射到我们的 chains】

- `_seed_plan()` 按类别给初始 todo（web 的种子计划就是 surface sweep 清单）。
- `CATEGORY_GUIDANCE` 每类一段方法论（web：enumerate → IDOR 枚举他人 id → 注入 → `file://`/SSRF → auth bypass）。
- 关键设计：**方法论进 plan 模板，不进 system prompt**（有实测支撑，见 2.2）。
- 我方等价物是 `knowledge/`（方向套路）+ `chains/`（分阶段解题链）+ `skills/`（具体技能），比它丰富得多。
  **缺的只是「turn-0 把最相关的那一条 chain 的阶段名填进 TODO」**这个动作。

### 2.11 ROI 排序 + 单 lane 深链　【价值：中，已超越】

- `_roi_key = (难度档 easy0/medium1/未知2/hard3, 是否已无待答, -solves, -points)`，先打简单、多人解出的。
- **实际 `_LANES_BY_DIFFICULTY = {"easy":1,"medium":1,"hard":1}`**——它在诊断里承认：3 条克隆 lane 共享一个 Budget，
  同模型同 prompt 零多样性，只把每条链的深度摊薄成 1/3，于是收敛成单深链。
- 我方：跨**不同模型**并发（`swarm.py:323-363`），有真多样性，还带 `bump()` 注入兄弟 insights，这条路我们是对的。
  但对方那条教训要记住：**同模型开多 lane = 预算除以 N**，别在我们这边做成「同一模型开 5 条」。

### 2.12 结果必写 + 失败隔离　【价值：低，已有】

- `result.json` 每条退出路径必写，`image_main` 永远 exit 0；`swarm` 里崩掉的 lane 只算 failed lane，不影响兄弟。
- 我方：`SolverResult` 全状态返回 + `round_runner` 落库，已覆盖。

---

## 3. 它自己踩过的坑（比它的成功更有价值）

摘自 `docs/testing/工作流诊断.md`（原文经「源码逐行核对 + 同模型对照实验 + 文献」三方印证）：

| 坑 | 现象 | 根因 | 教训 |
|---|---|---|---|
| 克隆 lane 分预算 | 18 turns 未解，停因 `incomplete`（预算没见底，是被 stall 逼退） | 3 lane 同模型同 prompt，共享 Budget → 单链深度 1/3 | 同模型多 lane 是负优化 |
| stall 误杀正常解包 | `unzip` 解出新层也计 `stalled+1` | 「进展」只认 flag 外形，不认新文件/新内容 | 进展要按**证据新颖度**算 |
| stall 被表层变体骗过（反向） | 空转 25 轮不停 | 只看输出新颖度，`cat`/`cat -n` 每次输出都"新" | 要配**命令指纹**双判据 |
| 循环失忆 | 模型反复从头 `ls`/`find` | plan 初始化 3 条占位后**整个循环再没被赋值**，`recent_obs` 是单槽每轮覆盖 | plan 必须**每轮可写**，历史要保留近 K 步 |
| 契约矛盾 | `unzip: cannot find archive.zip` | prompt 说「每次 execute 是新 shell」，实现却是持久 shell，cwd 已漂 | **prompt 必须与实现一字不差** |
| 实例泄漏 | 第 2 道实例题起 429，后续全挂 | `_prepare_instance` 每次都 POST 新建，而契约写的是 "Start (or return)"；平台每队配额 ≈1 | 起实例必须幂等 |
| 错提交风暴 | CTFARENA 访问控制类失败时连喷 20–29 个错 flag | 无证据门、无本地硬上限 | 提交是稀缺资源，必须机械设闸 |

**实测数字（SAMPLE-005，同镜像同模型 glm-5.3，唯一变量 = scaffold 新旧）**：

| 指标 | 改前 | 改后 |
|---|---|---|
| 结果 | ❌ incomplete | ✅ completed |
| 解出 | 0 | 1（correct） |
| turns | 18（被 stall 逼退） | **4** |
| tokens | 6208 | **2617** |

扩到 20 道公网练习题（deepseek-flash）：**15/20**（易 7/7、中 5/7、难 6 中 3）；
SQLILABS / UPLOADLABS 全解，CTFARENA 访问控制类 5/8 失败且**失败时狂刷错 flag** —— 所以它下一步才去做「错提交刹车」。

> 旁注它也记了：Opus 5.5 的 cyber safeguard 会把 CTF 上下文判成 `[cyber]` 拒服；GLM、Opus 4.8 无此问题。我们用 deepseek-flash 没这个坑。

---

## 4. 逐项对比：我们 vs 它

| 维度 | siraloP | 我方（文件:行） | 判定 |
|---|---|---|---|
| 上下文 | 每轮重建（system+goal+plan+last-6） | 完整 history，200k 字符才压（`agents/solver.py:639-681`） | 我方对（prefix cache）；补「状态块」 |
| **观察截断** | **头 80% + 尾 20% + 落盘指针** | **只留前 200 行**（`tools/core.py:21-26`） | **我方短板，急件** |
| **plan 诊断** | **HYPOTHESIS/RULED OUT/EVIDENCE/TODO** | **完全没有** | **我方空白，最高价值** |
| 停滞判据 | 观测摘要 + 命令指纹，12 轮 | 同 `(tool,args)` ×5/12 窗口（`loop_detect.py:22-42`） | 我方漏检 + 误伤 |
| 停滞动作 | 计数 → `should_stop()` 收手 | break → **删掉中间历史**（`solver.py:683-691`） | 我方动作有害 |
| 提交证据 | grounded 计数 + 5 次上限 | 自然语言 evidence 必填（`tools/flag.py:36`） | 我方更严但可编；缺机械计数 |
| 提交去重 | `(qid, answer)` set | memory rejected + sqlite reserve（`submissions.py:72`） | 持平/我方更强（跨轮） |
| 提交上限 | 每题硬上限 | 仅冷却 `[0,30,120,300,600]`（`swarm.py:157`） | 缺硬上限 |
| 判题状态 | 五态（含 PAUSED/UNGRADED） | 四态 | 看平台，P2 |
| 预算 | turns/tokens/wall 三合一 | 美元配额 + deadline + 轮超时（`quota.py`/`deadline.py`） | 我方更细 |
| 多 lane | 单 lane（克隆无意义） | 跨模型并发 + bump（`swarm.py:323-363`） | 我方更强 |
| 工具集 | 3 个 | 15+（含 vision/skill/chain/webhook/MCP） | 我方更强 |
| 领域知识 | 2 段静态 guidance | knowledge/ chains/ skills/ 三套按需加载 | 我方更强 |
| 协调者 | 无（coordinator 只调度） | LLM coordinator 读 trace、bump、hint | 我方更强 |
| 防呆 | 全是 harness 强制 | 一半靠 coordinator 自觉 | 我方要补机械闸 |
| 输出契约 | `result.json` 必写、永远 exit 0 | `SolverResult` 全状态 + 落库 | 持平 |

---

## 5. 融入方案（按 ROI，附最小改动）

### P0-1　观察截断：头 + 尾 + 落盘指针（半天，零风险）

改 `backend/tools/core.py`：

```python
from itertools import count
_OUT_SEQ = count(1)

def _truncate(text: str, limit: int = MAX_OUTPUT, spill: str = "") -> str:
    if len(text) <= limit:
        return text
    head_len, tail_len = int(limit * 0.6), int(limit * 0.3)
    head, tail = text[:head_len], text[-tail_len:]
    omitted = len(text) - head_len - tail_len
    note = f"\n\n... [中间省略 {omitted} 字符 / {text.count(chr(10))} 行"
    note += f"；完整输出见 {spill}，用 read_file 或 grep 回读]" if spill else "]"
    return f"{head}{note}\n\n{tail}"
```

`do_bash` 里在截断前把完整 `out` 落到 `/challenge/workspace/.tool-output/step-<n>.txt`
（`sandbox.write_file` 已存在，`backend/sandbox.py:571`），把路径传进 `_truncate`。

**顺带修的一件事**：现在 `_truncate` 对 `read_file` 也生效（`core.py:45-70`），大文件同样只给头 200 行 → 同款修法。

验收：跑一道需要 `pip install` 或 `gcc` 的题，看模型是否不再重跑命令而是直接读尾部报错。

### P0-2　PLAN：给循环装「诊断记忆」（1 天，需新增小模块）

新增 `backend/plan.py`：

```python
@dataclass
class Plan:
    hypothesis: str = ""
    ruled_out: list[str] = field(default_factory=list)   # 滚动，只留最近 12 条
    evidence: list[str] = field(default_factory=list)     # 最多 6 条
    todos: list[str] = field(default_factory=list)        # 最多 7 条，[ ]/[x]
    def render(self) -> str: ...
    def digest(self) -> str: ...   # 一行摘要，给每 5 步注信用
```

接入三个点：

1. **工具**：新增 `update_plan(ctx, hypothesis="", ruled_out_add="", evidence_add="", todos=[...])`
   （注册进 `_build_toolset`，`agents/solver.py:233-252`），写入 `ctx.deps.plan` 并回渲染文本。
   `SolverDeps` 加一个字段（`backend/deps.py:23-45`）。
2. **周期性回显**：复用现有 `step % 5 == 0` 注入点（`agents/solver.py:200-205`），追加 `[PLAN] 假设: … | 死路: 3 条 | TODO: 2/7`。
   一行字，成本可忽略，但保证「当前诊断」永远在最近一条工具结果里。
3. **loop break 时改注入死路清单**：把 `on_loop_break` 从 `_rollback_history()`（删历史）
   改成「保留历史 + 追加 RULED OUT 清单 + 强制 `update_plan(ruled_out_add=当前命令)`」。
   **这一步同时吃掉 2.7 的「误伤」问题**。

turn-0 种子：`plan.seed_for(category, chains)` 从 `chains/` 匹配到的链条阶段名生成 3–5 条 TODO
（等价于它的 `_seed_plan`，但用我们现成的链库，不新增静态知识）。

验收：同一道题 A/B（开/关 plan），比 `turns_to_solve` 和 `wrong_submits`。建议先拿「账号中心」这种 web 鉴权题试——
它正是对方统计里失败最多的类别。

### P1-3　停滞判据：加「观测摘要」维度（半天）

`backend/loop_detect.py` 加 `ProgressTracker`：

```python
def observe(self, result: str, exit_code: int) -> bool:   # 返回是否算「有新证据」
    h = hashlib.sha1(f"{exit_code}|{result}".encode()).hexdigest()
    return h not in self._seen          # _seen 上限 200
```

`TracingToolset.call_tool` 里每次工具结果喂进去；连续 10 次无新证据 → 追加一条
「你已经 10 步没有拿到任何新信息，换假设或在 plan 里标记死路」。
**只提醒不收手**（对方实测：探索不足是头号失败模式，杀重复别杀探索），真正的收手交给 deadline 和 coordinator。

### P1-4　提交三闸补齐（半天）

- `swarm.try_submit_flag` 加**每题错提交硬上限** `max_wrong_submits`（默认 12），到顶返回
  `"GIVE UP — 本题判题次数已用尽"` 并置该 model 的 cancel。
- `deps.seen_output`（TracingToolset 累积，上限 200k）：`submit_flag` 时若 flag 不在里面，
  `deps.ungrounded += 1`；≥3 时要求 evidence 非空（现在默认就要求）**且**把冷却提升一档。
- 保留现有 `flagfmt.matches()` 做形状校验（比它的正则准），不引入 `_FLAG_RE`。

### P2-5　判题五态（按平台，各半天）

逐个平台客户端核对 429 / 排队 / 未判分分别返回什么（`ctfplus.py` / `dasctf.py` / `ret2shell.py`），
在 `do_submit_flag` 里归一成 `PAUSED / UNGRADED / CAPPED / WRONG / CORRECT`。
**先核实再改**：如果某个平台把「排队」当 200 + 空 body，我们现在就会记成错 flag，这是会直接丢分的 bug。

已发现一个现成隐患：`backend/tools/core.py:98-99` 把提交异常吞成 `"submit_flag error: …"`，
调用方 `flag.py` 只认 `CORRECT/ALREADY SOLVED/PRACTICE` 三个前缀，**网络异常会落到「看起来像提交失败」那一支**，
模型很可能理解成「这个 flag 错了」然后换一个候选——网络抖动 → 换 flag，是最贵的一种误判。改五态时一并修。

### P2-6　回归字段（半天）

对方有一张 A–I 分节的回归字段表（`docs/testing/回归测试字段表.md`），核心四个：
`tokens_per_solve` / `hallucinated_submits` / `stalled_turns` / `gated_unlocked`。
我方 `tracing.py` + `cost_tracker.py` 已有原料，缺的是**按轮聚合**。加一个 `scripts/scaffold_report.py`
从 trace 里算这四个数，P0/P1 改完才有对照。

---

## 6. 不建议照抄的

| 不抄 | 原因 |
|---|---|
| 每轮重建上下文 | 破坏 prefix cache，成本翻倍；我们的 `_compact_history` 思路正确 |
| 单工具/轮 | 我们允许并发工具调用，效率更高 |
| lane 宽度 1 | 那是「克隆无多样性」的补丁；我们跨模型并发是真多样性 |
| `_FLAG_RE` 硬形状闸 | 我们有 `flagfmt.matches()` 按平台格式，且要支持裸值/多答案 |
| 3 次非法调用熔断 | `FunctionToolset(max_retries=4)` + pydantic 校验已覆盖 |
| `CliHarnessSolver` | 我们的 claude-sdk / codex 适配器强得多 |
| 六边形架构重构 | 我们 40+ 模块，收益为负 |
| 大段类别方法论进 prompt | 对方实测长安全提示词**更差**；我们的 knowledge/chains/skills 是按需加载，方向已对 |

---

## 7. 落地顺序与验收

```
本周 P0（改动小、纯收益）：
  1. ✅ 已落地：core.py 观察截断 → 头 60% + 尾 35% + 落盘指针（scripts/test_truncate.py，10 项）
  2. loop break 不删历史，改注入死路清单    （1 小时）
  3. plan.py + update_plan 工具 + 每 5 步回显（1 天）
下周一验证：
  4. 账号中心（web 鉴权，对方 5/8 失败的那类）A/B 开/关 plan
  5. 一道 pip/gcc 题验证尾部报错不再丢
之后再谈：
  6. 观测摘要停滞判据、提交硬上限、判题五态、回归字段
```

**验收指标**（每轮记一条）：`solved` / `turns` / `tokens_per_solve` / `wrong_submits` / `stalled_turns`。
判据：同样的题，`turns` 下降且 `wrong_submits` 不上升，才算这次 scaffold 改动有效。

---

## 8. 它引用的 2026 文献（可直接当我们下一轮调研的索引）

| 论文 | 结论（它摘的） |
|---|---|
| Hackers or Hallucinators? (arXiv 2604.05719, 2026-04) | 8/13 框架会幻觉 flag；换更强模型不消除（结构性） |
| A Second Look (arXiv 2605.21497, 2026-05) | 漏洞识别是首要瓶颈；加 Planner 是最大单项提升（23/30） |
| CTFExplorer (arXiv 2602.08023v3, 2026-05) | 提交带 exploration level + evidence type；dead-end 标记；50%/80% 预算反思 |
| Decoupling Reconnaissance and Exploitation (arXiv 2606.25332, 2026-06) | 给准确漏洞上下文→~90%，自主侦察召回 ~50%，差在「解析非结构化 telemetry」 |
| Baselines Before Architecture (arXiv 2607.13085, 2026-07) | security-specific 提示词**反而更差**；朴素 agent 在 XBOW 上追平专用 harness |
| When Agents Do Not Stop (arXiv 2607.01641, 2026-07) | 别靠模型自停，step/retry/超时一律 harness 强制 |
| A Survey of LLM-Driven Penetration Testing (arXiv 2607.02605, 2026-07) | planning–execution 解耦 > 模型规模；4147 vs 55 行提示词无显著差异 |

背景（非近半年）：EnIGMA 2409.16165（soliloquizing / doom-loop）、Cybench 2408.08926、PentestGPT 2308.06782。

---

## 附：文件索引（对方项目）

| 文件 | 作用 |
|---|---|
| `agent/domain/solver.py`（1181 行） | ReActSolver 全部控制流：上下文重建、截断、提交、停滞、熔断 |
| `agent/domain/prompts.py` | `SYSTEM_BASE` / `REACT_SCAFFOLD` / `PLAN_FORMAT` / `CATEGORY_GUIDANCE` |
| `agent/domain/policy.py` | flag 正则、错提交上限、`should_stop()` |
| `agent/domain/coordinator.py` | ROI 排序、预算分配、lane 宽度 |
| `agent/domain/swarm.py` | FIRST_COMPLETED 竞速 + 兄弟 cancel |
| `docs/testing/工作流诊断.md` | **最有价值的一份**：对照实验 + 逐行根因 + 优化清单 + 实测 |
| `docs/testing/scaffold调研与优化.md` | 2026 文献综述 + 逐维度差距表 |
| `docs/testing/回归测试字段表.md` | A–I 分节回归字段 |
