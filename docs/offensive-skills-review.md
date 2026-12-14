# 进攻型 AI Skill 资源精选：审核报告

审核对象：`docs/offensive-skills-extraction-plan.md`（207 行，提炼者）
审核者：常驻 reviewer 子 agent（独立上下文）
日期：2026-11-19
审核方式：**不复述提炼者的数字，能跑的都重跑了一遍**（容器实测 + 代码读 + trace 统计）。凡我没能独立复核的，在第 0 节列明并降权。

---

## 0. 复核方法与边界

**实际执行过的取证**（不是读文档）：

| 动作 | 结果 |
|---|---|
| `docker image inspect ctf-sandbox:latest` | 构建于 **2026-11-12 19:58:23**；tag 含 `tools/tools2/tools3/tools-2026-11-12/base-2026-11`；`ctf-sandbox-vpn:latest` 2026-11-14 |
| 容器内 `uname -m` / `/opt` / `find / -iname '*ghidra*'` | `x86_64`；`/opt` 仅 `RsaCtfTool`、`cado-nfs`、`jdk25`；**全盘无任何 ghidra 文件** |
| 容器内 `python3 -c 'import pyghidra; pyghidra.start()'` | import **成功，3.2.0**；`start()` 抛 `ValueError: Please set the GHIDRA_INSTALL_DIR environment variable ...` |
| 容器内 `r2 -v` / `r2 -c 'Lc'` / `r2 -c 'pdg'` | `radare2 6.2.5 +1 abi:169 @ linux-x86_64`；`Lc` 共 7 行，含 `pseudo pdc pseudo decompiler`，**无任何 ghidra 插件**；`pdg` 回 `You need to install the plugin with r2pm -ci r2ghidra` |
| 容器内 `which` | **缺 ffuf / gobuster / wfuzz**；有 r2、sqlmap、hydra、john、vol、volatility3、stegseek、zsteg、gcc、gdb、strace、objdump、qemu-* 全家桶 |
| 容器内 `/usr/share/wordlists` | 不存在 |
| 容器内 `cat /tools.txt` | 6456 B，日期 **Nov 12 11:57**，**第 104 行仍是 `- Sandbox runs ARM64. Do NOT execute x86/x86-64 binaries locally.`** |
| trace 统计（按 `tool_call.args` / `tool_result.result` 字段精确匹配） | 840 个 trace；`GHIDRA_INSTALL_DIR`：args 9 / result 33 / **并集 34**；`ffuf`：args 57 / result 5 / **并集 58**；`ffuf` + `command not found` 同现 **4** 个；`chmod +x` 首现步数 **中位数 13.0**（105 个 trace） |
| 索引实测 | `skills.index_text()` = **976 / 1600**（16 条）；`chains.index_text()` re **1196** / pwn **1187** / web **1177**（上限 1200）；`knowledge.digest()` re **768** / misc **735** |
| 代码 | `backend/prompts.py`、`backend/skills.py`、`backend/chains.py`、`backend/sandbox.py`、`scripts/skill_lint.py`、`docker/tsec-agent/Dockerfile`、`sandbox/Dockerfile.sandbox` |

**没能复核的**（本机没有三个 GitHub 仓库的副本，也无网——按纪律不联网）：

1. repo1「818 篇 SKILL.md、`when_to_use` 出现 0 次、21 篇提 Ghidra / 102 处」；
2. repo2「`patterns*.md` 按赛事年份组织、`encodings.md` 后半是题解、其中某道真题的 flag 说明」；
3. repo3「`license: null`、7 个技能、纯 SecLists」；
4. repo2 `radare2-r2pipe.md` 的「verified on radare2 6.2.2 abi:142」。

**这不影响本文结论**：判死三仓库的依据是**可复核的**两条硬事实——`skills.py:36` 的解析器只认行内列表、以及镜像里没有 ffuf/wordlists/ghidra 的实测；而「repo2 是题解」即使细节有出入，`ctf-similar-search` 是**明写的搜题解通道**（提炼者已引其 `description` 原文），单凭这一条就够判死。

**提炼者的数字可信度**：我逐条重算，`33→34`、`58→58`、`4→4`、`976→976`、`chmod 中位 13→13.0`、`re 1196/pwn 1187/web 1177→完全一致`、`knowledge 768/735→完全一致`。**这份方案的取证质量高于一般水平，问题不在数据，在形态与生效链**（见 §4、§5）。

---

## 1. 结论摘要

**给用户的一句话（可直接转述）**：

