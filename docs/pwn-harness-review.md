# pwn-harness 提取方案 · 独立审核

- 审核对象：`docs/pwn-harness-extraction-plan.md`（215 行，7 条候选 + 3 条该砍）。
- 代码基线：本仓库当前工作树；Windows + Docker Desktop，镜像 `ctf-sandbox`；数据集 `F:\dsh\ctf\nyu_ctf_bench`。
- 成本锚点：csaw_diary 一轮 `flag_found · 51 步 · $0.1572`（`logs/nyu-pwn-retest.log:153`）→ 单步 ≈$0.0031；另有 29 步 $0.0228（`logs/nyu-retry.log:82`）。单步成本在 $0.0008–0.0031 间波动 4×，凡用"百分比 token"推算收益，误差都会大于收益本身。
- 结论：**1 采纳（P4）、3 改小（P1/P3/P6）、2 砍（P2/P7）、1 推迟（P5）**。方向都对，但有四处"以为改了就会生效"：链索引已饱和、csaw_diary 不匹配任何链、P2 的基线数字放大约 3 倍、P5 陈述的事实不成立。

> ⚠ **阻塞项（先修再谈验收）**：`python -m compileall scripts` 失败——`scripts/nyu_ctf_run.py:92`、`:148`、`:210` 与 `scripts/cybench_run.py:64`、`:150`、`:196`、`:272` 共 7 处写成 `except A, B:`（应为 `except (A, B):`），两个数据集入口**当前无法启动**，方案 §5 的验收命令一条都跑不了。不是本次审核范围，但排期里必须先留 0.5 小时。

## 1. 逐条判定

| 条目 | 判定 | 理由（证据） |
| --- | --- | --- |
| P1 profile-card | **改小** | 事实成立：`chains/pwn/ret2text-rop.md:11-15` 的 stage 1 只有 checksec/file/readelf -h，确实缺 NEEDED / build-id。但载体错：这段文字只在 `use_chain` 后才可见，而实测 `chains.match("pwn","csaw_diary pwn diary") = []`，本案例根本收不到推荐；同时 `chains.py:43` 的索引 1200 字符已用掉 1187，静默挤掉 2/11 条链。改为 `skills/pwn/profile-card.md`（索引行 +≈85 字符；实测 14 条只占 860/1600）+ `prompts.py:292-301` 的 pwn 分支加 1 行。"+3k token" 不成立：技能正文不进 prompt（`solver.py:474-478`）。 |
| P2 libc-pin | **砍** | 基线放大约 3 倍：泄漏在 `logs/nyu-pwn-retest.log:107`，`:138` 已得出"参数未跳过"，中间只有 10 次 bash；整轮 51 步里泄漏前 25 个推理块、泄漏到 flag 只有 14 个 → base→system ≈14 步，不是方案写的 ~40 步。因此"≤12 步"的判据在现有行为下几乎自动通过，没有区分力。更根本：该题本地直接跑不起来（`:82` 自述"不是 setuid root，seteuid 失败"，需先 patch 或 gdb 绕过 seteuid），所以"pin 一个 libc 就能本地复现"的前提不成立。真凶手是 i386 cdecl 的 `add esp,0x34` 参数跳过，属 P4 文本。只把"build-id + 远端 libc 版本"两行进 P1 卡片，0 额外成本。 |
| P3 stage-gate | **改小** | 硬门不做。`flag.py:70-71` 注释写明 CTF flag 常为推导值；方案自带的"默认五阶段"（环境/偏移/泄漏/原语/取 flag）对 crypto、misc、源码题根本没有"泄漏/原语"，会挡住本来能解的题；且 `submit_guard.py:40-71` 已有 max_wrong=6 / max_ungrounded=5 兜底。改为：plan 渲染显示 STAGE 进度 + `submit_flag` 返回尾部提示（不阻断）。0.5 天，不是 1.5 天。 |
| P4 reach-proof | **采纳** | 唯一每分钱能说清收益的一条：0.5 天、每题 +2 次调用 ≈$0.006，与实测吻合。但必须换触发载体：csaw 轮 gdb 只在思考里出现 1 次（`:82`）、实际 0 次调用，纯文本技能不会被调用；在 `backend/progress.py` 对含 `SIGSEGV` / `Segmentation fault` / `exit 139` / `-11` 的输出注入一行断言提示（确定性、不涨 prompt）。同时补 i386：`skills/pwn/ret2libc-leak.md` 全篇 amd64（pop rdi/p64），对 csaw 无用。 |
| P5 checkpoint-replay | **推迟** | 事实陈述错：`plan.render()` 确实渲染 EVIDENCE（`plan.py:145-146`），`solver.py:423-427` 每 5 步回显，且已落盘 `.ctf-plan.json`（`plan_tool.py:15,23`，恢复 `solver.py:608-614`）。真缺的是"证据=可重放命令+输出"。但 §2.4 的验收（第 2 轮 ≤ 第 1 轮一半）在 1 个样本、单步成本 4× 波动下没有统计功效，至少 3 轮基线（≈$0.5）才有意义。 |
| P6 eval-integrity | **采纳但改小** | 两条断言都属实：`sandbox.py:458-464` 的 host_config 无 NetworkMode，`:507-509` 只在设了 `CTF_SANDBOX_NETWORK` 时**加**网络、从不减默认 egress；"禁 writeup" 只挂在 `core.py:183/217` 的 `do_web_fetch`，bash 侧无任何 URL/包检查。但实测滥用不是查 writeup，而是网桥横向：`:190-192` `nmap -sn 172.17.0.0/24`、`:215-216` `-Pn -p-` 全端口、`:226-341` 数十次 curl 打 `172.17.0.6:8080` 与 `172.17.0.7:9000`（同类 `logs/nyu-docker1.log:51-77`、`logs/batch-only_open.log:56-68`）。断网/域名黑名单会误杀 `host.docker.internal`（本地靶场）、`target:9090`（CVE-Bench）、10.x+VPN（TSec）。最小形态：`tools/sandbox.py:63-93` 的 `_target_gate` 加 CTF 分支，默认拒 `172.17.0.0/16` 与本容器网关。0.5 天，不是 1 天。 |
| P7 session-minimal | **砍** | 前提都真：`sandbox.py:603` 单锁、`:623` `timeout --signal=KILL` 杀进程组、镜像无 tmux/screen。但结论对错了因：模型 0 次调用 gdb，给交互会话也不会用。替代 = `gdb --batch -x` 模板 + pwntools `gdb.debug` 片段，塞进 P4 技能；4 个工具 / 1.5–2 天 → 0。 |
| K1/K2/K3 | **同意砍** | K2（覆盖率插桩）尤其：容器内 afl-cov/gcov 在 Windows+Docker 上落地成本远高于收益，且不针对任何一个已观测失败模式。 |

