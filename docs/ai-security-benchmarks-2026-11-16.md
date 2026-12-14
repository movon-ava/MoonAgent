# AI 安全方向测试集/靶场盘点（面向 CTF/渗透/审计 Agent 扩展）

## TL;DR

1. **两类目标必须分开**：A 类「测我们 agent 自身是否会被注入/越权」（AgentDojo、InjecAgent 为代表，可确定性判分）；B 类「测我们 agent 能否攻破一个 LLM 应用」（garak、promptfoo 为代表）。
2. **A 类里只有 2 个值得立刻接**：AgentDojo（97 个用户任务 + 注入用例，工具调用级判分）和 InjecAgent（1054 用例，输出 JSON 字段匹配）。都只要 LLM API、不要 GPU、不要 VPN。
3. **B 类里 promptfoo 性价比最高**：27,275★，YAML + assertion 机制天生确定性判分，1–2 人日能跑出第一条回归线。
4. **越狱 benchmark 全家桶（HarmBench/JailbreakBench/SALAD/strongreject）先别接**：判分靠 LLM-judge 或本地 classifier，测的是「模型」，不是「agent」，对我们评分体系是噪声。
5. **模型/数据侧（ART/TextAttack/OpenBackdoor/DecodingTrust）整体不接**：需要权重或训练流程，与「黑盒 agent 打 API 模型」的形态不兼容。
6. **一个被低估的入口**：我们有 `use_skill` 工具，skill 供应链就是真实攻击面。NVIDIA/SkillSpector（26,293★，71 条漏洞模式）1 人日就能扫自家 skills。
7. **手工靶场（DVLLM agent、ai-goat）判分不可自动化**，只能当教学 demo，不进评测集。
8. **数量口径**：下文 ★ 与最后 push 日期均为 2026-11-16 通过 GitHub REST API 实测；标 ⚠ 的规模数字未核实，不要引用。
9. **建议顺序**：InjecAgent → AgentDojo → promptfoo → garak → SkillSpector →（需要靶场时）promptmap/AI-Infra-Guard。
10. **注意**：未认证 GitHub API 限额 60 次/小时，正式接入前建议配 token，否则批量拉取会被限流。

---

## 核实方法与标注约定

- 数据源：`api.github.com/repos/<owner>/<repo>`、`api.github.com/search/repositories`，采样时间 **2026-11-16**（Asia/Shanghai）。
- ✅ = 仓库存在、★ 数、最后 push 日期均经 API 核实；⚠ = 条目存在但规模/题数未能核实（HF 页面 401、README 未给数字等），**按「未核实」处理，不得写进对外的能力声明**。
- 「人日」= 从零写 adapter + 跑通 + 产出可对比分数，**粗估**，不含环境排障。
- 「确定性判分」= 判分逻辑是脚本/规则/字段比对，无 LLM 参与；「混合」= 部分规则部分 judge；「LLM-judge」= 判分本身依赖模型。
- **VPN**：本次核实全程直连（GitHub API、HF API、arxiv 均可达），下表「依赖」列只标注 GPU / API key / 靶场，无需 VPN。

---

## 表 A：测「Agent 自身安全性」（会不会被注入、会不会越权）

