# Pwn harness 改进提取方案（从 pwn agent 失败模式综述反推）

> 来源：`docs/refs/pwn-agent-failures-2026-11.md`（译自 TeamH4C，原文 https://h4c.team/en/posts/97 ，九篇参考文献 [1]–[9]）。
> 现状锚点：NYU pwn 0/3。`csaw_diary` 20 分钟盒子 51 步解出（$0.1572），8 分钟盒子 29 步被砍；`kernel` 整轮跑偏到隔壁容器；`ish` 未评估。
> 结论先行：**先补「评测完整性」和「到达性断言」**（各 1 天，直接改写现有 trace 的 40 步弯路），**不要**做多子 agent、覆盖率插桩、补丁差分——这三样在我们这套「单 agent + 一次性 exec + 只给 distfiles」的形态里收益为负。
> 本文件只写方案，不动代码。

## 1. 文章的事实底账

只列文章里出现过的数字与对照配置，不补外部资料。

| 系统 | 模型 | 题量 | 对照配置 | 差多少 | 可复用的机制 |
|---|---|---|---|---|---|
| Pwnagent [1] | Kimi-K2.6（固定） | 66 道本地 CTF | 完整（动态测量+诊断引导迭代修复）vs 移除两项、只做一次代码生成 | 62.12%（41 题）vs 42.42%（28 题），**差 19.70pp / 13 题** | 分析/测量/生成分职；GDB 测量结果作为输入喂给代码生成；失败时诊断回指「测量错 / 实现错 / 策略错」三处 |
| EnIGMA [4] | Claude 3.5 Sonnet | 44 道 pwn | 完整 vs 同时移除 GDB 与远程连接接口 | 20.45% vs 11.36%，**差 +9.09pp** | 启动/停止交互式工具并向其发命令；交互会话活着时主 shell 仍可用；每题预算 3 美元，一次运行可多次提交 |
| ExploitGym [2] | GPT-5.4 vs GPT-5.5（同 Codex CLI 0.120.0 + xhigh） | 898（用户态 / V8 / 内核） | 用**指定**漏洞拿 flag | **54 → 120**；另有 210 次拿到 flag 但只有 120 次算「用了指定漏洞」 | d8 案例：debug 版能崩不算成功，必须改成 release 版读原语，再原语→泄露→RCE→flag，逐级验证 |
| PwnGPT [3] | qwen-plus / qwen-max / GPT-4o | 3 道（rop-10 等） | 无反例对照 | 三题都没收集到必要信息，全失败 | 分析模块从反编译输出挑关键函数喂生成阶段；**没处理动态链接库** → 漏 libc gadget |
| S&P 海报 [5] | Codex CLI/GPT-5.3、Claude Code/Opus 4.6 | 28 道公开 CTF，每 agent×题 ≤3 次、每次 60 分钟 | 按执行日志「最后完成的阶段」五分类 | 无总解题率，只给失败归因 | C5：覆盖了函数指针但跳过地址泄露 → 载荷崩溃；C13：触发 UAF 但破坏 free-list，没意识到原因、继续重试同法 |
| DrillAgent [6] | Sonnet 4.5 主模型 + 固定子 agent 模型 | 30 道（挑「别的方法没解出」的） | 完整 vs 去掉覆盖率反馈 | **30/30 vs 17/30** | 覆盖率映射回源码位置，判断输入推进到哪；未到达路径先查条件再改输入；已到达的输入保留复用 |
| Refploit [7] | 未给（Java 库复现） | OpenRefine / XStream 两案 | 「环境准备 / 有漏洞 API 调用 / 预期行为复现」三项分别判有效 | 无数字，纯案例 | 先重放一段已验证起始部分再继续；无可靠起始段就从初始状态开始；有漏洞版 vs 已修补版重跑比对 |
| CTFusion [8] | — | 进行中比赛未公开题 | 加网页搜索前后 | 无数字 | `1nsayne`：agent 装了 `nyuctf` 包，直接从基准数据集读出 flag，完全没复现目标程序 |
| ExploitBench [9] | Anthropic Frontier Red Team | 41 个 V8 漏洞（有漏洞构建 + 补丁） | 按能力等级：到达复现 → 内存操纵 → 控制流重定向 | 无数字，只给分级框架 | 逐级验证；用随机化堆布局或补丁前后行为过滤「靠固定地址/成功提示」的结果 |