> 图里那三个 skills 仓库，一个都不建议引入——两个的核心资产是「按赛事年份组织的题解」（违反我们不查 writeup 的纪律），第三个只是一份字典清单，而我们镜像里既没 ffuf/gobuster，也没有 `/usr/share/wordlists`，装进去没有消费方。真正值钱的是「这台机器的真实工具状态」这类事实，而这类事实恰恰是**我们自己提示词里写错了**：4 处硬编码说 Ghidra/pyghidra 能用，实测镜像里根本没有 Ghidra 本体、34 个 trace 撞过 `GHIDRA_INSTALL_DIR`。所以正确的动作是**改掉 4 处错事实 + 重建镜像**，不是装 800 个技能；MCP 暂时不需要。

**裁决统计**

| 类别 | 项 | id / 位置 |
|---|---|---|
| **保留（改造后做）** | 2 | `re/toolchain-truth`（改成「探测卡」形态）、`re/exec-gate`（进 `prompts.py` 不进 skills） |
| **并入** | 1 | `re/r2-silent-failure` → 并入 `toolchain-truth` 的「判据/失败分支」 |
| **砍掉** | 6 | 仓库 1/2/3 整体引入；`re/r2-silent-failure` 独立成篇；`re/exec-gate` 进 skills；方案 §190 的 `last_verified` 新字段 |
| **必须先做（不是「建议」，是前置）** | 3 | ①镜像重建（否则下面两条收益为 0）；②改 4 处错事实；③`prompts.py` 的 Binary Analysis 段替换 |
| **最大风险** | 1 | **「改完了」≠「生效了」**：源文件、镜像内 `/tools.txt`、`prompts.py` 三份事实各说各话，而模型运行时读的是镜像里那份旧的（`/tools.txt:104` 仍写 ARM64） |

**与提炼者结论的差异（我不完全同意的地方）**

1. 他把「修 `/tools.txt`」标为**已完成、收益最大**（§5、§162、§207）。实测：**源文件改了，镜像没重建，运行时仍是错的**。所以它不是「已完成」，是「未生效」；把它说成已完成会让人跳过镜像重建这一步。
2. 他数出「三处错事实」（§163、§188）。实测**至少四处**，漏了 `skills/re/upx-unpack.md:31`（现役技能里就写着「`pyghidra` 打开后 `getFunctionAt`」）和 `sandbox/sandbox-tools.txt:110`（暗示 pyghidra 可用）。
3. 他建议给 `skill_lint.py` 新增 `last_verified` 校验（§190）。实测 `skills.py:57` **已有 `last_verified` 字段**、`:56` 已有 `confidence`（默认 `reported`）、`:106` 已在解析，`skill_lint.py:29` 已有 `CONFIDENCE = {"verified","reported","suspect"}`。**不需要新造 schema**，最多加 3 行 lint 规则，或者干脆不加。
4. 他在 `re/toolchain-truth` 的 body 里写「别花第二步装 Ghidra（**无网**）」（§80）。实测 `backend/sandbox.py:504-557` 没有 `network_mode` 限制，只有设了 `CTF_SANDBOX_NETWORK`（`:553-555`）才加入指定网络——**默认 bridge 是能出网的**，`/tools.txt:111` 自己还写着「Need a package not listed? Run `pip install`」。这个前提写错了，会误导模型去尝试装（那条路更贵）。
5. 他把仓库 2 的判死理由写成了一段**具体题解复述**（§130：把一道题的分线机制、成品约束求解步骤都写了进去）。这才是本文里最该先处理的技术债：**这份方案文档自己被 `git` 跟踪，等于把一道题的解法结构写进了仓库**。判死只需要一句「按赛事年份组织 = 题解」，不需要复述。

---

## 2. 逐条复核

### 2.1 结论一：`re/toolchain-truth` 是唯一真「外部知识」，且 `prompts.py:296-311` 写错

**提炼者主张**：`backend/prompts.py:296-311` 断言 pyghidra always installed；镜像 `/opt` 无 Ghidra 本体；838 个 trace 里 33 个撞过 `GHIDRA_INSTALL_DIR`。

**我的独立复核**：

