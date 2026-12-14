---
name: draft/反方向的-rc4
description: TODO 一句话说明「反方向的 RC4」这类题的解法骨架
when_to_use: TODO 进入信号（看到什么就该想起这条链）
categories: [re]
keywords: [TODO, TODO]
stages: [1. 侦察, 2. 其他, 3. 静态分析, 4. 侦察, 5. 编写利用/脚本, 6. 验证与提交]
source: trace-反方向的_RC4-deepseek-flash-20261113-103255.jsonl
---

> 草稿：由 `scripts/harvest_chain.py` 从 trace 自动生成，覆盖 6 个阶段、6 个动作。
> 补完每个阶段的「判据」和「失败分支」后，把文件从 `chains/_drafts/` 移到 `chains/<方向>/`。

## 1. 侦察

动作：
- `cd /challenge/distfiles && ls -la && file chall3 && chmod +x chall3 2>/dev/null; strings -n 6 chall3 | head -60`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 2. 其他

动作：
- `{}`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 3. 静态分析

动作：
- `cd /challenge/distfiles && objdump -d -M intel chall3 --no-show-raw-insn | sed -n '/<main>:/,/^$/p'; echo ====; objdump -d -M intel chall3 -`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 4. 侦察

动作：
- `cd /challenge/distfiles && readelf -sW chall3 | grep -Ei 'g_cipher|secret'; objdump -s -j .data -j .rodata -j .bss chall3`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 5. 编写利用/脚本

动作：
- `cd /challenge/workspace && python3 -c "`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 6. 验证与提交

动作：
- `{"flag": "moectf{…}", "evidence": "chall3 \u4e2d g_cipher(0x402030, 20\u5b57\u8282) \u7ecf rc4_crypt(key=\"Th1S_1s_secret~!\", len=1`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么
