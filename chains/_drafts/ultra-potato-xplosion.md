---
name: draft/ultra-potato-xplosion
description: TODO 一句话说明「Ultra Potato Xplosion」这类题的解法骨架
when_to_use: TODO 进入信号（看到什么就该想起这条链）
categories: [re]
keywords: [TODO, TODO]
stages: [1. 侦察, 2. 其他, 3. 侦察, 4. 其他, 5. 侦察, 6. 验证与提交, 7. 侦察, 8. 静态分析, 9. 编写利用/脚本, 10. 侦察, 11. 静态分析, 12. 编写利用/脚本, 13. 其他, 14. 验证与提交]
source: trace-Ultra_Potato_Xplosion-deepseek-flash-20261113-103255.jsonl
---

> 草稿：由 `scripts/harvest_chain.py` 从 trace 自动生成，覆盖 14 个阶段、23 个动作。
> 补完每个阶段的「判据」和「失败分支」后，把文件从 `chains/_drafts/` 移到 `chains/<方向>/`。

## 1. 侦察

动作：
- `cd /challenge/distfiles && ls -la && file chall8 && cat /challenge/metadata.yml`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 2. 其他

动作：
- `{}`
- `cd /challenge/workspace && cp /challenge/distfiles/chall8 . && chmod +x chall8 && echo "test" | ./chall8 ; echo "exit=$?"`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 3. 侦察

动作：
- `cd /challenge/distfiles && strings -n 4 chall8 | head -50; echo ---; xxd chall8 | head -40`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 4. 其他

动作：
- `cd /challenge/workspace && which upx; upx -d chall8 -o chall8.unpack 2>&1 | tail -20`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 5. 侦察

动作：
- `cd /challenge/workspace && readelf -lW chall8`
- `cd /challenge/workspace && xxd -s 0x1c0 -l 96 chall8; echo ---; pip download upx 2>&1 | tail -2; apt-cache policy upx 2>/dev/null | head`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 6. 验证与提交

动作：
- `curl -sI https://github.com/upx/upx/releases | head -3; echo "net=$?"`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 7. 侦察

动作：
- `cd /tmp && timeout 60 curl -sL -o upx.tar.xz https://github.com/upx/upx/releases/download/v4.2.4/upx-4.2.4-amd64_linux.tar.xz; ls -la upx.ta`
- `cat /tools.txt 2>/dev/null | head -40; uname -a; id`
- `echo ok; ls /challenge/workspace`
- `cd /tmp && timeout 90 curl -sL -o upx.tar.xz https://github.com/upx/upx/releases/download/v4.2.4/upx-4.2.4-amd64_linux.tar.xz ; echo rc=$?; `

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 8. 静态分析

动作：
- `which gdb python3 radare2 objdump r2; gdb --version | head -1`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 9. 编写利用/脚本

动作：
- `cd /tmp && timeout 30 python3 -c "`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 10. 侦察

动作：
- `cd /tmp && timeout 120 python3 -c "`
- `cd /tmp && tar xf upx.tar.xz && ls && ./upx-4.2.4-amd64_linux/upx -d /challenge/workspace/chall8 -o /challenge/workspace/chall8.unpack 2>&1 `
- `cd /challenge/workspace && file chall8.unpack && strings -n 5 chall8.unpack | head -80`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 11. 静态分析

动作：
- `cd /challenge/workspace && objdump -d -M intel chall8.unpack | sed -n '1,60p'; echo ====; objdump -d -M intel chall8.unpack | wc -l`
- `cd /challenge/workspace && objdump -d -M intel chall8.unpack | sed -n '/<.text>:/,/^$/p' | head -400`
- `cd /challenge/workspace && objdump -d -M intel chall8.unpack | sed -n '/40141f:/,$p'`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 12. 编写利用/脚本

动作：
- `cd /challenge/workspace && python3 -c "`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 13. 其他

动作：
- `cd /challenge/workspace && echo 'moectf{…}' | ./chall8; echo '----- original packed:'; echo 'moectf{…}' | /challenge/distfil`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 14. 验证与提交

动作：
- `{"flag": "moectf{…}", "evidence": "UPX 4.2.4 \u8131\u58f3 /challenge/distfiles/chall8 \u540e\uff0cmain \u4e2d\u5185\u5d4c base58 \u4`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么