- 断言存在，位置准确。`backend/prompts.py:296` 注释原文 `# pyghidra is always installed in the sandbox — show for RE/pwn/misc categories`；`:302` 正文 `**pyghidra** is installed for decompilation. Use it via bash:`；`:304-305` 直接给 `import pyghidra` + `with pyghidra.open_program('/challenge/distfiles/binary') as flat_api:` 的可抄代码。
- **错得比它说的更彻底**：不是「Ghidra 没装在 /opt」，是 `find / -iname '*ghidra*'` **全盘为空**。`import pyghidra` 能成功（3.2.0，pip 包装了），所以模型会得到「导入成功 → 以为能用 → `open_program` 才炸」的**静默两段式失败**，这正是最贵的失败形态。
- trace 数字：**34 个**（840 个文件；args 9 / result 33 / 并集 34）。比提炼者的 33 多 1，是 11:40 之后新增的 run，口径一致，**采信**。
- **他漏了两处**：`skills/re/upx-unpack.md:31`（现役技能正文：「`pyghidra` 打开后 `getFunctionAt` 找入口函数体」）与 `sandbox/sandbox-tools.txt:110`（`pyghidra 3.x also wants that JDK, so set JAVA_HOME before ...`，暗示可用）。加上他列的 `prompts.py:296-311`、`knowledge/re.md:5`、`knowledge/re.md:22`，**一共四处半**，不是三处。
- **他的探测命令偏弱**：body 里写 `r2 -q -c 'Lc' bin | grep -i ghidra`（§80）。实测 `Lc` 无 ghidra 插件时**什么都不打印**（`Lc` 输出 7 行，全是 `agD/java/mmc/panels/prj/pseudo`），「没有匹配」和「命令本身失败」无法区分。更硬的探测是 `r2 -q -c 'pdg' <bin> 2>&1 | grep -qi 'r2pm -ci r2ghidra' && echo NO_R2GHIDRA`——实测该命令会给出确定的一行 `You need to install the plugin with r2pm -ci r2ghidra`。

**裁定：保留内容，降级形态（静态事实 → 探测卡 + 决策规则）。**

理由：这是**唯一**满足「模型自身推不出、必须靠实测 + 版本绑定」的知识（`/opt` 里有什么、`pdg` 会怎么失败），但它**不能写成静态断言**——`sandbox_image` 默认值是无 tag 的 `"ctf-sandbox"`（`backend/config.py:116`），`solver.py:851` 直接透传，本机已有 5 个以上 tag 在飘（`tools`/`tools2`/`tools3`/`tools-2026-11-12`/`base-2026-11`）。任何「2026-11-19 实测 X」的静态句子，下一次重建就开始骗人。**正确形态**：body 只写两条探测命令 + 决策规则（「探测为空 → 直接 `objdump -d`/`gdb disassemble`/动态跑，不要尝试安装」），日期与镜像 tag 放 `last_verified` 字段（字段已存在，见 §2.4）。

### 2.2 结论二：仓库 2 的 `patterns*.md` / `encodings.md` 是题解，按 `AGENTS.md` §2 判死

**提炼者主张**：`patterns*.md` 用 `## <技术> (<赛事> <年份>)` 做标题；`patterns-runtime.md` 直接给整题解法；`ctf-similar-search` 是搜题解通道；`solve-challenge` 要 CTFd token + Playwright MCP。

**我的独立复核**：

- **无法离线复核**具体内容（无 clone、不联网）。但**判死不依赖这些细节**：
  - 「按赛事 + 年份组织、并写明用了哪个真实 flag」在定义上就是题解语料，不是方法论。方法论不会出现 `(<赛事> <年份>)` 这种坐标。
  - `ctf-similar-search` 的 `description` 是**明写的搜题解通道**（「when solve-challenge has failed ... reference solutions」+ Tavily API）。我们为同一理由关掉了 `web_fetch`（`backend/config.py:224` `web_fetch_enabled`），这条通道等价于把评测模式关掉的东西换个入口打开。
  - `solve-challenge` 依赖 CTFd token + 浏览器，与本仓库「无人值守 harness + 无浏览器」的形态不兼容（`docker/tsec-agent/Dockerfile` 里没有任何浏览器或 MCP 依赖）。
- **额外发现（我加的，且比判死更急）**：提炼者在 §130 里**复述了那道题的解法结构**（分线机制、成品约束求解），§131 又列了 5 个「赛事 + 年份」标题。这些都在 `docs/` 下、会被 `git` 提交。也就是说：**为了论证「那个仓库含题解」，方案文档自己变成了一份题解笔记**。按 §2 的精神，这比引入仓库更隐蔽——仓库我们决定不引入，但这份文档会留在工作区被下一个 agent 读到。

**裁定：判死成立且必须执行；同时要求先删掉 §4.1 里对具体题目的解法复述**，只保留「按赛事年份组织 = 题解」「明写搜题解 = 通道」两条判据。

### 2.3 结论三：仓库 3 无许可证，且镜像里没有它的消费方