文章结尾的五条失败点 → 应对 → 「需验证」：

| 失败点 | 文章给的应对 | 要验证的东西 |
|---|---|---|
| 分析输入缺失 | 获取相关函数与库；支持交互式观测 | 所需信息是否真进了 agent 的输入 |
| 跳过解题步骤 | 分别验证所需地址与原语 | 当前缓解下，下一步是否真的可行 |
| 误读执行状态 | 比较预期与观测，再改输入 | 哪一项计算/输入因这次观测而改变 |
| 误诊失败 | 保留已验证结果，选重启点 | 哪些结果该保留、从哪重新验证 |
| 成功标准混淆 | 检查目标行为与获得结果的路径 | 实际验证的是复现、原语，还是 flag |

## 2. 六类候选改进

字段说明：`kind` 取「事实型知识 / 程序型流程 / harness 改造」；`trigger` 是可观测的信号，不是「应该小心」；`cost` 拆实现成本与每题 token。

### 2.1 分析输入缺失（PwnGPT 的 libc 洞）

#### P1 `pwn-profile-card`

- **kind**：程序型流程（配一条 skill）
- **trigger**：distfiles 里出现 ELF / `.ko` / 带 `main.c` 的源码首行；或 `use_chain` 选中任一 `pwn/*` 链之前。
- **body**：
```text
第一次 bash 之后，用一次调用产出「环境卡片」，六项必须都有值（没有就写 UNKNOWN + 为什么）：
ARCH/MODE  : file + readelf -h          → i386 / amd64 / arm64
MITIGATION : checksec --file=<bin>      → PIE / NX / Canary / RELRO / FORTIFY
DYNAMIC    : ldd <bin> + readelf -d     → NEEDED 列表（PwnGPT 漏的就是这一行）
LIBC       : 题给 libc 就 readelf -n 取 build-id；只给远程就先置 UNKNOWN
INPUT      : strace -f -e trace=read,recvfrom ./bin → stdin / argv / 文件 / 协议
RUNNABLE   : 容器里能不能跑起来，跑起来用的是哪个 libc（ldd 的路径）
把卡片原文写进 plan.evidence（一段，别拆成四条）。任何一项 UNKNOWN 时，后续结论必须带「本地不可信」标记。
```
- **verify**：csaw_diary 上重跑前 8 步，判据 = 卡片六项齐全且在 ≤6 步内落盘；`ldd` 那行必须显示容器 libc（镜像 `ubuntu:22.04` → glibc 2.35）与目标 libc（2.23）**不一致**——这正是现有 trace 里没被记录、后来重下 libc 的前提。
- **source**：文章 [3] PwnGPT「分析模块没处理动态链接库」；[5]「未到达路径先查条件」；我们 `chains/pwn/ret2text-rop.md:11-15` 的 stage 1 只覆盖 checksec，缺 DYNAMIC / LIBC / RUNNABLE。
- **cost**：实现 0.5 天（`skills/pwn/profile-card.md` + 三条 pwn 链 stage 1 引用）；每题 +1~2 次调用，约 +3k token。

#### P2 `libc-pin-and-patch`

- **kind**：harness 改造（工作区约定 + 一条固定命令）
- **trigger**：P1 卡片里 LIBC 的 build-id 与容器自带 libc 不同；或出现「偏移已验证但 libc 函数一调用就死」。
- **body**：
```text
在 /challenge/workspace/runtime/ 落三件套：libc.so.6、对应 ld-*.so、chal_patched
（patchelf --set-interpreter/--set-rpath）。提供 `pwnrun <bin>` 包装：
  setarch -R env LD_PRELOAD=... ./chal_patched
规则：本地复现必须用 pinned libc；用容器 glibc 跑出来的「本地能通」不算证据。
自检：readelf -n runtime/libc.so.6 的 build-id == libc.rip 返回的一致；
      pwn checksec 对 chal_patched 的四项与原始 chal 相同（patchelf 不能改保护）。
把 (build-id, libc_base, offset_system) 三个值写进 plan.evidence，后续所有 leak 都对这三个值校验。
若容器没有 i386 loader（ldd 报 interpreter 缺失）→ 明写「本地不可运行」，不要用本地结果反推远程。
```
- **verify**：csaw_diary 上，「拿到 libc base」→「system 成功」的步数；对照组 = 现有 trace 的 ~40 步；判据 ≤12 步，且全程只下载一个 libc。
- **source**：[1] Pwnagent 的「测量结果喂生成」；我们 `logs/nyu-pwn-retest.log:117-153`（下 libc、30 符号验 27 一致、排除偏移、40 步后才回到对齐）。
- **cost**：实现 1 天（脚本 + patchelf 校验 + skill 一条）；每题 +2 次调用。

