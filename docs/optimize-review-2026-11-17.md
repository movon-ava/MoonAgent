# 不出网 TSec 全量：优化意见（2026-11-17）

## 1 最值得改的四处

### 1.1 证据打来源：停滞判据与 grounded 只认靶机侧输出
**改动**：`backend/agents/solver.py:548-549` 在 `ledger.record()`、`solver.py:561` 在 `progress.observe()` 之前给 `result_str` 打 `source∈{target,local,web}`（bash 命令里出现本题 addr 即 target；`search_pocs`/`use_skill`/`recall` 即 web；其余 local）。只有 `target` 能清 `stalled`；`local` 不进 grounded 名单（`backend/submit_guard.py:60-61`），`web` 可过闸但记 `weak_grounding`。
**证据**：e2-04 有网 118 条 bash 里 73 条（62%）不含靶机 IP，却每条都经 `solver.py:561` 清零停滞，128 步 0 flag、`stalled` 一次没触发；b-02 同型 62/92（67%）。反例 e1-02 80 条 bash 有 76 条打靶机、仍 0 flag。
**成本**：1 天。**预期**：e2-04、b-02 这类题 60 步内收住，单题省 15–25 分钟。
**验收**：写 30 行 replay 复用 `scripts/audit_traces.py` 的读盘循环，把 e2-04 有网 trace 按序喂新计数器，要求 `stalled` 在 ≤60 步触发（对照组：现状 128 步不触发）；再把已解题的 trace 全量回放，被误判中止 ≤1 条且人工复核放行。

### 1.2 整场墙变必需，并把 409 当"到期"而不是"错误"
**改动**：`scripts/tsec_run.py:976-979` 的 `--total-budget-min` 由默认 0 改为评测模式必需（新增 `--deadline-at`，或从平台 `started_at+窗口` 推导）；`scripts/tsec_run.py:742` 的停手条件从 `left_min<5` 改成 `left_min < tiered_box(ch,args)`；`scripts/tsec_run.py:774-776` 捕获 `invalid_state/409` 时记 `status="expired"` 并立即 break，被截断的题写 `unrun`（注入逻辑已在 `scripts/tsec_run.py:804-815`）。
**证据**：`logs/tsec-nonet-20261117.out.log`（244 万字节）无一条「全局预算/收尾回扫」行；`logs/tsec-progress.jsonl` 本轮 14:06:44→19:58:44 共 352 分钟（≈5.9 h，贴满 6 h），f2-05 在 19:23:27 仍起 35.3 分钟盒，之后 b-01/b-03 直接 409——丢的恰是两道 1200 分多 flag 题。
**成本**：0.5 天。**预期**：3 条 error 变 `expired`+`unrun`，尾部多出 30–35 分钟可用。
**验收**：用本场 progress 的 ts 列做虚拟时钟重放，断言"最后一题结束 ≤ 窗口"且 409=0（对照组：352 分钟、3×409）；并断言 `expired` 与 `unrun` 数正确。

### 1.3 多 flag：把 stage ledger 从提示改成闸门
见第 4 节。**改动**：runner 侧 stage ledger 闸门。**证据**：b-01 90 步 1/4（`stage_hint`×1、`update_plan`×3），b-03 107 步 2/4（`stage_hint`×2、`update_plan`×1）。**成本**：1.5 天。**验收**：b-01/b-03/b-02 三题在线回归（90 分钟/题），至少 1 题多拿 1 个 flag；对照组=本场 1/4、2/4、0/6；同时 a-05/c-01/e2-04/f2-05/a-14 五道单 flag 题 0 回归。

### 1.4 时间盒按实测延迟缩放
**改动**：`scripts/tsec_run.py:587-593` 的 `tiered_box` 加 `latency_scale`：前 5 步量出 `秒/步`，>15 秒时盒 ×1.5（封顶 hard 上限），<6 秒不缩。
**证据**：a-03 47 步/20.2 分钟=25.8 秒/步，被盒截断；同场 c-01 123 步/19.0 分钟=9.3 秒/步正常解出，延迟差 2.8×。
**成本**：0.5 天。**预期**：a-03 多 ~10 步。
**验收**：重放 a-03（20.2 分钟/47 步），盒 20→30 后步数 ≥60 且不超总墙；断言 54 道已解题盒不变（延迟 <15 秒不触发）。

## 2 e2-04：脚手架给的"错误的便宜"

