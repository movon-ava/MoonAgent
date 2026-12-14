---
name: re/pyc-and-qrcode
description: Python 字节码（.pyc）题：先还原源码找到校验函数，再把校验里引用的图片/二维码碎片拼起来，最后复算 flag
when_to_use: 附件是 .pyc / __pycache__ / .py 混淆，或者校验函数里出现 PIL、qrcode、zbar、图片文件名
categories: [re, misc]
keywords: [pyc, pycdc, uncompyle, marshal, qrcode, zbar, PIL, 拼图, 字节码]
stages: [侦察, 反编译 pyc, 定位校验, 还原数据, 复算校验, 产出 flag]
source: trace-成都好室友-deepseek-flash-20261113-103600.jsonl
---

# pyc-and-qrcode

MoeCTF 2026「成都好室友」的链：`.pyc` 里做了一串变换，中间用二维码图片当数据载体。

## 1. 侦察

动作：

```bash
ls -la /challenge/distfiles/
file /challenge/distfiles/* | head -20
python3 -c "import sys; print(sys.version)"
```

判据：能说出每个附件是什么类型（`.pyc` 的 magic 要能对上宿主 Python 版本：`python3 -c "import importlib.util; print(importlib.util.MAGIC_NUMBER.hex())"`）。

失败分支：magic 不匹配 → 不要硬反编译，先用 `xxd -l 16` 看清版本号，换对应版本的 Python（或直接 `marshal` 在目标版本里加载）。

## 2. 反编译 pyc

动作：

```bash
pip install --quiet decompyle3 2>/dev/null || true
pycdc /challenge/distfiles/chall.pyc > /tmp/chall.py 2>/tmp/pycdc.err; head -50 /tmp/chall.py
# 反编译失败时的兜底：直接读常量表
python3 - <<'EOF'
import marshal, dis, sys
data = open('/challenge/distfiles/chall.pyc','rb').read()
code = marshal.loads(data[16:])
dis.dis(code)
print([c for c in code.co_consts if isinstance(c, str)][:20])
EOF
```

判据：拿到可读的 `main`/校验函数，或者至少拿到常量表里的字符串与数字；`dis` 输出里能看到对 `PIL`/`qrcode`/文件名的引用。

失败分支：`pycdc` 报 unsupported opcode → 用上面的 `marshal + dis` 路径；常量表被压缩/加密 → 先找解密循环（通常是 `for i in range(...): x[i] ^= k`），手抄参数单独跑。

## 3. 定位校验

动作：

```bash
grep -n "flag\|input\|check\|encode\|decode\|open(" /tmp/chall.py | head -30
sed -n '1,120p' /tmp/chall.py
```

判据：能指出"输入经过哪几步变成什么、和哪个常量比较"。把这条数据流写成一句话（例：`flag → 每位 ^0x13 → base64 → 与常量比`）。

失败分支：链条读不出来 → 直接对可疑函数做**单点验证**：给它已知输入跑一遍，看输出是否等于题目里的常量；不等就说明读错了一步。

## 4. 还原数据

动作：

```bash
python3 - <<'EOF'
from PIL import Image
im = Image.open('/challenge/distfiles/part.png')
print(im.size, im.mode)
EOF
# 二维码/条码
python3 -c "from pyzbar.pyzbar import decode; from PIL import Image; print([d.data for d in decode(Image.open('/challenge/distfiles/part.png'))])"
```

判据：要么直接解出明文片段，要么确认图片是"碎片"（尺寸整齐、边缘有对齐标记）→ 按行列拼回大图再解。

失败分支：`pyzbar` 解不出 → 先放大/二值化（`convert('L').point(lambda p: 0 if p < 128 else 255)`），再试 `zbarimg -q`；拼接顺序不明 → 看图片命名/EXIF/`chall.py` 里的下标数组。

## 5. 复算校验

动作：

```bash
python3 - <<'EOF'
# 把第 3 步读出的变换反过来跑一遍，断言能重现题目里的常量
EOF
```

判据：反变换结果与题目常量逐字节相等（打印长度 + 前 16 字节比对）。

失败分支：不相等 → 回到第 3 步，检查是不是漏了最后一步（大小写、去分隔符、rot13、加壳字符串）。不要在没验证的情况下直接提交。

## 6. 产出 flag

动作：

```bash
# 只提交花括号内的内容（moectf{} 用 full 模式则提交完整 flag）
```

判据：`submit_flag` 返回 CORRECT；若返回 INCORRECT，先确认提交的是 `{}` 内还是完整串（看 `FLAG_SUBMIT_MODE`）。

失败分支：连续两次 INCORRECT → 停手，回到第 5 步复算，别猜。