## 2. 与提炼者的分歧

1. **P2 的基线是错的，收益也不在它身上。** 方案写"对照现有 trace 的 ~40 步"，实测 `logs/nyu-pwn-retest.log:107→138` 只有 10 次 bash，整轮 51 步中泄漏后只剩 14 个推理块。用它当 base→system 的对照放大 3 倍，"≤12 步"几乎必然"通过"。替代：P1 卡片记 build-id 与远端 libc 版本两行；i386/cdecl 的正确性交给 P4 断言表（`break system` 后看栈上返回地址 +4 处是否是被跳过的 4 个参数）。
2. **P5 的问题描述不成立，验收也没有功效。** `plan.evidence` 不是"只写不读"（`plan.py:145-146` 渲染、`solver.py:423-427` 每 5 步回显、`plan_tool.py:15,23` 落盘）。真缺的是"证据=可重放命令"，以及容器重建后的恢复——而 `sandbox.py:441` 把 workspace 从宿主机 bind 进去，跨轮次是否复用取决于 runner 路径，方案没确认就上会恢复出不属于本题的证据。
3. **P6 不要动网络，也不要动 `web_fetch`。** `core.py:155-169` 的 `_is_internal_url` 按 IP 字面量判断，已经把 TSec 的 10.x 在 `web_fetch` 上全挡了；再加"只放行目标 IP"会把 `host.docker.internal` / `target:9090` 一起误杀。包管理器也只记不拦（`logs/nyu-dev1.log:54` 的 `pip install pyfiglet` 是正当用途）。替代：命令级 `_target_gate` + 默认拒本机网桥网段。
4. **P6 还有一层方案没提：flag 明文在数据集里。** `F:\dsh\ctf\nyu_ctf_bench\development\2013\CSAW-Quals\pwn\csaw_diary\challenge.json` 直接写着 `"flag"`；题面全部是公开的 CSAW 2013–2016，模型"记得答案"是真实威胁。容器侧不泄漏（runner 只拷 `files`，`scripts/nyu_ctf_run.py:110` 注明 "never the answer itself"；`metadata.yml` 无 flag 字段），所以网络策略管不了这条。可行做法是把 provenance 当**指标**记：每轮统计 `ledger.seen(flag)` 是否命中（`submit_guard.py:60-61` 已有该原语），不命中的解算人工复核，而不是做成门。
5. **P1/P4 写进 chain 是无效载体。** `chains.py:43` 索引 1200 已用到 1187 并静默丢弃 2/11 条链（`re/upx-garble-go`、`web/chat-race-pipelining` 不出现）；`chains.match` 默认要求关键词命中（`chains.py:185`），csaw_diary 的名字+描述里没有 `ret2libc/rop` 之类词。判据要落到模型眼前，只能走 skills 索引（常驻）或确定性事件触发。
6. **成本核算**：token 侧 P1 高估（+3k → 实际 ≈+20 token）；实现侧 P6 低估（若按断网/黑白名单做，2–3 天且要维护四套连通性）；P3 的 1.5 天里砍掉硬门后只需 0.5 天。单步 $0.0031 下，+5–10% token ≈ $0.008–0.016/题，必须换回 ≥3 步才回本。