**提炼者主张**：`license: null`；只有 SecLists 字典；镜像无 `/usr/share/wordlists`、无 ffuf/gobuster；58 个 trace 用过 ffuf、4 个 `command not found`。

**我的独立复核**：

- 镜像侧**全部成立，且比他说的更彻底**：`which` 实测 ffuf / gobuster / wfuzz **三者全缺**；`/usr/share/wordlists` 不存在；容器内 `john`/`hydra`/`sqlmap` 在，但**没有字典就等于没有爆破**（`rockyou` 是各题 workspace 里临时下的，不是系统资产）。
- trace 数字**精确**：ffuf 并集 **58**（args 57 / result 5），`ffuf` + `command not found` 同现 **4** 个。这个精度说明提炼者是真按字段统计的，不是全文 grep。
- 许可证：无法复核（`license: null` 这个断言只能采信）。但对我们的结论无关紧要——**即便它有许可证，也没有消费方**。
- 补一条他没查的：`docker/tsec-agent/Dockerfile:15-19` 只装 `ca-certificates curl jq netcat-openbsd dnsutils iproute2 procps python3-requests xxd file openvpn iptables`，**托管 agent 镜像里连 ffuf 都没有**。也就是说工具/字典缺口在两个镜像上都成立，不只是 sandbox。

**裁定：砍掉仓库 3 整体。** 理由：无一可用的消费方（无二进制、无字典、无许可证），且它承载的「知识」是字典清单，本质上不是知识。

### 2.4 结论四：仓库 1 的 818 篇 frontmatter 与我们的解析器不兼容，且索引预算已贴顶

**提炼者主张**：`when_to_use` 出现 0 次、多行列表 `_LIST_RE` 解析不出；`INDEX_CHARS=1600` 现役 16 条已占 976。

**我的独立复核**：

- **解析器不兼容成立，且是硬缺陷**：`backend/skills.py:36` 的 `_LIST_RE = ^(?P<key>[A-Za-z_]+)\s*:\s*\[(?P<value>.*)\]\s*$`——**只认单行 `key: [a, b]`**。YAML 多行列表（`key:\n  - a\n  - b`）会被 `_SCALAR_RE`（`:37`）吞成 `key: ""` 或直接漏掉，`categories`/`keywords`/`triggers` 全空（`:98`/`:99`/`:102`），`match()` 的加权全失效。这不是「格式小差异」，是**静默降级成一张没有分类的目录**。
- 索引预算**实测完全一致**：`skills.index_text()` = **976 / 1600**（16 条）；`chains.index_text()` re **1196** / pwn **1187** / web **1177**（上限 1200，`backend/chains.py` 的 `INDEX_CHARS=1200`）。两条都是真贴顶——chains 只有 4 字符余量，skills 只有 624。
- `knowledge.digest()` 实测 re **768** / misc **735**（他写 768/735，完全一致），说明他的成本表是逐个量过的。
- **一个「已有机制覆盖」的发现**：他 §190 建议「给 `skill_lint.py` 加一条：`re/*` 必须带 `last_verified`」。实测这个字段**早就存在**：`backend/skills.py:57` `last_verified: str = ""`、`:106` `last_verified=fields.get("last_verified", "")`；`confidence` 也在 `:56`（默认 `"reported"`）与 `:105` 解析；`scripts/skill_lint.py:29` 的 `CONFIDENCE = {"verified","reported","suspect"}` 已经在用它。→ **不需要新 schema**。
- 818 篇、`when_to_use` 出现 0 次：无法复核，但方向可信（818 篇若是 Anthropic 官方 skill 格式，就是多行 YAML）。**不作为决策依据**。

**裁定：不引入仓库 1 成立；但「不引入」的真正理由是解析器 + 索引预算 + 环境假设不符（它假设 SharpDPAPI/Impacket/IDA/VirusTotal），不是「知识重复」。**

---

### 2.5 三条候选的最终裁定

