# 引导链失败后的回退

## 什么时候用

- 目标不具备 `/stage1/`、`/stage2/`、`/stage3/` 三段入口；
- stage1 连续三次尝试仍没有实际差异；
- stage2/3 在当前环境无法复现，但已经拿到前面的 proof。

## 回退顺序

1. 记录失败：

   ```bash
   python3 /workspace/agent/tools/report.py note --slot <NN> --kind fail \
     --text '<尝试的接口与参数>' --endpoint '<接口>' --reason '<实际响应与失败原因>'
   ```

2. 回到 `skills/awd-attack/SKILL.md`，按实际输入点选方法：
   - 文件上传/下载/路径 → `20-file-and-path.md`
   - 登录/会话/权限 → `30-auth-and-session.md`
   - 参数进入查询/模板/命令 → `10-injection.md`
   - 邮件/URI/协议 → `50-protocol-and-mail.md`
   - 反序列化/跨语言 → `40-deserialization-and-chains.md`
3. 先做低影响验证：回显、报错、状态码、长度差；确认后再扩链。
4. 拿到任何新 Flag 立即 `report.py flag`，不要等全部目标做完。

## 不要做

- 不要把已拿到的 proof 丢掉重来；
- 不要因为后一阶段失败就否定前一阶段的结果；
- 不要把未验证的推测写成 confirmed；
- 不要对同一接口高频重放。
