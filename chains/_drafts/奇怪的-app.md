---
name: draft/奇怪的-app
description: TODO 一句话说明「奇怪的 APP」这类题的解法骨架
when_to_use: TODO 进入信号（看到什么就该想起这条链）
categories: [re]
keywords: [TODO, TODO]
stages: [1. 侦察, 2. 其他, 3. 侦察, 4. 其他, 5. 侦察, 6. 验证与提交, 7. 其他]
source: trace-奇怪的_APP-deepseek-flash-20261113-103600.jsonl
---

> 草稿：由 `scripts/harvest_chain.py` 从 trace 自动生成，覆盖 7 个阶段、11 个动作。
> 补完每个阶段的「判据」和「失败分支」后，把文件从 `chains/_drafts/` 移到 `chains/<方向>/`。

## 1. 侦察

动作：
- `ls -la /challenge/distfiles/ && file /challenge/distfiles/chall11.apk && cat /challenge/metadata.yml`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 2. 其他

动作：
- `{}`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 3. 侦察

动作：
- `cd /challenge/workspace && mkdir -p apk && cd apk && unzip -o /challenge/distfiles/chall11.apk >/dev/null && find . -type f | head -50 && ec`
- `cd /challenge/workspace/apk && cat assets/config.json; echo; cat res/values/strings.xml; echo; cat AndroidManifest.xml; echo "=== dex string`
- `cd /challenge/workspace/apk && cat META-INF/MANIFEST.MF; echo "==="; cat META-INF/CTFKEY.SF; echo "==="; python3 -c "`
- `cd /challenge/workspace/apk && cat META-INF/CTFKEY.RSA; echo "==="; which jadx baksmali apktool dexdump d8 2>/dev/null; python3 -c "import a`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 4. 其他

动作：
- `cd /challenge/workspace && pip install androguard 2>&1 | tail -3`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 5. 侦察

动作：
- `{"command": "cd /challenge/workspace && cat > dexparse.py <<'EOF'\nimport struct\nd=open('/challenge/distfiles/chall11.apk','rb').read()\nim`
- `cd /challenge/workspace && unzip -lv /challenge/distfiles/chall11.apk; echo "=== binwalk ==="; binwalk /challenge/distfiles/chall11.apk 2>/d`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 6. 验证与提交

动作：
- `{"flag": "moectf{…}", "evidence": "APK \u5185\u56db\u5904 base64 \u788e\u7247\u6309 zip \u6761\u76ee\u987a\u5e8f\u62fc\u63a5\uff1aAn`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么

## 7. 其他

动作：
- `{"text": "re/\u5947\u602aAPP\uff08chall11.apk\uff0c4001B \u8ff7\u4f60 APK\uff09\uff1aflag \u7531 4 \u6bb5 base64 \u6309 zip \u5185\u6587\u4e`

判据：TODO 怎么确认这一步真的成功了（能说出具体证据）

失败分支：TODO 不满足判据时回到哪一步、换成什么
