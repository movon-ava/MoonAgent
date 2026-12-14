---
name: re/apk-reverse
description: Android APK 题：解包看 Manifest/assets，jadx 反编译找校验分支，静态复算或动态验证（无模拟器时纯静态）
when_to_use: 附件是 .apk，或者题目描述提到 Android / 手机 / 安装包
categories: [re]
keywords: [apk, jadx, apktool, smali, dex, AndroidManifest, assets, native]
stages: [解包侦察, 定位入口, 反编译 dex, 找校验逻辑, 复算/验证, 产出 flag]
source: trace-奇怪的_APP-deepseek-flash-20261113-103600.jsonl
---

# apk-reverse

MoeCTF 2026「奇怪的 APP」的链：纯静态就能出，不需要模拟器。

## 1. 解包侦察

动作：

```bash
cd /challenge/workspace && mkdir -p apk && cd apk
unzip -o /challenge/distfiles/*.apk >/dev/null
find . -maxdepth 2 -type f | head -40
cat AndroidManifest.xml 2>/dev/null | head -40      # 通常是二进制 AXML
cat assets/* 2>/dev/null | head -40                  # 明文线索常在这里
cat res/values/strings.xml 2>/dev/null | head -40
```

判据：能列出 `classes*.dex`、`assets/`、`lib/`、`META-INF/`；`assets/` 里出现 json/txt/图片等可疑文件（很多题把密文或密钥放在这里）。

失败分支：`AndroidManifest.xml` 是二进制 → 用 `apktool d -f -s *.apk -o out` 解出可读清单；`assets/` 为空 → 看 `lib/*/lib*.so`（native 校验）或 `META-INF`（签名相关）。

## 2. 定位入口

动作：

```bash
grep -a -o "L[a-zA-Z0-9_/]*;" classes*.dex | sort -u | head -30
strings -n 6 classes*.dex | grep -i "flag\|ctf\|check\|verify\|password" | head -20
```

判据：能说出入口 Activity 与可疑类名（例：`com.example.app.MainActivity`、`Checker`、`Verify`）。

失败分支：字符串被混淆 → 直接上 jadx 看交叉引用；`strings` 没有线索 → 看 `assets/` 的文件名是否等于某个类名。

## 3. 反编译 dex

动作：

```bash
which jadx apktool baksmali dexdump d8 2>/dev/null
jadx -d /tmp/jadx-out --no-res /challenge/distfiles/*.apk >/dev/null 2>&1
grep -rn "getFlag\|flag\|check" /tmp/jadx-out/sources --include=*.java | head -20
```

判据：`/tmp/jadx-out/sources` 下有可读 Java；能定位到拼接/校验 flag 的那个方法。

失败分支：没有 jadx → `apktool d` 后用 `smali` 读（比对 `const-string` 与 `invoke-static`）；dex 被加固 → 找 `lib/` 里的 native 库，改用 `strings lib*.so` + Ghidra（`export JAVA_HOME=/opt/jdk25`）。

## 4. 找校验逻辑

动作：

```bash
sed -n '1,200p' /tmp/jadx-out/sources/com/example/app/MainActivity.java
grep -rn "Base64\|MessageDigest\|XOR\|substring" /tmp/jadx-out/sources --include=*.java | head
```

判据：能把"输入 → 变换 → 与常量比较"写成一句话，并抄下每一层的参数（密钥、循环下标、常量表）。

失败分支：逻辑分散在多个类 → 从常量回推（`grep -rn "<常量>"`）；有 native 调用 → 记为第 3 步的失败分支处理。

## 5. 复算/验证

动作：

```bash
python3 - <<'EOF'
# 静态复算：按第 4 步的逆变换跑一遍
EOF
```

判据：复算结果与 App 里的期望值完全一致（打印长度与逐字节比对）。

失败分支：不一致 → 单点验证（构造一个输入跑 App 的算法片段，和期望值对比），不要直接提交；有模拟器时可用 `frida` hook 打印真实中间值，无模拟器就走纯静态。

## 6. 产出 flag

动作：

```bash
# FLAG_SUBMIT_MODE=full 时提交完整 moectf{…}
```

判据：`submit_flag` 返回 CORRECT。

失败分支：INCORRECT 且确认算法没问题 → 检查是否漏了大小写/下划线（很多题 flag 里带 `_`），再复算一次。