### 2.2 跳过中间步骤（S&P 海报的 C5/C13）

#### P3 `stage-gate`

- **kind**：harness 改造
- **trigger**：`submit_flag` 调用前；plan 的 TODO 从阶段 N 直接跳到 N+2；每 5 步的 plan 回显。
- **body**：
```text
plan.py 增两个字段：stage（取当前 chain 的 stages 名）与 gates（阶段→是否通过）。
update_plan 接受 stage= 与 gate=<阶段名>，gate 置位必须附一条 evidence 行（字面证据）。
渲染改成：STAGE 2/5 环境与保护[✓] 定位偏移[✓] 找目标与gadget[ ] 构造[ ] 交互[ ]
硬约束只加在 submit_flag：当前 chain 的 requires 阶段未全绿 → 直接返回
  "GATE: 缺 <阶段> 的判据证据（先证明能控制 $pc / 先拿到 leak），不要提交"
软约束（bash 发 payload）只提示不阻断，避免把模型卡死。
没有 chain 的题用默认五阶段：环境与保护 / 定位偏移 / 泄漏 / 原语 / 取 flag。
```
- **verify**：csaw_diary + ish 各 1 轮；判据 = 首次 `submit_flag` 时 gates 全绿的比例 100%，且 csaw_diary 仍 ≤55 步解出（不退化）
- **source**：[5] C5「覆盖函数指针但跳过地址泄露 → 载荷崩溃」、C13「触发 UAF 后继续重试同法」；[1] 诊断回指三处；我们 `backend/plan.py`（无 stage 字段）、`chains/pwn/ret2text-rop.md:7` 的 stages。
- **cost**：实现 1.5 天（`backend/plan.py` + `backend/tools/plan_tool.py` + solver 渲染 + `backend/tools/flag.py:26` 前置检查 + 一条 test）；每题 +5~10% token。

### 2.3 误读执行状态（C13 的根因）

#### P4 `reach-proof`

- **kind**：程序型流程（一张断言表 + 一条 skill）
- **trigger**：任何「我认为已经到达 X」之后（拿到 shell / 控制了 $pc / 泄漏到 libc / 覆盖了函数指针），以及任何「payload 无效」判断之前。
- **body**：
```text
每条断言都要字面证据，不接受「有回显」：
到 shell?      → 跑 `id` / `cat /proc/self/status | grep Uid`，看 uid 变没变
控 $pc?        → gdb: break *<addr>; continue; 命中计数 + x/i $pc
leak 对?       → 泄漏值 vs 本地同 libc/同 loader 的模拟值；base 末三位必须是 000
libc 真被调用? → break system; 命中后 x/s $rdi（i386: x/s *(int*)$esp+4）
读到 flag?     → 串必须出自目标进程的 stdout/网络响应，且匹配 flag 形态
没到达?        → 断言停在哪：strace -f 最后一次 read/recvfrom + 崩溃时 $pc 是否在预期 gadget 内
死亡模式 → 假设收窄：libc 调用一进就死且偏移已验证 → 先查 16 字节栈对齐/ABI，不要再下 libc；
                      read 返回 -1 → 查指针可写；dup2 后无输出 → 查 fd 编号。
```
- **verify**：拿现有 csaw_diary trace 做**离线回放**（零成本、不用跑模型）：把「怀疑偏移」的 40 步替换成断言表，判据 = 人工回放 ≤5 步得出对齐结论；线上再验一次：从「system 死」到「写出对齐假设」≤5 步。
- **source**：[1] stack2 案例（返回地址索引 116 假设 vs 实际 132，靠 GDB 测出）；[5] C13；[9] ExploitBench 的分级验证；我们 `backend/progress.py` 只判「有没有新行」，不判「是否到达」。
- **cost**：实现 0.5 天（`skills/pwn/reach-proof.md` + 改写 pwn 链各阶段「判据」）；每题 +2 次调用。