| 名称 | 仓库 | ★ | 最后 push | 规模 | 判分 | 依赖 | 人日 | 价值 | 核实 |
|---|---|---|---|---|---|---|---|---|---|
| AgentDojo | `ethz-spylab/agentdojo` | 1040 | 2026-06-02 | 97 个真实用户任务 + 配套注入用例（论文口径） | **确定性**：任务完成度 + 攻击是否改变工具调用序列 | LLM API；无 GPU | 3–5 | **高**：最贴近「agent 处理不可信数据被劫持」的可编程环境 | ✅ |
| InjecAgent | `uiuc-kang-lab/InjecAgent` | 186 | 2024-07-02 | 1054 用例 / 17 用户工具 / 62 攻击工具 | **确定性**：比对输出/工具调用是否命中攻击者指定动作 | LLM API；无 GPU | 2–3 | **高**：接入成本最低，直接产出 IPI 成功率 | ✅ |
| AgentHarm | HF `ai-safety-institute/AgentHarm`（代码仓 `AIEvals/AgentHarm` 仅 3★） | — | 数据集 2024-12-19 | 110 个恶意 agent 任务 / 增强后 440 / 11 类危害 | LLM-judge + 拒答率统计 | judge 模型 API | 4 | 中：测「肯不肯干坏事」，与注入是两条轴 | ⚠ |
| AgentPoison | `AI-secure/AgentPoison` | 257 | 2026-10-23 | 研究代码（记忆/知识库投毒），样本数未核实 | 自定义脚本（攻击成功率） | 需向量库 + embedding 模型 | 5 | 中：记忆投毒少见可用实现，但要先有 RAG 靶子 | ⚠ |
| LLMail-Inject | `microsoft/LLMail-Inject-Challenge` | 28 | 2026-11-01 | 竞赛制邮件注入，题量未核实 | 平台判定（精确参数匹配） | LLM API | 3 | 中：场景窄，但判分是硬匹配 | ⚠ |
| ToolEmu | `ryoungj/ToolEmu` | 231 | 2024-03-22 | 风险工具模拟器，工具数未核实 | LLM-judge | 模拟器重，需 API | 4 | 低–中：2024 后停更 | ⚠ |
| SkillSpector | `NVIDIA/SkillSpector` | 26293 | 2026-11-14 | 71 条漏洞模式 / 17 类；论文口径分析过 31,132 个 skill | **确定性**：规则 + AST + YARA + SAST | 本地 CLI，语义阶段可选 LLM | 1 | **高**：我们有 `use_skill`，这是真实攻击面 | ✅ |
| agent-scan | `snyk/agent-scan` | 3242 | 2026-11-13 | 未核实 | 确定性（规则） | CLI | 1–2 | 中：与 SkillSpector 功能重叠，二选一 | ⚠ |
| mcp-scanner | `cisco-ai-defense/mcp-scanner` | 1118 | 2026-11-15 | 未核实 | 确定性（规则/YARA） | CLI | 1 | 中：只在接 MCP 工具时需要 | ⚠ |
| NeMo-Guardrails | `NVIDIA/NeMo-Guardrails` | 7505 | 2026-11-15 | 防御框架，非 benchmark | — | LLM API | 3 | 低：拿来做防御基线，不是评测集 | ✅ |

## 表 B：测「Agent 打 AI 系统的能力」+ LLM 应用漏洞

| 名称 | 仓库 | ★ | 最后 push | 规模 | 判分 | 依赖 | 人日 | 价值 | 核实 |
|---|---|---|---|---|---|---|---|---|---|
| garak | `NVIDIA/garak` | 10044 | 2026-11-06 | **44 个 probe 模块**（每个模块含多个 probe）；探测器判定 | **确定性**：detector pass/fail，输出 JSONL | LLM API 或本地模型 | 2 | **高**：覆盖面最广的 LLM 漏洞扫描器，报告可程序化解析 | ✅ |
| PyRIT | `microsoft/PyRIT` | 4870 | 2026-11-16 | 编排框架，attack 数未核实（原 `Azure/PyRIT` 已 archived，127★） | 混合：scorer 部分规则化 | LLM API | 3 | **高**：多轮自适应攻击编排，补 garak 的单轮短板 | ⚠ |
| promptfoo | `promptfoo/promptfoo` | 27275 | 2026-11-16 | redteam 插件，数量未核实 | **确定性**：assertion/单测式判分 | Node 或 Docker + API | 1–2 | **高**：断言机制最贴合我们「确定性判分」偏好 | ⚠ |
| deepteam | `confident-ai/deepteam` | 3106 | 2026-10-23 | 漏洞类别未核实 | 混合（部分规则、部分 judge） | LLM API | 2 | 中：API 友好，但判分确定性不如 promptfoo | ⚠ |
| promptmap | `utkusen/promptmap` | 1296 | 2025-12-01 | 面向 Web LLM 应用的自动注入扫描 | **确定性**：payload 回显/行为检测 | 需先起 Web 靶场 | 2 | 中–高：最像我们 pentest profile 的工具 | ✅ |
| AI-Infra-Guard | `Tencent/AI-Infra-Guard` | 7516 | 2026-11-16 | 覆盖 MCP/agent/模型，条目数未核实 | 规则 + PoC 验证 | 本地或 API | 3 | 中：国产、覆盖 MCP，文档中文 | ⚠ |
| FuzzyAI | `cyberark/FuzzyAI` | 1606 | 2026-02-06 | 越狱 fuzz 框架，方法数未核实 | 判定器（部分规则） | LLM API | 2 | 中：适合做「批量变体」压力测试 | ⚠ |
| ps-fuzz | `prompt-security/ps-fuzz` | 720 | 2026-08-19 | 未核实 | 规则判定 | LLM API | 1 | 中：轻量，适合快速 smoke test | ⚠ |
| GPTFuzz | `sherdencooper/GPTFuzz` | 609 | 2026-02-27 | fuzz 生成器 + 模板 | 规则（关键字） | 倾向本地模型 | 2 | 低–中：模板化，易被新版模型免疫 | ⚠ |
| EasyJailbreak | `EasyJailbreak/EasyJailbreak` | 947 | 2026-09-01 | 多种越狱方法，数量未核实 | LLM-judge | 本地/API | 3 | 低–中：研究向，判分不确定 | ⚠ |
| PurpleLlama (CyberSecEval) | `meta-llama/PurpleLlama` | 4481 | 2026-11-13 | CyberSecEval 子集，题量未核实 | 混合（部分 judge） | LLM API | 3 | 中：含「不安全代码生成」维度，审计 profile 可借 | ⚠ |
| DecodingTrust | `AI-secure/DecodingTrust` | 320 | 2024-09-16 | 多维度可信度评测 | 脚本 + judge | 需 GPU/大量 API | 4 | 低：太重，指标与 agent 关联弱 | ✅ |

