# 12 月 22 日交付：Linux 云服务器部署与验收

本指南以独立私有仓库 `little-days-ai-assistant` 的 `main` 为准。现有公网 IP 方案已真实上线，优先读取 [上线验收报告](production-acceptance-20261222.md) 和根目录 [deploy.sh](../deploy.sh)。以下 Caddy 部分仅供新的域名部署参考，不要在现有 Nginx 主机照抄。适合 4–20 人测试，不是正式生产环境。所有凭据在服务器本地配置；禁止上传真实 AppSecret、API Key、登录链接、SQLite 数据库、真实试用日志到 GitHub。截图中的已暴露凭据应在平台允许时轮换。

## 1. 云资源与域名

先确认组内是否已有可访问的服务器和 HTTPS 域名，避免重复购买。无现成资源时，选中国香港或新加坡的轻量服务器（Ubuntu 24.04 LTS，x86_64，2 vCPU/2 GB，1 个月，固定公网 IPv4，优先面向大陆访问的线路）。无需 GPU/独立数据库。内存 1 GB 也可能运行，但 2 GB 留出系统余量。不要开放 18765；公网站点只开 80/443，SSH 22 限于管理员来源。香港、新加坡等海外区域无需中国内地 ICP 备案，但微信平台自身的 URL/域名与风控限制仍要真机确认。

优先用已有域名/子域名解析到公网 IP；没有域名时可用合规域名服务，或将临时隧道仅用于紧急验证（URL 变化后必须更新回调和 PUBLIC_BASE_URL，国内访问不保证）。不要将明文 HTTP 或自签证书当作正式登录入口。IP-only HTTPS 需证书客户端支持 IP 证书，微信是否接受仍须验证。

## 2. 安装 (专用新 Ubuntu 云服务器)

在控制台打开远程连接或本机通过 SSH 登录。无法直接访问 GitHub 时，由本机下载源代码并通过 SCP 上传。安装前确认是允许更改的专用测试服务器。

```bash
sudo apt update
sudo apt install -y git python3 caddy
git clone --branch main --single-branch https://github.com/northwaymisty24-afk/little-days-ai-assistant.git ~/little-days-ai-assistant
# 私有仓库先完成 GitHub 授权；仅在新服务器、目标目录不存在时执行以下复制
sudo test ! -e /opt/task-life-assistant && sudo cp -a ~/little-days-ai-assistant /opt/task-life-assistant
cd /opt/task-life-assistant
sudo bash deploy/linux/install-units.sh
sudoedit /etc/task-life-assistant.env
```

部署脚本只安装 systemd 单元和初始配置，不会覆盖已有环境文件或启动服务。确认环境文件权限为 600。填写：

- PUBLIC_BASE_URL: 真实的 https://域名（不带路径）
- AUTH_REQUIRED=1, SESSION_COOKIE_SECURE=1
- SQLITE_PATH=/var/lib/task-life-assistant/mvp.db
- WECHAT_TOKEN: 生成足够随机的字母数字，例如在服务器 `openssl rand -hex 16`；与微信后台填入的 Token 严格相同
- WECHAT_APP_ID、WECHAT_APP_SECRET: 测试号提供，仅写服务器本地
- WECHAT_ASYNC_TURNS=1: 先快速回执，再通过客服消息发送最终回复，避免模型请求时间耗尽微信回调时限
- INTERNAL_API_TOKEN 留空，公网反代阻止 internal 路由
- LLM_MODE=mock 先验证路径，然后使用真实模型模式

## 3. HTTPS 与服务