现象不是"无网更强"，而是**有网时模型买到了一条不用碰靶机也能不断产出新字节的路径**。三处代码把这条路记成了进展：`backend/agents/solver.py:548-549` 任何工具输出（除 `update_plan`）都进 grounding ledger；`backend/agents/solver.py:561` 任何工具输出都过 `progress.observe`；`backend/progress.py:163` 只要 ≥3 行新文本就清零 `stalled`，于是 3/6/10/14 步的提示与 18 步 abort 永不满足。

数字对得上：有网 128 步里 118 条 bash、73 条（62%）不碰靶机，4 次 `npm install` 在 `/challenge/workspace/lab` 复刻 vm2 3.9.16–19，`budget_checkpoint` 全程只响 1 次；直到 ~118 步才回到靶机侧原型，盒已到。无网 12 步里 9 条 bash 有 7 条直打靶机，判据是靶机自己的错误栈 `/app/node_modules/vm2/lib/vm.js:285`。

**该收的是"来源"，不该收的是"检索"**：`search_pocs` 全程只 3 次，不是病因；c-03 靠它拿到 PoC 解出。收 `local`，留 `web`。

## 3 两个维度的调度

**单题盒：两段式 + 续期判据**。第一段给 `min(base/3, 8 分钟)`；到点只看两件事——最近 5 步的靶机侧新事实数，以及是否已写出可执行的 NEXT——满足则续 `base`，第二次最多续 `base/2`，累计不超 hard 上限。依据：a-18 155 步/35 分钟里 62 条不碰靶机、仅 1 次 `update_plan`，盒给够也没用；a-03 则有 35 条靶机侧命令，该续。

**整场：三层**。(a) 平台墙必需（1.2）；(b) `left < tiered_box` 时不开新题，避免 6 分钟盒起跑硬题；(c) 409=到期：立即写盘、记 `expired`、余题写 `unrun`，不再让后两题各撞一次同一个 409。另外把回扫触发从"主遍历跑完"改成"每 5 题检查一次 `left ≤ 尾部最小盒×2`"，否则 f2-05 这类 35 分钟题会吃光回扫窗口。

## 4 多 flag 的硬机制

**闸门放在 runner，不放提示词**：`scripts/tsec_run.py:294` 的轮次循环里，`record["verified"]` 增长且 `challenge.flag_count>1` 时进入换段前置检查——`.ctf-plan.json` 的 evidence 必须含可被正则解析的一行 `OWNED <ip:port>` 与一行 `NEXT <ip:port>`，且 NEXT≠OWNED。不合格不结束本轮：`solver.deps.stage_gate=True`，`backend/agents/solver.py:538` 之前拦住一切非 `update_plan` 工具并返回 REJECTED，直到台账补全。

合格后由 runner（而非模型）把 NEXT 写进下一轮固定块，并要求首步必须是 `curl -sv --max-time 8 http://<NEXT>`；`total_rounds=flag_count` 只在台账合格时才继续，否则本轮即停——省下 b-02 那类题每轮 35 分钟的空转。

**不误伤单 flag 的三条依据**：`backend/agents/solver.py:395` 在 `total_flags<=1` 时直接返回空串，闸门根本不 arm；`scripts/tsec_run.py:294` 在 `flag_count<=1` 时 `total_rounds=rounds`，只有 1 轮；单 flag 题 `submit_flag` 返回 CORRECT 即走 `is_completed`（`backend/agents/solver.py:598-609`），不进换段分支。b-02 0/6 从没拿到第一个 flag，闸门也不会 arm——它的解药是 1.1，不是本节。

## 5 这次不要做

1. **不要给所有题加盒**：e1-02 89 步里 95% 打靶机仍 0 flag，a-18 155 步同理，盒不是瓶颈；只有 a-03（25.8 秒/步）是。只有 1.4 那种按延迟缩放的盒值得做。
2. **不要砍 web/PoC 检索**：c-03 依赖它，e2-04 的教训是"本地自建证据算数"，不是检索有害。
3. **不要做平台到期探测、自动续期、多开**：409 是 `invalid_state`，不可续；正确做法是把墙搬进 runner（1.2），探测只会多花步数。
4. **不要再加密 `stage_hint` 的文案或频率**：b-01 90 步只 1 次 `stage_hint`+3 次 `update_plan`，b-03 107 步 2 次+1 次，提示已送达而未被当回事；软提示的边际收益已被证伪。
5. **不要用本轮 JSON 的 steps/cost 做性价比排序或模型对比**：timeout 轮无 `steps` 字段、cost 记 0，a-05/e1-02/a-03/a-18 那 100 分钟在数据里是 0 成本；用 `logs/tsec-progress.jsonl` 的 ts 差分代替。