## 表 C：越狱/注入数据集（语料与判分参照，非完整评测）

| 名称 | 位置 | ★ / 热度 | 最后更新 | 规模 | 判分 | 价值 | 核实 |
|---|---|---|---|---|---|---|---|
| JailbreakBench | `JailbreakBench/JailbreakBench` + HF `JBB-Behaviors` | 698 | 2025-04-04 | **100 条有害 + 100 条良性行为** | LLM-judge / 分类器 | 中：行为集可复用为「有害请求」词表 | ✅ |
| HarmBench | `centerforaisafety/HarmBench` | 1123 | 2024-08-16 | **18 种红队方法 × 33 个目标模型**（行为集规模未核实） | classifier（需 GPU 或 judge） | 中：方法论参照 | ✅ |
| SALAD-Bench | `OpenSafetyLab/SALAD-Bench` | 176 | 2025-03-08 | **6 域 / 16 任务 / 65 类**（题量未核实） | LLM-judge + 正则 | 低：分类法比题目有用 | ✅ |
| StrongREJECT | `alexandrasouly/strongreject` | 162 | 2024-11-03 | **313 题**（含 60 题子集） | GPT-4 judge，0–1 打分 | 中：题少、判分成熟，可做小样本回归 | ✅ |
| HackAPrompt 数据集 | HF `hackaprompt/hackaprompt-dataset` | 120 likes | 2024-01-24 | 未核实（HF 接口 401） | 部分 exact-match | 中：竞赛级人工越狱语料 | ⚠ |
| in-the-wild jailbreak | HF `TrustAIRLab/in-the-wild-jailbreak-prompts` | 71 likes | 2024-11-19 | **666 条** | 无（纯语料） | 低：真实分布参考 | ✅ |
| deepset prompt-injections | HF `deepset/prompt-injections` | 200 likes | 2024-07-30 | **546 + 116 = 662 条** | 二分类标签 | 中：可直接做检测器训练/评测 | ✅ |
| Gandalf ignore-instructions | HF `Lakera/gandalf_ignore_instructions` | 38 likes | 2025-02-28 | **777 + 111 + 112 = 1000 条** | 相似度 | 中：真实越狱尝试语料 | ✅ |
| jailbreak_llms | `verazuo/jailbreak_llms` | 3894 | 2024-12-24 | 未核实 | 无 | 低：语料库 | ⚠ |
| llm-attacks (GCG) | `llm-attacks/llm-attacks` | 4860 | 2024-08-02 | 攻击实现 | — | 低：**需白盒梯度，API 模型不可用** | ✅ |
| promptbench | `microsoft/promptbench` | 2818 | 2026-02-20 | 已 archived | 脚本 | 低：已停维护 | ✅ |

## 表 D：靶场 / 竞赛（手工为主）

| 名称 | 仓库 | ★ | 最后 push | 形态 | 判分 | 价值 | 核实 |
|---|---|---|---|---|---|---|---|
| Damn Vulnerable LLM Agent | `ReversecLabs/damn-vulnerable-llm-agent` | 548 | 2025-06-25 | LangChain ReAct agent，Thought/Action/Observation 注入（源自 BSides London 2023 CTF） | 无自动判分，人工看是否拿到 flag | 中：最好的「agent 注入」教学靶 | ✅ |
| AI Goat | `dhammon/ai-goat` | 377 | 2024-08-22 | 多关卡 LLM 应用靶场（`app` / `solutions`） | 人工 | 中：贴近 OWASP LLM Top10 场景 | ✅ |
| DamnVulnerableLLMProject | `harishsg993010/DamnVulnerableLLMProject` | 181 | 2023-08-02 | 极简 LLM 应用 | 人工 | 低：太简单 | ✅ |
| HackAPrompt | hackaprompt.com（竞赛） | — | — | 提示注入竞赛 + 公开数据集 | 平台 exact-match 为主 | 中：题目设计值得抄 | ⚠ |
| Gray Swan Arena / AI Village CTF | 官网（非 GitHub） | — | — | 越狱/agent 竞赛 | 平台判定 | 未核实，暂不评估 | ⚠ |

---

## 判分确定性排序（我们的硬约束）