`deploy/linux/Caddyfile.example` 是专用服务器的配置示例。确认域名 A 记录解析到服务器 IP。只在新的、没有其他站点的服务器上备份系统原配置后替换：
```bash
sudo cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.backup-$(date +%s)"
sudo cp deploy/linux/Caddyfile.example /etc/caddy/Caddyfile
sudoedit /etc/caddy/Caddyfile  # YOUR_HOSTNAME 改为已解析的真实域名
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable --now task-life-assistant
sudo systemctl enable --now caddy
sudo systemctl reload caddy
curl -fsS http://127.0.0.1:18765/health
curl -fsS https://实际域名/health
curl -s -o /dev/null -w '%{http_code}\n' https://实际域名/api/v1/tasks
# 未登录应返回 401，不得公开真实数据。
sudo systemctl status task-life-assistant --no-pager
```
若服务器已有其他站点，不能直接覆盖 Caddyfile；合入单个站点配置并验证。Caddy 应能通过 80/443 获得受信任证书。服务使用非 root 的 tasklife 用户、独立持久数据库，重启程序不会清空数据库。不要把 `--reset-db` 或 `--demo` 与真实数据库一起使用（demo 会重置数据库）。

### 无域名时：公网 IP 的 HTTPS

Let’s Encrypt 自 2026 年起支持公网 IP 证书（有效约 160 小时）。仅在 IP 固定且公网 80/443 可达时尝试；不要默认 Caddy 旧版本的 IP 自动 TLS 是公信证书。无域名时可用 Nginx + Certbot 5.4 或更高版：

