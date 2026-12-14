---
name: draft/bbxor
description: TODO 一句话说明「bbxor」这类题的解法骨架
when_to_use: TODO 进入信号（看到什么就该想起这条链）
categories: [re]
keywords: [TODO, TODO]
stages: [1. 侦察, 2. 其他, 3. 静态分析, 4. 侦察, 5. 编写利用/脚本, 6. 侦察, 7. 静态分析, 8. 侦察, 9. 验证与提交]
source: trace-bbxor-deepseek-flash-20261113-103255.jsonl
---

> 草稿：由 `scripts/harvest_chain.py` 从 trace 自动生成，覆盖 9 个阶段、9 个动作。
> 补完每个阶段的「判据」和「失败分支」后，把文件从 `chains/_drafts/` 移到 `chains/<方向>/`。

## 1. 侦察

动作：
- `cd /challenge/distfiles && ls -la && file chall4 && strings -n 6 chall4 | head -50`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 2. 其他

动作：
- `{}`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 3. 静态分析

动作：
- `cd /challenge/distfiles && objdump -d -M intel chall4 | sed -n '/<main>:/,/^$/p'; echo ===; objdump -d -M intel chall4 | sed -n '/<cipher>:/`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 4. 侦察

动作：
- `cd /challenge/distfiles && nm -C chall4 | sort; echo ===; readelf -x .data -x .rodata chall4 2>/dev/null | head -60`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 5. 编写利用/脚本

动作：
- `cd /challenge/workspace && python3 -c "`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 6. 侦察

动作：
- `cd /challenge/workspace && python3 -c "`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 7. 静态分析

动作：
- `cd /challenge/workspace && which gdb && gdb -q -batch -ex 'b *0x4011ec' -ex 'run < in.txt' -ex 'p $eax' -ex 'p $ecx' -ex 'p $r8' -ex 'x/4dw `

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 8. 侦察

动作：
- `cd /challenge/workspace && python3 -c "`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 9. 验证与提交

动作：
- `{"flag": "moectf{…}", "evidence": "chall4 \u7684 main \u5c06\u8f93\u5165 36 \u4e2a\u6574\u6570\u4e0e cipher[0x404040] \u9010\u9879\u`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么
