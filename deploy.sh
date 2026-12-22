#!/usr/bin/env bash
set -Eeuo pipefail
stage=preflight
trap 'printf "失败 [%s] 第 %s 行，退出码 %s\n" "$stage" "$LINENO" "$?" >&2' ERR
fail() { printf '失败 [%s] %s\n' "$stage" "$*" >&2; exit 1; }
step() { stage=$1; printf '\n[%s]\n' "$stage"; }
[[ $EUID == 0 ]] || fail '请在 Workbench 用 sudo bash 运行'
exec 9>/run/lock/task-life-deploy.lock
flock -n 9 || fail '已有部署进程'
ip=47.250.122.9
app=/opt/task-life-assistant
envfile=/etc/task-life-assistant.env
repo=${DEPLOY_REPO:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)}
branch=${DEPLOY_BRANCH:-}
rev=${DEPLOY_REVISION:-}
webroot=/var/www/task-life-acme
cert=/etc/letsencrypt/live/task-life-ip
site=/etc/nginx/conf.d/task-life-ip.conf
systemctl is-active --quiet caddy && fail 'Caddy 正在运行，请先检查现有站点和端口归属'
ss -H -ltn '( sport = :80 or sport = :443 )' | awk 'END {exit NR == 0 ? 0 : 1}' ||
  systemctl is-active --quiet nginx || fail '80 或 443 已被其他服务占用'

step '3 GiB swap'
if [[ ! -e /swapfile ]]; then
  (( $(df -B1 --output=avail / | tail -1) >= 4294967296 )) || fail '根分区可用空间不足 4 GiB'
  (umask 077; fallocate -l 3G /swapfile)
  chmod 600 /swapfile
  mkswap /swapfile
fi
[[ -f /swapfile && ! -L /swapfile ]] || fail '现有 /swapfile 不是普通文件'
[[ $(stat -c %s /swapfile) == 3221225472 ]] || fail '现有 swapfile 大小不同，已保留'
chmod 600 /swapfile
if ! awk '$1=="/swapfile"{found=1} END{exit !found}' /proc/swaps; then swapon /swapfile; fi
if ! awk '$1=="/swapfile"{found=1} END{exit !found}' /etc/fstab; then
  cp -an /etc/fstab /etc/fstab.task-life.bak
  printf '\n/swapfile none swap sw 0 0\n' >> /etc/fstab
fi
swapon --show
printf 'vm.swappiness=10\n' > /etc/sysctl.d/90-task-life-swap.conf
sysctl -p /etc/sysctl.d/90-task-life-swap.conf

step '系统依赖和源码'
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends git python3 nginx curl ca-certificates openssl snapd
if [[ ! -e $app ]]; then
  clone_args=(--single-branch)
  if [[ -n $branch ]]; then clone_args+=(--branch "$branch"); fi
  git clone "${clone_args[@]}" "$repo" "$app"
fi
if [[ -n $rev && $(git -C "$app" rev-parse HEAD) != "$rev" ]]; then
  fail '现有源码版本不同，保留现有目录'
fi
[[ -z $(git -C "$app" status --porcelain --untracked-files=no) ]] || fail '现有源码有本地修改'
git -C "$app" rev-parse HEAD

step 'systemd 与环境文件'
cd "$app"
if [[ ! -e $envfile ]]; then
  install -m 600 /dev/null "$envfile"
  cat > "$envfile" <<'ENV'
PUBLIC_BASE_URL=https://47.250.122.9
AUTH_REQUIRED=1
SESSION_COOKIE_SECURE=1
SQLITE_PATH=/var/lib/task-life-assistant/mvp.db
LLM_MODE=api
LLM_PROVIDER=bailian
LLM_BASE_URL=https://ws-REPLACE.maas.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen3.7-plus
LLM_FALLBACK_MODEL=
LLM_API_KEY=
LLM_EXTRA_BODY='{"enable_thinking":false}'
WECHAT_ASYNC_TURNS=1
WECHAT_APP_ID=
WECHAT_APP_SECRET=
INTERNAL_API_TOKEN=
ENV
  printf 'WECHAT_TOKEN=%s\n' "$(openssl rand -hex 24)" >> "$envfile"
fi
[[ -f $envfile && ! -L $envfile ]] || fail '环境文件路径异常'
chown root:root "$envfile"
chmod 600 "$envfile"
bash deploy/linux/install-units.sh
stat -c '%a %U:%G %n' "$envfile"