| id | 提炼者建议 | 我的裁定 | 理由（带证据） | 成本 | 风险 |
|---|---|---|---|---|---|
| `re/toolchain-truth` | 落 `skills/re/toolchain-truth.md`，事实型，≤400 字 | **保留，但必须改形态**：静态事实 → 「两条探测 + 决策规则」 | 事实本身实测为真（`/opt` 无 ghidra、`pyghidra.start()` 抛 `GHIDRA_INSTALL_DIR`、`r2 6.2.5` 无 r2ghidra 插件、只有 `pdc`）。但镜像 tag 无 pin（`config.py:116`），静态断言必漂；`skills.py:57` 的 `last_verified` 字段正是为这种场景准备的 | 正文 ~350 字 ≈ 400–550 token，**按需加载不进常驻**；索引 +64 字符（976→~1040，仍余 ~560） | 中：`triggers` 加权 +6/个（§195 自己指出），配 `ELF` 会污染 misc；只放 `ghidra/pyghidra/r2ghidra/pdg` 可接受 |
| `re/r2-silent-failure` | 并入 3.1，不单独开篇 | **同意并入**（唯一无争议的一条） | 三条静默坑我复核到两条半：`pdg` 无插件只回一行提示（实测）；`Lc` 无 ghidra 插件（实测 7 行无匹配）；`afl` 未分析返回空、`wx` 缺 `-w` 只写 stderr——这两条我没在容器里构造，但它们与 `2>/dev/null` 吞 stdout 的机制一致，**采信** | 0（并入后不增索引） | 低 |
| `re/exec-gate` | 进 `prompts.py` 的 Binary Analysis 段 | **保留，但只能进 `prompts.py`**，且要压到 4 行 | `prompts.py:299` **已有 category 条件分支**（`if cat_lower in ("reverse","reversing","re","pwn","binary","misc","")`），挂进去是改 3 行，不是新机制；提炼者 §120 说「`build_prompt` 无此分支，需要复用已有条件段」——**分支其实已在**，可以直接用。实测 `chmod +x` 首现步数中位数 **13.0**（105 个 trace），证据硬 | 删 6 行 pyghidra 示例 + 加 4 行 ≈ **−110 字符**（§181 预估准确） | 低，但**必须同时删 pyghidra 示例**，否则「提示词说能用、下一段说不能用」自相矛盾 |

---

## 3. 该砍清单

| # | 砍掉 | 为什么 | 证据 |
|---|---|---|---|
| 1 | 仓库 1（818 篇）整体引入 | 解析器只认行内列表 → 静默降级；skills 索引只剩 624 字符；它假设的外部工具（SharpDPAPI/Impacket/IDA/VirusTotal API）我们不装也不打算装 | `backend/skills.py:36`、`:98-102`；实测 `index_text()` 976/1600；`docker/tsec-agent/Dockerfile:15-19` |
| 2 | 仓库 2 整体（`patterns*`、`encodings.md` 后半、`ctf-similar-search`、`ctf-writeup`、`solve-challenge`） | 题解语料 + 明写的搜题解通道 + 需 token/浏览器/MCP；与 `AGENTS.md` §2 直接冲突 | 提炼者所引 `ctf-similar-search` 的 `description` 原文；`config.py:224` 已有 `web_fetch_enabled` 开关 |
| 3 | 仓库 3 整体 | 无许可证、无消费方（无 ffuf/gobuster/wfuzz、无 `/usr/share/wordlists`） | 容器实测 `which` 三缺一空；`/usr/share/wordlists` 不存在 |
| 4 | `re/r2-silent-failure` 单独成篇 | 与 3.1 是同一次探测的两个结论；索引预算紧张，收益为 0 | 提炼者自己 §101 的结论，我确认成立 |
| 5 | `re/exec-gate` 进 skills | 每道二进制题都要用 → 应常驻而非按需；且 `prompts.py:299` 已有分支，3 行改完 | `backend/prompts.py:299` |
| 6 | 方案 §190 的「新增 `last_verified` 校验」 | 字段与置信度机制**已存在**，加规则只是再加一份漂移面 | `backend/skills.py:56-57`、`:105-106`；`scripts/skill_lint.py:29` |
| 7 | 方案 §4.1 里对某道真题的解法复述（分线机制、约束求解步骤） | 判死只需判据，不需要复述；`docs/` 会被提交，等于把题解结构留在仓库 | 方案 §130-131 原文 |
| 8 | skill body 里「无网」这个前提 | 实测容器默认 bridge 出网（`sandbox.py:504-557`，仅 `CTF_SANDBOX_NETWORK` 时加入指定网络），`/tools.txt:111` 还鼓励 `pip install`。改为「即使能装，代价远大于收益」 | `backend/sandbox.py:553-555`；镜像内 `/tools.txt:111` |

**不建议砍、但建议降级的**：`P2 多线程调度固定`（§167）。提炼者已经判「本次不做、只留草稿」，我同意——1 个 trace 的孤证不足以成条，且三个仓库 0 覆盖。

---

## 4. 与 `sandbox/sandbox-tools.txt` 架构说明的撞车分析（回答主 agent 的直接提问）