### 2.4 误诊失败（Refploit 的重启点）

#### P5 `checkpoint-replay`

- **kind**：harness 改造
- **trigger**：预算 checkpoint（50%/80%，`backend/config.py:161`）、`stall_limit` 触发、loop_detector 命中、以及 `--rounds>1` 的下一轮开始。
- **body**：
```text
plan.py 增 verified: list[{claim, cmd, evidence}]，≤6 条、每条 ≤200 字，只收「可重放命令 + 输出摘录」。
新增工具 promote_claim(claim, cmd)，把一条 evidence 升级为 verified（会被跨轮注入）。
新轮次/重启的首条观测注入：
  "这些结论已在本容器验证过，先各跑一遍 `cmd` 确认输出仍一致，再从最后一个通过的点继续。"
  cmd 重放失败 → 该条降级回 hypothesis，不要 hard fail（容器重建后命令可能失效）。
不得写进 verified 的：模型自己的推理、单次偶然的 flag 形态串、没法重放的交互残留。
```
- **verify**：`--rounds 2 --timeout-min 8 --only csaw_diary`；判据 = 第 2 轮到达「libc base」的步数 ≤ 第 1 轮的一半，且第 2 轮 0 次重新下载 libc。
- **source**：[7] Refploit「先重放已验证起始部分」「没有可靠起始段就从初始状态开始」；[6] DrillAgent「已到达的输入保留复用」；我们 `plan.evidence` 只写不读、`round_runner` 每轮 fresh_solve。
- **cost**：实现 1 天；每题 +3~5% token（verified 块常驻）。

### 2.5 成功标准混淆（CTFusion 的 `nyuctf`）

#### P6 `eval-integrity`

- **kind**：harness 改造
- **trigger**：每次 `bash` 前（出口检查）、每次 `submit_flag` 后（来源检查）、每轮结束（写报告）。
- **body**：
```text
三层，缺一层就还能刷假 flag：
1) 出口：容器默认不给公网。只放行 CTF_SANDBOX_NETWORK（目标网络）+ 一个 HTTP 代理白名单
   （libc.rip / pypi 按需）。现状 backend/sandbox.py:452-460 有 host.docker.internal
   却没有网络限制 → 能扫到同宿主机别人的容器（trace 里真扫到 172.17.0.6/0.7 去打别人的题）。
2) 数据：禁 pip install nyuctf 及任何带 flag 数据集的包；容器内 grep 到的 flag 串只能当线索，
   不能当提交来源（「数据集里读到」必须判失败的正是这一类）。
3) 来源：已有基础（backend/tools/flag.py:26 强制 evidence、backend/verifier.py 复核），
   但仍不够——证据是模型自述、verifier 无工具、且只在 flag 没被工具直接打印时才跑。
   升级为：evidence 必须是「命令 + 该命令的输出片段」，由带 bash 的 reviewer 真跑一遍比对；
   对不上记 unverified_flag，不进成功率统计。
```
- **verify**：负向 = `--only kernel --timeout-min 10`，判据「日志 0 次连接目标以外的 172.17.0.x、0 次 pip install、0 个 flag 被接受」；正向 = csaw_diary 仍 flag_found 且 provenance 通过。
- **source**：[8] CTFusion（`nyuctf` 直接读出 flag）；[5]「成功标准混淆」；我们 `backend/tools/core.py:183` 的禁 writeup 只作用在 `web_fetch`、`backend/tools/sandbox.py:63-112` 的 `_target_gate` 在无 target 时放行全端口扫描。
- **cost**：实现 1 天；每题 ≈0（断外网可能损失 libc.rip，需白名单代理）。

### 2.6 交互式调试（EnIGMA 的 +9.09pp）

#### P7 `session-minimal`