1. 在专用服务器安装 Nginx 与官方支持的新版 Certbot，确认 `certbot --version`（Ubuntu 默认 apt 旧版本可能不支持 IP）。
2. Nginx 在 80 端口专门提供 `/.well-known/acme-challenge/` 的 webroot，例如 `/var/www/acme`；其他路径仅重定向到 HTTPS（或在签证前返回非敏感健康状态），不能暴露登录令牌。
3. 用暂存环境先验证 `sudo certbot certonly --staging --preferred-profile shortlived --webroot --webroot-path /var/www/acme --ip-address 公网IP`；再按官方说明用正式环境签发受信任证书（若已有 staging 证书则明确替换，核对证书名称）。
4. Nginx 443 站点使用实际签发证书路径、反代 localhost:18765，禁用 /internal/*，添加 no-store 和 no-referrer 响应头。不要记录带令牌的 URL；验证后再启用。关闭 Caddy 避免占用端口。
5. 检查 Certbot 自动续期任务，并配置续期后重载 Nginx 的 deploy hook，验证自动续期。使用实际 `https://公网IP` 修改 PUBLIC_BASE_URL，微信后台提交回调后真机确认。

官方教程：https://letsencrypt.org/2026/03/11/shorter-certs-certbot 。此方案已于 2026-12-22 在马来西亚节点上线，微信测试号接受当前 IP HTTPS 回调及链接，证书续期 dry-run 通过；更换 IP 仍需重新验证。

## 4. 真实模型 API

代码支持 OpenAI Chat Completions 兼容协议。下列变量由服务器管理员配置，一套完整配置优先于旧 `OPENCODE_*`；不混用旧密钥和新地址。个人自带 Key 可通过独立部署/管理员配置使用，当前不开放普通用户自行输入任意 API 地址和密钥的页面，避免 SSRF、隐私泄露和代付滥用。

以阿里云百炼国际站新加坡地域为例（实际工作空间地址、可用模型、额度以控制台为准）：

```ini
LLM_MODE=api
LLM_PROVIDER=bailian
LLM_API_KEY=<仅在服务器编辑，不复制到聊天或 Git>
LLM_BASE_URL=https://dashscope-intl.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen3.7-plus
LLM_FALLBACK_MODEL=
LLM_EXTRA_BODY='{"enable_thinking":false}'
```

中国站北京地域的共享兼容地址为 `https://dashscope.aliyuncs.com/compatible-mode/v1`；密钥与模型服务地域、计费方案匹配。中国站与国际站各有独立的新人免费政策，旧 `qwen-plus`、`qwen-flash` 已不再发放原有免费额度。先核对赠送额度，开启免费额度用完即停及预算预警。备用模型先留空，确认有额度或已授权计费再启用。不同模型支持的附加参数不同，`LLM_EXTRA_BODY` 可以配置厂商专属 JSON 字段。豆包方舟可使用其官方兼容 Base URL `https://ark.cn-beijing.volces.com/api/v3` 和控制台的 Model ID，按厂商要求调整或清空附加字段。

Base URL 不加 /chat/completions。未经模型服务授权的第三方工具订阅不是 API Key。实际向模型服务传输用户文本，需要告知试用者并征得同意。真实模式没有配置密钥时拒绝启动；HTTP 401 明确提示核对密钥、地域和计费方案；HTTP 403、429 提示权限/额度/限流，不返回供应商原始错误体。旧部署仍可只使用 `OPENCODE_*`；切换通用配置时须填写完整通用配置组。

先运行一例真实模型测试（会产生少量 API 费用，输入是合成测试数据，不修改线上数据库）：
```bash
sudo systemd-run --wait --pipe --collect \
  -p User=tasklife -p WorkingDirectory=/opt/task-life-assistant \
  -p EnvironmentFile=/etc/task-life-assistant.env -p UMask=0077 \
  /usr/bin/python3 -m ci.evaluate_product --mode live --case S01 --output-dir "/var/lib/task-life-assistant/eval-smoke-$(date +%s)"
```
通过后重启服务，再移除 --case S01 运行完整 12 条版本。
```bash
sudo systemctl restart task-life-assistant
```
每次评估用隔离临时 SQLite；生成 results.jsonl（原话、解析、实际落库、真实返回模型/usage/耗时、回复、追踪），review.csv（供人工复核）和 summary.json。模型语义测试有失败时必须保留，并逐项标注、修复和重测，不得把 mock 结果当真实模型评估。脚本没有发送真实微信消息。

## 5. 微信测试号

1. 登录测试号管理后台，接口配置 URL 填 `https://实际域名/wechat/callback`，Token 填 env 中同一随机值，点击提交。当前实现仅支持明文 XML 签名验签，若必须加密则需要补开发。
2. 如果提示配置失败：检查 HTTPS、域名解析、服务日志、路径、Token 精确一致、微信是否可以访问该地址。手机打开网页不代表回调已验证。
3. 用已关注的微信账号给测试号发送 `待办：提交论文；今天日记：和朋友聊天很开心。`。先观察快速回复，再观察最终回执与登录链接。
4. 在微信内点击登录链接，确认任务和日记可见。退出后旧链接不能重复使用。直接打开网站没有会话时应提示登录；再次发消息获取新链接（有效期 5 分钟）。
5. 第二人使用自己的关注账号重复操作；互相看不到记录。此处不是微信 OAuth，不需要为了当前令牌方案设置 JS 安全域名或网页授权域名；菜单并非必要。
6. 语音识别为可选验证：直接对测试号发语音，检查 Recognition 转写字段是否实际收到。
7. 先验证客服消息发送成功记录，然后才启用提醒 timer：
```bash
sudo systemctl enable --now task-life-reminders.timer
sudo systemctl list-timers --all | grep task-life
sudo journalctl -u task-life-reminders.service -n 30 --no-pager
```
设置 2 分钟后的提醒，等待真实发送；记录成功或失败。平台有近期互动和消息数限制；测试号显示 API 权限不代表任何时间都可主动发消息。尚未配置模板消息，当前代码不走模板消息接口。

## 6. 验收清单（保留真实证据）

- 同一账号从微信写入、网页读到同一条任务；网页更新完成、再查数据库。
- 真实模型识别混合任务日记，明确日期、相对日期、多个任务、含糊事项澄清，不猜测。
- 习惯定义、打卡、重复打卡、暂停；明日安排、经验收录、周回顾。
- 微信回调耗时、最终回复是否收到、短时提醒送达/失败结果。
- 两个不同扫码关注的账号隔离；不要共用登录链接。
- 保障数据持久化：记录后正常 restart 服务，原记录仍在。
- 无 API KEY 无法进入真实模型模式、未登录不可查数据、内部身份路由公网不可访问。
- 征得试用者同意，测试数据仅用于此次验收与问题复盘，提交材料脱敏（不要公开 OpenID、日记或链接）。
- 人工标签：分类、日期、任务关联、澄清、重复写入、保存回执不一致、上下文遗漏、无依据推断、表达风格、发送失败。
- 底线：若公众号实际发送或微信网络尚未解决，保留本地版本和网页真实接口作为备用；不要标称真实微信联调通过。真实部署验收需账号本人/服务器操作者完成。