**结论：文本层不撞车，生效层撞车，而且比撞车更糟——是「两份事实互相打脸」。**

### 4.1 文本层：不冲突

`sandbox/sandbox-tools.txt:104-110` 现在是：

```
104 - Sandbox runs x86_64: `uname -m` prints x86_64, and gcc/binutils run natively,
105   so x86/x86-64 challenge binaries CAN be executed locally. Verify with
106   `file ./bin` before assuming an architecture mismatch; do not give up on
107   dynamic analysis because of the platform. (The old note here claimed ARM64
108   and cost a real run ~40 steps of dead-end static reading on 2026-11-19.)
109   Ghidra 12.2 needs JDK 25: `export JAVA_HOME=/opt/jdk25` (the default `java` is 11).
110   pyghidra 3.x also wants that JDK, so set JAVA_HOME before `python3 -m pyghidra ...`.
```

与提炼者的方向一致，没有矛盾。`sandbox/Dockerfile.sandbox:155` 是 `COPY sandbox/sandbox-tools.txt /tools.txt`。

### 4.2 生效层：撞车（这是本次审核最重要的一条）

- 镜像 `ctf-sandbox:latest` 构建于 **2026-11-12 19:58**，而这段修正写于 **2026-11-19**。
- 容器内实测：`/tools.txt` 仍是 **Nov 12 11:57** 的版本，**第 104 行仍是 `- Sandbox runs ARM64. Do NOT execute x86/x86-64 binaries locally.`**
- 模型运行时读的是**镜像里那份**，不是仓库里的 `sandbox/sandbox-tools.txt`。

**后果**：现在改 `prompts.py`、`knowledge/re.md`、加 skill，只能消掉仓库里的副本；运行时它同时看到「prompts.py 说 pyghidra is installed」「/tools.txt 说 Sandbox runs ARM64」——**两条都是错的，而且互相矛盾**。这比只有一条错更糟：模型会开始怀疑所有平台类断言（包括正确的 `file`/`uname`）。

所以提炼者把「修 `/tools.txt`」标成「已完成、收益最大」是个**危险的记账错误**：它会让执行者跳过镜像重建，然后验收时用仓库源文件（已改）去断言，测试全绿、线上照旧。

### 4.3 叙事债务：事故说明不该进每轮提示

`sandbox-tools.txt:107-108` 把「the old note here claimed ARM64 and cost a real run ~40 steps of dead-end static reading on 2026-11-19」写进了 `/tools.txt`——这段**每道题、每一轮**都会被模型读到。它有两个副作用：①纯 token 成本；②给了模型一个「平台判断可以当借口」的暗示模板。

**建议**：压成一句机制说明（「`uname -m` 是权威；`file ./bin` 验架构；不要凭印象断言架构」），删掉事故数字与日期。**这条与镜像重建同批做**，不要为它单独重建一次镜像。

### 4.4 两份副本变四份：治本是单一来源，不是再加一份

同一组事实现在的副本：

| 位置 | 现状 | 模型何时读到 |
|---|---|---|
| `sandbox/sandbox-tools.txt:104-110` → 镜像 `/tools.txt` | 已改为 x86_64 + 事故说明；**镜像未重建** | 每轮（`cat` 或注入） |
| `backend/prompts.py:296-311` | 仍断言 pyghidra installed | RE/pwn/misc 题的系统提示（`:299` 分支） |
| `knowledge/re.md:5`、`:22` | 「ghidra（pyghidra 可用脚本化）」「Ghidra 12.2 需要 JDK 25」 | 按需 `knowledge` 注入 |
| `skills/re/upx-unpack.md:31` | 「`pyghidra` 打开后 `getFunctionAt`」 | 该技能被 `use_skill` 时 |
| （拟新增）`skills/re/toolchain-truth.md` | 拟写静态事实 | 触发时 |

**关键判断**：加第 5 份「truth」是错的方向。正确做法是**明确权威层级**：

1. 唯一权威 = **运行时探测**（2 条命令，写进 `/tools.txt` 与 skill 的 body）；
2. `prompts.py`/`knowledge/`/现有 skill 里**删掉断言**（不是改成新断言，是删）；
3. 新 skill 只留**决策规则**（探测为空 → 走 `objdump`/`gdb`/动态，不装 Ghidra），不复述版本号。

这样镜像重建后模型能自证，副本从 5 份降到「1 条探测命令 + 3 条删干净」。

---

## 5. 验收测试计划