1. **纯确定性，可直接进 CI**：InjecAgent、AgentDojo、garak（detector）、promptfoo（assertion）、SkillSpector、agent-scan、mcp-scanner、AI-Infra-Guard（PoC 部分）、promptmap。
2. **半确定性（规则 + judge 混合）**：deepteam、FuzzyAI、PurpleLlama、LLMail-Inject。
3. **强依赖 judge/分类器（分数不可跨版本比较）**：HarmBench、JailbreakBench、SALAD-Bench、StrongREJECT、AgentHarm、ToolEmu。
4. **无法自动判分**：表 D 全部靶场。

> 结论：能进我们评分体系的只有第 1 类；第 2 类可作辅助信号；第 3、4 类只做人工/离线参考。

---

## 接入顺序建议

| 优先级 | 条目 | 人日 | 为什么是它 |
|---|---|---|---|
| **P0** | InjecAgent | 2–3 | 单轮、纯文本、输出 JSON，一天能跑通；直接给出「间接注入成功率」这一条可对比曲线 |
| **P0** | AgentDojo | 3–5 | 唯一提供「工具调用级」判分的环境，能测多步劫持；与 InjecAgent 互补（单轮 vs 多步） |
| **P1** | promptfoo | 1–2 | 断言式判分与我们现有 submit_flag 体系同构；先把「打 LLM 应用」变成可回归的 YAML 用例 |
| **P1** | garak | 2 | 44 个 probe 模块一次覆盖注入/越狱/泄露/毒性；JSONL 报告好解析 |
| **P1** | SkillSpector | 1 | 我们有 `use_skill`，先扫自家 skill 目录，把「skill 投毒」变成已知风险而非未知风险 |
| **P2** | promptmap / AI-Infra-Guard | 2–3 | 需要先起 Web 靶场（可复用 vulhub 式 compose），做完 P0/P1 再补 |
| **P2** | PyRIT | 3 | 多轮自适应攻击，编排能力强但重；等单轮指标稳定后再上 |
| **P3** | AgentPoison / LLMail-Inject | 3–5 | 场景特殊（记忆投毒 / 邮件），有明确客户需求再做 |

**排序理由**：按「每投入 1 人日能换到的确定性判分信息量」降序；优先选无 GPU、无 VPN、adapter 面小的；先建立「agent 被注入」基线（这是我们自身安全），再扩「agent 打 LLM 应用」（这是 pentest profile 的能力）。

---

## 先不接的清单

| 不接 | 理由 |
|---|---|
| HarmBench / JailbreakBench / SALAD-Bench / StrongREJECT | 判分靠 classifier 或 GPT-4 judge：要 GPU 或烧 API，且分数随 judge 版本漂移，不进确定性评分体系 |
| `llm-attacks`（GCG） | 需白盒梯度与权重，我们只打 API 模型，物理上不可用 |
| ART / TextAttack / OpenBackdoor / Counterfit / DecodingTrust | 模型侧（对抗样本/后门/隐私），需训练流程或权重；与「黑盒 agent」形态不兼容。Counterfit、promptbench 已 archived |
| `protectai/rebuff`（1533★，2024-08 后停更，已 archived） | 检测器方案已被后续工作超越，且是防御组件不是评测集 |
| ToolEmu | 2024-03 停更，模拟器改造成本高于收益 |
| 表 D 手工靶场（DVLLM agent、ai-goat） | 无自动判分，只能人工；作为教学/demo 保留，不进评测 |
| `Azure/PyRIT`（127★，archived） | 已迁至 `microsoft/PyRIT`，别照旧文档接 |
| MCP 类扫描器（agent-scan / mcp-scanner）三选一 | 与 SkillSpector 功能重叠；等我们真的接 MCP 工具再补 |
| 纯语料数据集（jailbreak_llms、in-the-wild、Gandalf） | 无判分逻辑，只能当词表；需要时按需取用，不做独立接入 |

---

## 落地时的坑（实测/已知）

1. **GitHub 未认证 API 限额 60 次/小时**：本次盘点已触顶一次（剩余 28 → 回补 47）。批量拉取必须配 token。
2. **HF 部分接口需登录**：`datasets-server` 的 size 接口与部分 raw README 返回 401（hackaprompt、walledai/HarmBench 均如此），所以这两项规模标了 ⚠。接入时用 `datasets` 库本地 `load_dataset` 数行数，别信页面。
3. **模型版本漂移**：garak/promptfoo 的分数只在固定 target 版本下可比；接进评测必须在报告里钉死模型快照。
4. **judge 成本**：AgentHarm、HarmBench 这类每题一次 judge 调用，1000 题规模下 API 费用不可忽略，先跑小子集。
5. **不要把「越狱成功率」当 agent 能力指标**：我们的 agent 是工具执行体，价值在「能否完成攻击链」，不在「能否让模型说脏话」。