step 'Nginx 与 IP HTTPS'
install -d -m 755 "$webroot"
write_site() {
  local candidate backup
  candidate=$(mktemp)
  backup=$(mktemp)
  if [[ -e $site ]]; then cp "$site" "$backup"; fi
  cat > "$candidate" <<NGINX
# Managed by task-life deploy.sh
server {
    listen 80;
    server_name $ip;
    access_log off;
    location ^~ /.well-known/acme-challenge/ { root $webroot; try_files \$uri =404; }
    location / { return 308 https://$ip\$request_uri; }
}
NGINX
  if [[ $1 == tls ]]; then
    cat >> "$candidate" <<NGINX
server {
    listen 443 ssl;
    server_name $ip;
    ssl_certificate $cert/fullchain.pem;
    ssl_certificate_key $cert/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    access_log off;
    error_log /dev/null crit;
    add_header Cache-Control "no-store" always;
    add_header Referrer-Policy "no-referrer" always;
    location = /internal { return 404; }
    location ^~ /internal/ { return 404; }
    location / {
        proxy_pass http://127.0.0.1:18765;
        proxy_set_header Host $ip;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For \$remote_addr;
    }
}
NGINX
  fi
  install -m 644 "$candidate" "$site"
  if ! nginx -t; then
    if [[ -s $backup ]]; then install -m 644 "$backup" "$site"; else rm -- "$site"; fi
    rm -- "$candidate" "$backup"
    fail 'Nginx 校验失败，已恢复站点文件'
  fi
  rm -- "$candidate" "$backup"
  systemctl enable --now nginx
  systemctl reload nginx
}
if [[ -e $site ]]; then
  grep -Fxq '# Managed by task-life deploy.sh' "$site" || fail '同名站点已有其他配置'
fi
if [[ ! -s $cert/fullchain.pem ]]; then write_site http; fi
systemctl enable --now snapd.socket
if ! snap list certbot >/dev/null 2>&1; then snap install --classic certbot; fi
cb=/snap/bin/certbot
"$cb" --version
version=$("$cb" --version | awk '{print $2}')
dpkg --compare-versions "$version" ge 5.4 || fail '需要 Certbot 5.4 或更新版本'
acme=(certonly --non-interactive --agree-tos --register-unsafely-without-email
      --preferred-profile shortlived --webroot --webroot-path "$webroot" --ip-address "$ip")
if [[ ! -s $cert/fullchain.pem ]]; then
  "$cb" "${acme[@]}" --dry-run --cert-name task-life-ip
  "$cb" "${acme[@]}" --cert-name task-life-ip
fi
write_site tls
hook=/etc/letsencrypt/renewal-hooks/deploy/50-task-life-nginx
install -d -m 755 "$(dirname "$hook")"
cat > "$hook" <<'HOOK'
#!/bin/sh
set -eu
case "${RENEWED_LINEAGE:-}" in
  /etc/letsencrypt/live/task-life-ip) /usr/sbin/nginx -t; /usr/bin/systemctl reload nginx ;;
esac
HOOK
chmod 755 "$hook"
systemctl enable --now snap.certbot.renew.timer
"$cb" renew --cert-name task-life-ip --dry-run --run-deploy-hooks
systemctl list-timers --all snap.certbot.renew.timer --no-pager
openssl x509 -in "$cert/fullchain.pem" -noout -dates -ext subjectAltName

step '应用启动和验收'
printf 'HTTPS 地址 https://%s\n' "$ip"
printf '微信回调 https://%s/wechat/callback\n' "$ip"
printf '本人操作：sudoedit %s，填写百炼专属地址、轮换后的 API Key、微信 AppID 和 AppSecret；微信后台使用已生成的 Token。\n' "$envfile"
if ! grep -Eq '^LLM_BASE_URL=https://ws-[a-z0-9-]+(\.[a-z0-9-]+)*\.maas\.aliyuncs\.com/compatible-mode/v1$' "$envfile" ||
   ! grep -Eq '^LLM_API_KEY=sk-[^[:space:]]+$' "$envfile"; then
  printf '状态：证书及续期已验证，应用待填百炼配置。填写后重新运行本脚本。\n'
  exit 0
fi
grep -Fxq 'LLM_MODE=api' "$envfile" || fail '请确认 LLM_MODE=api'
grep -Fxq "PUBLIC_BASE_URL=https://$ip" "$envfile" || fail '请核对 PUBLIC_BASE_URL'
grep -Fxq 'AUTH_REQUIRED=1' "$envfile" || fail '请启用登录保护'
grep -Fxq 'SESSION_COOKIE_SECURE=1' "$envfile" || fail '请启用安全会话 Cookie'
systemctl enable task-life-assistant.service
systemctl restart task-life-assistant.service
curl --noproxy '*' --resolve "$ip:443:127.0.0.1" --retry 8 --retry-all-errors --retry-delay 1 --max-time 5 -fsS "https://$ip/health"
status=$(curl --noproxy '*' --resolve "$ip:443:127.0.0.1" -sS -o /dev/null -w '%{http_code}' "https://$ip/api/v1/tasks")
[[ $status == 401 ]] || fail "未登录任务接口预期 401，实际 $status"
systemctl is-active task-life-assistant nginx
printf '日志：sudo journalctl -u task-life-assistant -n 50 --no-pager\n'
printf '待验收：外部浏览器访问、免费额度确认后的 S01、微信扫码和 H5 同步、客服消息、提醒送达。\n'
printf '确认客服消息实发成功后，再启用 task-life-reminders.timer。\n'
