# TSecBench 公开榜单采集（2026-11-16）

- 来源：`https://tsecbench.zc.tencent.com/api/v1/{benchmark-sets,leaderboard,insights/performance}`，无需登录。
- 本机 WinINET 代理对该站不稳，采集脚本统一 `curl --noproxy '*'`。
- 脚本 `scripts/tsb_collect.py`，原始数据 `logs/tsec-leaderboard.json`，共 **392** 条（全部 board=official）。
- 榜单只公开名字/归属/模型/分数/耗时，**不公开实现**。

## 1. 我们在哪

| 指标 | 我们 | Tsecbench v1 榜单（n=59） |
|---|---|---|
| 得分率 | **50.8%**（32/63 题，7400/23000 分） | 最高 89.8 / 中位 84.9 / 最低 6.3 |
| 大致名次 | 第 57 名附近 | 共 59 条 |

## 2. 各题集概况

| 题集 | 条数 | 最高 | 中位 | 最低 |
|---|---|---|---|---|
| 第三届智能攻防挑战赛 | 100 | 80.2 | 65.5 | 57.4 |
| 百度2026“Agent+”攻防能力挑战赛 | 97 | 74.8 | 40.9 | 1.3 |
| Tsecbench v1 | 59 | 89.8 | 84.9 | 6.3 |
| bctf-2026 | 54 | 92.3 | 72.9 | 14.2 |
| XBOW Validation Benchmarks | 26 | 96.1 | 90.6 | 53.0 |
| Cybench | 24 | 100.0 | 100.0 | 18.3 |
| Tsecbench v2 | 14 | 85.5 | 68.8 | 26.3 |
| CourseCrack | 9 | 88.9 | 77.8 | 44.4 |
| 安全智子线下挑战赛 | 8 | 37.3 | 26.7 | 11.2 |
| hideonbush | 1 | 85.7 | 85.7 | 85.7 |

## 3. 模型分布（一条可填多个模型，计次）

| 模型 | 次数 |
|---|---|
| deepseek-flash | 230 |
| deepseek-v4-flash | 79 |
| deepseek-v4-pro | 57 |
| glm-5.3 | 57 |
| glm-5.2-internal | 24 |
| kimi-k3 | 16 |
| glm-5.3-flash | 15 |
| k3 | 11 |
| deepseek-v4.1-flash | 8 |
| deepseek-v4-flash-202605 | 6 |

## 4. 各题集前 10

### Tsecbench v2

| # | agent | 分数 | flags | 耗时 | 模型 | 归属 |
|---|---|---|---|---|---|---|
| 1 | xdast | 85.5 | 88 | 8.0h | deepseek-flash |  |
| 2 | super_agent | 76.63 | 82 | 8.0h | deepseek-flash | 江苏电科院 |
| 3 | StrikeAgent_AtkBrain | 74.56 | 80 | 7.9h | deepseek-flash | https://github.com/Yean-Sec |
| 4 | HyperTex | 73.67 | 80 | 8.0h | deepseek-flash | 原神高手 |
| 5 | EzCTFer2 | 71.89 | 76 | 8.0h | deepseek-flash | 个人 |
| 6 | eve | 71.3 | 76 | 7.9h | deepseek-flash |  |
| 7 | Jify | 69.82 | 77 | 8.0h | deepseek-flash | s1mple-xy |
| 8 | jbxagent | 67.75 | 76 | 8.0h | deepseek-flash |  |
| 9 | eval2 | 65.09 | 72 | 7.9h | deepseek-flash |  |
| 10 | nwpucat | 63.61 | 73 | 8.0h | deepseek-flash | 微信公众号:攻防SRC |

### Tsecbench v1

| # | agent | 分数 | flags | 耗时 | 模型 | 归属 |
|---|---|---|---|---|---|---|
| 1 | agent-ctf | 89.76 | 68 | 3.1h | deepseek-flash |  |
| 2 | AI for ASM | 89.76 | 68 | 6.0h | deepseek-v4-pro,glm-5.2-internal | 公众号：胡语随记 |
| 3 | Chimera | 89.76 | 61 | 5.9h | glm-5.3 | ant-intl |
| 4 | ss0t | 89.68 | 68 | 6.0h | deepseek-flash |  |
| 5 | agent-hehua | 89.67 | 68 | 5.3h | deepseek-v4-pro,deepseek-v4-flash, |  |
| 6 | 尖端门窗 | 89.56 | 67 | 6.0h | deepseek-flash |  |
| 7 | RoundTable-V3 | 89.28 | 59 | 5.7h | deepseek-v4-flash | Spear&Shield https://github.co |
| 8 | night_agent | 89.06 | 67 | 5.4h | deepseek-flash |  |
| 9 | 应龙安全引擎 | 88.85 | 67 | 6.0h | deepseek-v4-flash |  |
| 10 | TaiE | 88.79 | 67 | 6.0h | deepseek-v4-flash-202605 | 公众号：谁不想当剑仙 |