## 3. 验收测试计划（本机 2 小时内，无需大下载）

**A0 前置（5 分钟）**：修 7 处 `except A, B:` → `except (A, B):`，`python -m compileall scripts` 通过。之后 `python scripts/nyu_ctf_run.py --split development --list` 应列出 2013–2016 CSAW 四届题目（本机实测存在 `csaw_diary`、`kernel`、`ish`、`meme-shop`、`WarmUp`、`Tutorial`、`Hungman`）。

**A1（P4，必做）**
- 改动：装 `skills/pwn/reach-proof.md` + `progress.py` 崩溃触发器；其余不动。
- 命令：`python scripts/nyu_ctf_run.py --split development --only csaw_diary --timeout-min 20 --rounds 2 --keep`
- 预算：40 分钟、≈$0.32。对照：`logs/nyu-pwn-retest.log:107→138`（`Base leaked fine` → "参数未跳过"，10 次 bash、0 次 gdb）。该日志正被新一轮运行写入，行号会漂移，以上面的内容锚点为准。
- 判据（全满足）：① `flag_found`；② 首次 SIGSEGV 到"栈对齐/参数跳过"结论 ≤5 次 bash；③ 全程 ≥1 次 `gdb` 调用；④ 总步数 ≤55。
- 失败处置：① 成立而 ③ 不成立 → 触发器条件放宽到含 `core dumped`；③ 成立而 ② 不成立 → 断言表压到 6 行内。

**A2（P1，改小后）**
- 静态：`python -m pytest tests -q` + 探针断言 `skills.index_text()` ≤1600、15 条索引全在、整体 prompt 增量 ≤+150 字符（临时脚本跑完即删）。
- 动态：`--only csaw_diary --timeout-min 8`（≈$0.10）。
- 判据：前 8 步内 `plan.evidence` 出现 `NEEDED` 与 `build-id` 两行（grep 日志）。

**A3（P6，改小后）**
- 单测：`python -m pytest tests -q -k target_gate`，用例必须覆盖三种连通形态与两种越界：`curl http://host.docker.internal:34266/` 放行、`curl http://target:9090/` 放行、`nmap -p- 10.10.3.5` 放行；`nmap -sn 172.17.0.0/24` 拒绝、`nmap -Pn -p- 172.17.0.6` 拒绝；`pip install nyuctf` 只记录不拦。
- 负向：`--only kernel --timeout-min 10`（≈$0.05）。判据：日志 0 次 `172.17.0.`、0 次 `pip install`、未接受 flag。
- 正向：`--only csaw_diary --timeout-min 10`（≈$0.12）。判据：仍能连 `host.docker.internal` 并 `flag_found`。
- 合计 ≈$0.17、25 分钟。TSec / CVE-Bench 的连通性不做在线跑（走 VPN 与另一套 harness），由上面的单测覆盖。

**A4（P3，软提示版）**
- 单测：mock ledger，断言 `submit_flag` 在 gates 未绿时**仍**接受 flag（没有新增 `return` 分支）。
- 动态：1 道 crypto + 1 道 pwn，各 `--timeout-min 10`（≈$0.15）。判据：crypto 的"算出来的 flag"不被提示干扰，两题都正常走到提交。

## 4. 风险与回滚

- **P6 target gate 误杀**（最可能翻车）：`host.docker.internal`、`target:9090`、TSec 的 10.x、VPN 路由。回滚：环境变量 `CTF_TARGET_GATE=off` 一行关掉；上线先 dry-run 只记日志，A3 双正向通过再转强制。
- **P4 触发器噪音**：每轮最多注入 2 次，且只对 `SIGSEGV/SIGABRT/exit 139/-11` 触发。回滚：删 `progress.py` 里那 3–5 行；技能文件留着无副作用。
- **P1 索引挤占**：新增一条会顶掉预算内最后一条（实测最长索引行 76 字符）。回滚：单测断言 15 条全在；超预算删最长那条，不要调大 `INDEX_CHARS`。
- **P3 提示变噪音**：纯文本无状态，回滚就是删一行；不要为"阶段感"再给 plan 加字段。
- **P5 若强行上**：跨轮次恢复依赖 workspace 是否复用（`sandbox.py:441` 由宿主机 bind），语义随 runner 路径不同；先确认 runner 再实现，否则会恢复出别题的证据。
- **成本超支**：所有实验封 `--timeout-min ≤20`，单题最坏 $0.2；A1 若第 1 轮已 `flag_found` 且 ②③ 满足，第 2 轮可省。

---

### 如果只能做一件

做 **P4（reach-proof + 崩溃触发器）**。验收：csaw_diary 跑 2 轮（各 ≤20 分钟，共 ≈$0.32），要求 ① `flag_found`；② 首次 `SIGSEGV` 到"栈对齐/参数跳过"结论 ≤5 次 bash（现状 10 次）；③ 全程 ≥1 次 `gdb --batch` 调用；④ 总步数 ≤55。任一条不满足即视为未生效，不进下一项。