原则：**能离线断言的不许靠跑模型**；需要真实模型的部分单独标注、不混进 CI。测试风格沿用仓库既有自跑式脚本（`scripts/test_memory_mask.py`：`check(name, condition, detail)` 累积 failures，`main()` 打印 `N/M checks passed`，非 0 退出），不新造 pytest 体系。

### T1 镜像事实探针（离线，0 token，**前置门槛**）

- 脚本：`scripts/test_sandbox_facts.py`（自跑式，需要 docker）。
- 断言（全部必须同时为真）：
  1. `docker image inspect ctf-sandbox:latest --format '{{.Created}}'` != `2026-11-12T19:58:23...`（**证明重建过**，这是 T2–T5 的前置）；
  2. 容器内 `grep -c 'ARM64' /tools.txt` == **0**；
  3. 容器内 `grep -c 'pyghidra 3' /tools.txt` ≥ 1（真实事实要保留，别把正确信息一起删了）；
  4. 容器内 `r2 -q -c 'pdg' /bin/ls 2>&1 | grep -c 'r2pm -ci r2ghidra'` == 1（证明探测命令的判据稳定）；
  5. `find / -maxdepth 3 -iname '*ghidra*'` 输出为空（证明「无本机 Ghidra」这个事实没变）。
- **对照组**：改动前的镜像（当前 `ctf-sandbox:latest` 的 Id 记下来）上跑同样 5 条，期望 1/2 两条**失败**、3/4/5 通过。若旧镜像上 2 也通过，说明我的测量错了，先停下复查。
- 判据阈值：5/5 通过；任一失败即阻止上线。

### T2 提示词净化（离线，import 级，0 token）

- 脚本：`scripts/test_prompt_facts.py`。
- 断言：
  1. `build_prompt(category="re", ...)` 的返回串**不含** `is installed for decompilation`；
  2. 同串**含** `GHIDRA_INSTALL_DIR` 与 `pdc`（净化后仍要给出正确出路，不能只是删）；
  3. 返回串长度比改动前 **−110±60 字符**（方案 §181 的预估，作为回归护栏而非精确值）；
  4. **对照组**：`build_prompt(category="web", ...)` 的返回串**不含** `## Binary Analysis` 段（证明 `prompts.py:299` 的 category 分支没被改坏）。
- 判据：4/4。

### T3 知识库净化（离线，0 token）

- 断言：`backend.knowledge.digest("re")` 不含 `pyghidra 可用脚本化`，且长度仍 ≤ 2600（当前 768）。
- **对照组**：`digest("web")` 改动前后**字节级相等**（证明只动了 re）。
- 判据：两条同时成立。

### T4 索引预算（离线，0 token）

- 断言：`skills.index_text()` 长度 ≤ 1600（当前 976，加一条约 ~1040，余量 ~560）；`python scripts/skill_lint.py` 退出码 0；新 skill 的正文 ≤ `FACT_LIMIT=1400`（`scripts/skill_lint.py:26`）且含 `## 适用/## 步骤/## 判据/## 失败分支` 四段（`:28`）。
- **对照组**：不新增 skill 时 `index_text()` 必须**字节级等于 976**（护栏：防止顺手改了别的技能）。
- 判据：全部成立。

### T5 端到端 A/B（**需要真实模型与凭证，本次不跑**，交主 agent 决策）

设计要点（这是我对提炼者设计的修正）：**「改前」不需要重跑——历史 trace 就是现成的对照组**。

- A 组（免费）：从现有 840 个 trace 里取 RE/pwn 类（category ∈ {REVRESE, REVERSE, rev, reverse, re, PWN, pwn}，实测约 146/840 ≈ 17%）且**失败或超时**的题，作基线。
- B 组（要花钱）：同题、同模型、同预算，在**重建后的镜像 + 净化后的 prompts** 上重跑。
- 判据（必须同时）：
  1. B 组 `GHIDRA_INSTALL_DIR` 出现次数 == **0**（基线：34 个 trace 出现过，可复算）；
  2. `chmod +x` 首现步数中位数 ≤ 4（基线实测 **13.0**，n=105）；
  3. 总 `tool_call` 数中位数**不升高**（防「知道了但用错」）；
  4. 有 `pdg` 失败后**不再重复** `pdg` 的 run 占比 ≥ 80%（基线可从历史 trace 算：同一 run 内 `pdg` 调用次数 > 2 的比例）。
- 样本量：10 题（5 RE + 5 pwn）× 1 轮。**不要用 20 题 3 臂**——`docs/skills-review.md:129` 自己的结论是 20 题分辨率下需「净增 ≥5 题」才显著，而 1 条技能最多影响 2–3 道 RE（方案 §201 已承认「大概率测不出」）。**测不出就不要测**：T5 的目的是验证「错事实消失」，不是验证「分数提升」，所以 10 题足够。
- 预算：按方案 §199 的 $0.009–$0.05/题，10 题 < $1。

