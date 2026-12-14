---
name: misc/online-tools
description: 先用现成在线工具/系统命令的判断表，避免为一步转换写几十行脚本
when_to_use: 遇到编码转换、哈希识别/反查、古典密码、文件类型识别、二维码、图片隐写、反编译等「工具一格就能出」的步骤时
categories: [misc, crypto]
keywords: [base64, hex, rot13, hash, md5, sha1, 古典密码, 维吉尼亚, 摩斯, 二维码, 隐写, 反编译, cyberchef, dcode]
---

# 先用工具，别急着写脚本

判断顺序：**本地一条命令 → 在线工具 → 才写脚本**。写脚本前先问自己：
这一步的输入输出是不是「确定性转换」？如果是，几乎一定有现成工具。

## 1. 编码 / 转换链（多层 base64、hex、URL、rot13、XXencode、uuencode）

```bash
# 反复解码直到可读（一眼看清是哪一层）
python3 - <<'EOF'
import base64, binascii, codecs, re
s = open('data.txt').read().strip()
for i in range(12):
    for name, fn in (
        ('b64', lambda x: base64.b64decode(x + '=' * (-len(x) % 4))),
        ('hex', lambda x: binascii.unhexlify(x)),
        ('rot13', lambda x: codecs.decode(x, 'rot13').encode()),
        ('url', lambda x: __import__('urllib.parse', fromlist=['unquote']).unquote(x).encode()),
    ):
        try:
            out = fn(s)
            if out and all(32 <= b < 127 or b in (9, 10, 13) for b in out[:80]):
                print(i, name, '->', out[:120])
                s = out.decode('latin-1').strip(); break
        except Exception:
            pass
EOF
```

在线：`https://gchq.github.io/CyberChef/`（Magic 配方能自动识别多层编码）。

## 2. 哈希

```bash
printf '%s' 'abc' | md5sum          # 计算
hashid '900150983cd24fb0d6963f7d28e17f72'   # 识别类型
```
在线：`https://api.hashify.net/hash/md5/hex?value=abc`（算摘要，返回 JSON）、
`https://md5.gromweb.com/?md5=<hash>`（反查常见 MD5/SHA1 明文）。
弱口令才查库；查不到就直接爆破（`john` / `hashcat`，镜像里都有）。

## 3. 古典密码

`https://www.dcode.fr/<cipher-name>`（维吉尼亚、培根、摩斯、ADFGX、Rail Fence…）。
本地有 `python3 -c` 就够的简单替换不要开网页。

## 4. 文件类型 / 结构

```bash
file x; binwalk x; 7z l x; exiftool x; pngcheck -v x.png; xxd x | head
```
这些一律一条命令解决，**不要**自己写 PNG/ZIP 解析器。

## 5. 图片 / 音频 / 二维码

```bash
zsteg -a x.png; steghide extract -sf x.jpg; zbarimg -q x.png
sox x.wav -n spectrogram -o spec.png     # 频谱图
```

## 6. 反编译

```bash
pycdc x.pyc            # Python 3.x 字节码
uncompyle6 x.pyc       # 老版本
ilspycmd x.dll         # .NET
jd-cli x.jar           # Java
export JAVA_HOME=/opt/jdk25 && ghidraRun    # Ghidra 12 需要 JDK 25
```

## 什么时候才该写脚本

- 需要**批量**处理（上百个文件、上万条报文）；
- 需要**自定义逻辑**（把反编译结果和运行时数据对齐、构造 payload、解方程）；
- 工具只给出中间结果，需要二次加工。
写的时候先小规模验证（单点），确认正确再放大——不要一上来就跑百万次搜索。
