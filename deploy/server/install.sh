#!/usr/bin/env bash
# 在虚拟机上以 root 运行（由 deploy.sh 调用），可以重复执行。
set -euo pipefail

SRC="$(cd "$(dirname "$0")/../.." && pwd)"
APP=/opt/evolve

echo "==> 系统依赖"
if ! command -v caddy >/dev/null || ! command -v sqlite3 >/dev/null; then
    apt-get update -q
    apt-get install -y -q python3 python3-venv sqlite3 caddy cron
fi
id evolve >/dev/null 2>&1 || useradd --system --home-dir "$APP" --shell /usr/sbin/nologin evolve
mkdir -p "$APP/data"

echo "==> 代码和 Python 依赖"
rm -rf "$APP/app"
cp -r "$SRC/backend/app" "$APP/app"
cp "$SRC/backend/requirements.txt" "$APP/requirements.txt"
[ -d "$APP/.venv" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

if [ ! -f "$APP/.env" ]; then
    echo "==> 首次配置"
    read -rsp "请输入 OpenAI API Key（输入时不显示）: " OPENAI_KEY
    echo
    TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
    umask 077
    cat > "$APP/.env" <<ENV
OPENAI_API_KEY=$OPENAI_KEY
OPENAI_MODEL=gpt-5.4-mini
EVOLVE_TOKEN=$TOKEN
EVOLVE_DB=$APP/data/evolve.db
ENV
fi
chown -R evolve:evolve "$APP"
chmod 600 "$APP/.env"

echo "==> 后端服务"
install -m 644 "$SRC/deploy/server/evolve.service" /etc/systemd/system/evolve.service
systemctl daemon-reload
systemctl enable -q evolve
systemctl restart evolve

echo "==> HTTPS"
if [ -n "${EVOLVE_DOMAIN:-}" ]; then
    DOMAIN="$EVOLVE_DOMAIN"
else
    # 没有域名时用 sslip.io：<IP>.sslip.io 会自动解析到这个 IP，Caddy 可以为它申请正式证书
    IP=$(curl -fsS -H 'Metadata-Flavor: Google' \
        http://metadata.google.internal/computeMetadata/v1/instance/network-interfaces/0/access-configs/0/external-ip)
    DOMAIN="${IP//./-}.sslip.io"
fi
printf '%s {\n\treverse_proxy 127.0.0.1:8000\n}\n' "$DOMAIN" > /etc/caddy/Caddyfile
systemctl enable -q caddy
systemctl reload caddy 2>/dev/null || systemctl restart caddy

install -m 755 "$SRC/deploy/server/backup.sh" /etc/cron.daily/evolve-backup

echo "==> 检查"
for _ in $(seq 1 15); do
    curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1 && break
    sleep 1
done
if ! curl -fsS http://127.0.0.1:8000/health >/dev/null; then
    echo "后端没有启动成功，日志：" && journalctl -u evolve -n 30 --no-pager
    exit 1
fi

echo
echo "部署完成 ✓"
echo "  App 里的服务器地址： https://$DOMAIN"
echo "  访问口令：           $(grep '^EVOLVE_TOKEN=' "$APP/.env" | cut -d= -f2-)"
echo "（第一次访问时 Caddy 需要几十秒申请 HTTPS 证书）"