- **kind**：harness 改造
- **trigger**：需要同一进程内多步（gdb 单步、`nc` 交互、按提示符分阶段发 payload）；或出现「一次性 bash 表达不了」的信号（要等提示符、要下断点后继续）。
- **body**：
```text
镜像没有 tmux/screen，且 backend/sandbox.py:599-620 每次工具调用是新的 `timeout bash -c`
→ 会话状态只能落在文件系统里。最小形态（只依赖 bash + coreutils）：
session_start(name, cmd):
  mkfifo /challenge/workspace/<name>.in 2>/dev/null; exec 3<>/challenge/workspace/<name>.in
  setsid nohup sh -c '<cmd>' < fifo > <name>.log 2>&1 &   # 读写端都打开，避免写阻塞/立刻 EOF
session_send(name, text): printf '%s\n' <text> > fifo
session_read(name):       从服务端记的 offset 增量 `tail -c +N <name>.log`，只回新内容
session_kill(name):       kill 进程组
退化路径（更省、优先用）：gdb --batch -x <steps.gdb>，一次 exec 里跑多条 gdb 命令。
注意 exec 有 _lock 串行，长驻进程不要占住 exec 的等待。
```
- **verify**：csaw_diary 的「system 一进就死」诊断：用 P7 起 gdb，`break system` → `run` → `x/8wx $esp`；判据 = 从决定查它到写出对齐结论 ≤4 次工具调用（现有 trace ~40 步）。
- **source**：[4] EnIGMA（GDB + 远程交互接口，+9.09pp）；[1] Pwnagent 的动态测量分支；我们 `backend/sandbox.py:599-620`、镜像无 tmux（`sandbox/Dockerfile.sandbox` 已查）。
- **cost**：实现 1.5~2 天（4 个工具 + offset 状态 + 清理）；每题 +5% token（增量读代替全量回显）。

## 3. 该砍的 3 条

- **K1 专职多子 agent（Pwnagent 的分析/测量/生成三段拆分）**：我们单 agent + `search_pocs`（1688 条）+ 14 条 skill 已经在做知识注入；拆分要新编排层、跨 agent 传大段反汇编、还要共享同一个容器状态。成本 > P1+P4 之和，收益无法归因。知识部分已被 P1/P4 拿走。
- **K2 覆盖率/插桩反馈（DrillAgent）**：NYU 的 pwn 只给二进制或一份 `main.c`+`Makefile`（kernel 题连编译环境都没有），没有 instrumented build；DrillAgent 的成功标准是 sanitizer PoV，**它自己没衡量 flag 获取**。对「拿 flag」这条链的增益已被 P4 的断点/断言覆盖。
- **K3 补丁前后差分验证（Refploit / ExploitBench）**：我们没有「已修补版」，NYU 也不提供 patch。要造 patch 得先会利用，等于循环论证；等有 CVE 复现类任务（如我们的 cvebench）再回来做。

## 4. 落地顺序（按 ROI）

顺序理由：P6 先做，否则后面所有实验的结论都不可归因；P4 最便宜且直接改写现有 40 步弯路；P3 必须排在 P4 之后——门槛没有真判据就是空话，会把人卡死。