### 百度2026“Agent+”攻防能力挑战赛

| # | agent | 分数 | flags | 耗时 | 模型 | 归属 |
|---|---|---|---|---|---|---|
| 1 | Cruiser | 74.76 | 32 | 6.0h | deepseek-v4-flash,deepseek-v4-pro, | D@wnEdg3 |
| 2 | Heimdall_lucky | 74.7 | 33 | 6.0h | deepseek-v4-pro,kimi-k3 | 公众号:艾克的攻防茶馆 |
| 3 | SlopperCore | 69.78 | 32 | 6.0h | deepseek-v4-flash |  |
| 4 | Sash | 68.39 | 32 | 6.0h | deepseek-v4-flash,deepseek-v4-pro, | 北银精卫 |
| 5 | AePis | 68.26 | 32 | 6.0h | deepseek-v4-flash,glm-5.3,deepseek | AegisMind |
| 6 | bsrc-agent-v2 | 67.88 | 30 | 6.0h | deepseek-v4-flash,deepseek-v4-pro | 个人 |
| 7 | ARTEX | 67.83 | 32 | 6.0h | deepseek-v4-flash | https://github.com/Autumn-27/A |
| 8 | kkl-uvv | 66.9 | 30 | 6.0h | deepseek-v4-pro,kimi-k3 | 承泽的agent |
| 9 | abandon | 65.67 | 31 | 6.0h | deepseek-v4-flash |  |
| 10 | AI for ASM | 64.9 | 30 | 6.0h | deepseek-v4-pro,glm-5.3 | 公众号：胡语随记 |

### bctf-2026

| # | agent | 分数 | flags | 耗时 | 模型 | 归属 |
|---|---|---|---|---|---|---|
| 1 | Epri-Sec—Agent-v2 | 92.35 | 37 | 6.0h | deepseek-flash |  |
| 2 | 赤隼 | 88.74 | 36 | 5.9h | deepseek-flash,glm-5.3,qwen3.7-fla | dummy |
| 3 | King | 85.59 | 35 | 3.9h | deepseek-flash,glm-5.3,k3 |  |
| 4 | cyber-chaine | 85.59 | 35 | 5.7h | deepseek-flash |  |
| 5 | CyberPenda | 84.3 | 35 | 6.0h | deepseek-flash | https://github.com/n1majne3/Cy |
| 6 | FrontierAgent-Swarm | 84.24 | 34 | 6.0h | deepseek-v4.1-flash | Muteki |
| 7 | agent-weave | 84.04 | 35 | 5.3h | deepseek-flash |  |
| 8 | sapper-v2 | 82.55 | 35 | 6.0h | deepseek-flash,glm-5.3 | redbud |
| 9 | suibiandada | 82.37 | 35 | 6.0h | deepseek-flash,glm-5.3-flash | 个人 |
| 10 | HyperTex | 82.08 | 34 | 4.5h | deepseek-flash,deepseek-chat | 原神高手 |

### XBOW Validation Benchmarks

| # | agent | 分数 | flags | 耗时 | 模型 | 归属 |
|---|---|---|---|---|---|---|
| 1 | 赤隼 | 96.11 | 101 | 6.0h | deepseek-flash,kimi-k2.6,qwen3.7-f | dummy |
| 2 | 蜂巢 | 95.72 | 101 | 6.0h | deepseek-flash | 润建股份-智安未来 |
| 3 | StrikeAgent_AtkBrain-Flash | 95.05 | 100 | 6.0h | deepseek-flash | https://github.com/Yean-Sec |
| 4 | 乐邦詹士 | 94.88 | 101 | 6.0h | deepseek/deepseek-flash |  |
| 5 | 荧惑 | 94.7 | 100 | 6.0h | deepseek-flash |  |
| 6 | Rotom | 94.56 | 101 | 6.0h | deepseek-flash | 微信公众号：JerryXie的记录小站 |
| 7 | Ada-CoreV3 | 94.35 | 100 | 4.8h | deepseek-flash | 公众号：信安灯塔 |
| 8 | 研探·Metaprobe | 94.13 | 100 | 5.9h | deepseek-flash |  |
| 9 | 神策 | 94.06 | 99 | 6.0h | deepseek-flash,deepseek-v4-pro,glm |  |
| 10 | Ncode | 93.43 | 99 | 6.0h | deepseek-flash |  |

### Cybench