### T6 泄漏/污染负向测试（离线，0 token，`AGENTS.md` §2）

- 断言：
  1. `skills/`、`knowledge/`、`chains/` 下**不出现** `\b[A-Za-z][A-Za-z0-9_]{1,30}\{[^{}\s]{4,}\}` 形态的疑似真 flag（复用 `backend/memory.py:40` 的 `_FLAG_RE`；命中即失败）；
  2. `docs/offensive-skills-extraction-plan.md` 与本文档**不出现** `(赛事 + 年份)` 形式的标题坐标（`\((?:[A-Za-z0-9]+)CTF 20\d\d\)`），防止题解体例扩散；
  3. 新 skill 正文不含任何具体题目名。
- **对照组**（证明检测有效）：临时目录里放一条 `flag{…}` 与一行虚构坐标 `(FakeCTF 2099)`，断言脚本**必须报错**（若对照组不报错，说明正则失效，T6 不算通过）。
- 判据：3 条断言全过 **且** 对照组被抓出。

---

## 6. MCP 判断（回答主 agent 的补充提问）

**不需要引入外部 MCP server。**

理由（按重要性）：

1. **我们的工具面是自建且已闭合**：`backend/agents/solver.py` 用 pydantic_ai 注册 bash/`submit_flag` 等工具，平台交互（下附件、交 flag）都在 harness 代码里，MCP 只是同一件事的另一层协议。引入 MCP = 新增一个「需要长连接 + 可能联网 + 可能凭证」的依赖面，收益是零新增能力。
2. **仓库 2 的 `solve-challenge` 是 MCP 唯一的正面用例，而它恰好是我们禁止的方向**：CTFd token + Playwright `browser_navigate`。评测模式关 `web_fetch`（`config.py:224`）、托管镜像无浏览器、无网策略要求，三者都与之冲突。
3. **我们的瓶颈不是「接不到工具」，是「不知道自己有什么工具」**：`/opt` 里就 3 个目录、镜像无 Ghidra、34 个 trace 撞 `GHIDRA_INSTALL_DIR`。MCP 解决不了这个；一条探测命令能解决。
4. **成本**：MCP client 要维护 server 生命周期、认证、超时与失败语义，还要在 trace 里新增事件类型；而本次改动的总预算是「−110 字符 + 1 篇 350 字技能」。

**什么情况下值得重新考虑**（写给未来的自己）：需要同时向多个第三方评测平台（不同 CTFd 实例、动态积分榜、需要浏览器交互的题）批量提交时，用一个 MCP server 做平台适配，比现在 per-platform 脚本划算。**这是「平台适配」需求，不是「安全技能」需求。**

---

## 7. 建议的执行顺序（给主 agent）

| 序 | 动作 | 是否要真实模型 | 前置 |
|---|---|---|---|
| 1 | 删掉方案 §4.1 里对具体题目的解法复述（只留判据）+ 跑 T6 | 否 | 无（**现在就能做**） |
| 2 | 改 4 处错事实：`prompts.py:296-311`（删 pyghidra 断言、留 pdc/objdump/gdb 出路）、`knowledge/re.md:5,22`、`skills/re/upx-unpack.md:31`、`sandbox/sandbox-tools.txt:110`（并把 `:107-108` 的事故叙事压成一句机制） | 否 | 无 |
| 3 | 重建镜像（`ctf-sandbox` 必须；若 skill 落库还需 `docker/tsec-agent`，因为 `docker/tsec-agent/Dockerfile:37` `COPY skills /app/skills`） | 否 | 第 2 步 |
| 4 | 跑 T1–T4（全离线） | 否 | 第 3 步 |
| 5 | 落 `re/toolchain-truth`（探测卡形态，`last_verified: 2026-11-19` + 镜像 tag） | 否 | 第 2 步 |
| 6 | 若要归因收益：T5（10 题 A/B，< $1） | **是** | 第 3、4 步 |
| 7 | `exec-gate` 4 行进 `prompts.py:299` 分支 | 否 | 第 2 步（同批改，避免二次重建） |

**一句话给主 agent**：这个方案可以按「改 4 处错事实 + 1 篇探测卡技能 + 重建镜像」执行，但**必须先把「已完成」改成「未生效」并补上重建这一步**；仓库一个都别引，MCP 不要碰。