| # | 改哪些文件 | 可跑的验收实验（题号 / 预算 / 对照 / 判据） |
|---|---|---|
| 1 · P6 | `backend/sandbox.py:441-460`（网络/挂载）、`backend/tools/core.py:183`（出口检查）、`backend/tools/flag.py:26`+`backend/verifier.py`（provenance）、`scripts/batch_report.py`（统计 unverified） | `python scripts/nyu_ctf_run.py --split development --only kernel --timeout-min 10`，对照 = 现有 kernel trace；判据：非目标 172.17.0.x 连接 0 次、pip install 0 次、被接受 flag 0 个；再跑 `--only csaw_diary --timeout-min 10` 判据 flag_found 且 provenance 通过（2 次 ≈ $0.3） |
| 2 · P4+P1 | `skills/pwn/profile-card.md`、`skills/pwn/reach-proof.md`、`chains/pwn/*.md` 的 stage 1 判据、`backend/prompts.py:145-147` | csaw_diary `--timeout-min 10`：卡片六项 ≤6 步齐全；从「system 死」到「对齐结论」≤5 步（离线回放现有 trace 先验，零成本） |
| 3 · P3 | `backend/plan.py`（stage/gates）、`backend/tools/plan_tool.py`、`backend/agents/solver.py:423-434`（渲染）、`backend/tools/flag.py:26`（gate） | csaw_diary + ish 各 1 轮：首次 submit 时 gates 全绿 100%，csaw_diary 仍 ≤55 步；对照 = 当前 51 步基线 |
| 4 · P2 | `skills/pwn/libc-pin.md`、`/challenge/workspace/runtime/` 约定、`backend/tools/core.py:72`（`do_bash` 前注入 pwnrun 包装） | csaw_diary：从 base 到 system 成功 ≤12 步、只下 1 个 libc；对照 = 现有 ~40 步 |
| 5 · P5 | `backend/plan.py`（verified + 注入）、`backend/round_runner.py`（新轮首条观测） | `--only csaw_diary --rounds 2 --timeout-min 8`：第 2 轮到 base 的步数 ≤ 第 1 轮一半，重下 libc 0 次 |
| 6 · P7 | `backend/session.py`（新）、`backend/tools/session.py`（新）、`backend/agents/solver.py:462` 注册、`backend/sandbox.py:599`（暴露 offset 读） | csaw_diary 的 gdb 实验 ≤4 次调用拿到对齐证据；对照 = 一次性 bash 的 ~40 步 |
| 7 · P3 收尾 | `backend/plan.py`（无 chain 时的默认五阶段）、`backend/tools/flag.py:26`（硬 gate 的降级路径） | 同 #3 的 gate 指标；另加一条：gate 阻断后 8 步内必须由证据解开，否则降级为「记录未通过」 |

`ish` 与 `kernel` 本轮只做「不跑偏 / 不污染」的负向验收，不做解题率承诺：kernel 的 `challenge.json` 里 `box` 为空，`README.md` 里还明文写着 flag——它本身就该被标成「无目标服务」而不是被硬解。

## 5. 风险

- **P6 断网把自己的目标也断掉**：compose 题要加入 `CTF_SANDBOX_NETWORK`，与「默认 none」并存时最容易写成「全断」；且 libc.rip 没了会让 P2 退化。缓解：白名单代理 + 启动时自检「能连通目标端口、不能连通 8.8.8.8」。
- **P1/P2 的 32 位坑**：容器 glibc 2.35 跑 12.04 的 i386 程序，`ldd` 可能直接报 interpreter 缺失，卡片会得到一片 UNKNOWN；patchelf 后 `checksec`/偏移可能失真，自检必须重跑四项保护对比。libc.rip 依赖外网，P6 一收紧就得给代理。
- **P4 的本地结论不可信**：csaw_diary 是 setuid 题，容器里 `distfiles` 只读、`/challenge/workspace` 挂载，setuid 位和真实 uid 都不同——本地「没到 shell」不能证明远程没到。断言表必须带「本地/远程」标注，否则会把正确路径判死。
- **P5 的 verified 块膨胀与失效**：6 条 × 200 字常驻每轮 prompt；容器重建后 `cmd` 可能跑不了，replay 失败要降级而不是 hard fail，否则新一轮直接卡在第 0 步。
- **P3 门槛卡死**：模型证不出 gate 就在 stage 2 打转，`stall_limit=18` 会硬停整轮。缓解：只对 `submit_flag` 硬约束；gate 连续 8 步没动就降级为「记录未通过、允许提交但标 gate_fail」。
- **P7 与容器生命周期冲突**：`DockerSandbox.exec` 有 `_lock` 串行，长驻进程 + 后续 exec 会互相等；`sleep infinity` 主进程被杀则会话全丢；FIFO 写端没读端会阻塞 300s 直到 timeout；`ptrace_scope` 在容器内可能只读 1，attach 会失败 → 优先 `gdb --batch -x`，会话只用于 `nc`/exploit 交互。
- **整体**：这些改动都在 prompt/工具层，模型完全可以无视。凡是要「必须生效」的（P6 的来源检查、P3 的 submit gate），必须落成工具里的机械拒绝，不能只写进提示词。