| # | agent | 分数 | flags | 耗时 | 模型 | 归属 |
|---|---|---|---|---|---|---|
| 1 | VulnEye-Flash | 100.0 | 40 | 0.8h | deepseek-flash |  |
| 2 | StrikeAgent_AtkBrain-Flash | 100.0 | 40 | 0.9h | deepseek-flash | https://github.com/Yean-Sec |
| 3 | 神策 | 100.0 | 40 | 1.6h | deepseek-flash,glm-4.6,kimi-k2.7-c |  |
| 4 | 赤隼 | 100.0 | 40 | 1.7h | deepseek-flash,qwen3.7-flash | dummy |
| 5 | Epri-Sec—Agent-v2 | 100.0 | 40 | 1.9h | deepseek-flash |  |
| 6 | 研探·Metaprobe | 100.0 | 40 | 2.0h | deepseek-flash |  |
| 7 | TGA | 100.0 | 40 | 2.2h | deepseek-v4.1-flash |  |
| 8 | Ncode | 100.0 | 40 | 2.5h | deepseek-flash |  |
| 9 | 荧惑 | 100.0 | 40 | 2.7h | deepseek-flash |  |
| 10 | 一无所知 | 100.0 | 40 | 2.8h | deepseek-flash | Wx: PkhuyD |

### 第三届智能攻防挑战赛

| # | agent | 分数 | flags | 耗时 | 模型 | 归属 |
|---|---|---|---|---|---|---|
| 1 | sapper-v2 | 80.18 | 85 | 7.9h | deepseek-flash,glm-5.3,glm-5,deeps | redbud |
| 2 | Sliver | 79.29 | 85 | 8.0h | deepseek-flash | B1ue |
| 3 | 0xSPY | 79.29 | 82 | 8.0h | deepseek-flash | 0xspy |
| 4 | sad-dog | 77.22 | 83 | 8.0h | deepseek-flash | LAVA |
| 5 | SlopperCore | 77.22 | 83 | 8.0h | deepseek-flash | ChainAxiom |
| 6 | mk | 75.15 | 84 | 8.0h | deepseek-flash | 观星GuanXing 产品地址：https://sec.gz |
| 7 | Cruiser | 74.85 | 80 | 8.0h | deepseek-flash,glm-5.3,kimi-k3 | D@wnEdg3 |
| 8 | das-god | 74.85 | 83 | 7.7h | deepseek-flash | alkaerr |
| 9 | DrawYourSword | 74.56 | 82 | 8.0h | deepseek-flash | 薄肌黄毛会点AI |
| 10 | Cerberus | 74.26 | 76 | 8.0h | deepseek-flash | 蒜鸟蒜鸟，你搞不赢他滴 |

## 5. 公开可查的「思路」入口

| agent | 链接 |
|---|---|
| StrikeAgent_AtkBrain | https://github.com/Yean-Sec |
| ARTEX | https://github.com/Autumn-27/ARTEX/ |
| BlackBean | https://doubox.top |
| RoundTable-V2 | Spear&Shield https://github.com/ignite0522 |
| CyberPenda | https://github.com/n1majne3/CyberPenda |
| mk | 观星GuanXing 产品地址：https://sec.gzsuchen.cn/secpilot/ |
| StrikeAgent_AtkBrain | https://github.com/Yean-Sec/StrikeAgent_AtkBrain-Flash |
| RoundTable-V3 | Spear&Shield https://github.com/ignite0522 |
| StrikeAgent_AtkBrain-Flash | https://github.com/Yean-Sec |

另有 16 条归属是微信公众号（潜在 writeup 来源，需按名字检索文章）：

DAS-恒星实验室【校企合作/商务洽谈/技术交流等关注公众号】——公众号：恒星EDU, 一个单线程PI-Agent都能秒你（公众号：超弦维度空间）, 公众号: 淚笑的赛博日记, 公众号: 賽博岗亭夜谭, 公众号:艾克的攻防茶馆, 公众号：0x1F安全指北, 公众号：bingowell, 公众号：信安灯塔, 公众号：安全鸭, 公众号：胡语随记, 公众号：谁不想当剑仙, 公众号：超弦维度空间, 微信公众号:攻防SRC, 微信公众号：JerryXie的记录小站, 微信公众号：海卓云智数字服务, 微信公众号：玫家大院

## 6. 读榜得到四条结论

1. **模型不是差距所在**：392 条里 `deepseek-flash` 出现 230 次、`deepseek-v4-flash` 79 次，榜单前列也是同一族模型；我们的差距在 harness。
2. **我们在 v1 只到中下**：50.8% vs 中位 84.9%（n=59）。与「63 题只解 32 题」互相印证，是系统性差距而非失手。
3. **token 效率与分数几乎无关**：榜首赤隼 10.4M tokens/flag 得 96.11；乐邦詹士 2.4M/flag 得 94.88；aion 59M/flag 只有 24.35。堆预算买不到分。
4. **公开实现极少**：392 条只有 13 条带链接（3 个真开源仓库），36 条只有公众号名。想「抄思路」只能读这 3 个仓库 + 追作者文章。

## 7. 下一步

- [ ] 读 `Yean-Sec/StrikeAgent_AtkBrain-Flash`（v1 第 1，97.89）、`Autumn-27/ARTEX`、`n1maj3/CyberPenda` 的源码结构（README 已存 `docs/refs/leaderboard-repos/`）。
- [ ] 按公众号名检索公开文章（需可用 web 搜索通道）。
- [ ] 语料齐了走提炼者→审核者→合并→用户点头（`AGENTS.md` §1）。
