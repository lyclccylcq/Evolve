#!/usr/bin/env bash
# 在虚拟机上以 root 运行（由 deploy.sh 调用），可以重复执行。
set -euo pipefail

SRC="$(cd "$(dirname "$0")/../.." && pwd)"
APP=/opt/evolve

echo "==> 系统依赖"
packages=(python3 python3-venv sqlite3 caddy cron build-essential python3-dev libjpeg-dev zlib1g-dev)
missing=()
for package in "${packages[@]}"; do
    if ! dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -qx 'install ok installed'; then
        missing+=("$package")
    fi
done
if (( ${#missing[@]} )); then
    apt-get update -q
    apt-get install -y -q "${missing[@]}"
fi
id evolve >/dev/null 2>&1 || useradd --system --home-dir "$APP" --shell /usr/sbin/nologin evolve
mkdir -p "$APP/data"

if [ -n "${EVOLVE_TZ:-}" ] && [ "$(timedatectl show -p Timezone --value)" != "$EVOLVE_TZ" ]; then
    echo "==> 时区设为 $EVOLVE_TZ（原来是 $(timedatectl show -p Timezone --value)）"
    echo "    注意：数据库里已有的时间是按原时区记录的"
    timedatectl set-timezone "$EVOLVE_TZ"
fi

echo "==> 代码和 Python 依赖"
rm -rf "$APP/app"
cp -r "$SRC/backend/app" "$APP/app"
cp "$SRC/backend/requirements.txt" "$APP/requirements.txt"
[ -d "$APP/.venv" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade 'pip>=26.2.0'
MAX_CONCURRENCY=1 "$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

cp "$SRC/deploy/server/start.sh" "$SRC/deploy/server/fetch_secrets.py" "$APP/"

if [ ! -f "$APP/.env" ]; then
    echo "==> 首次配置"
    # 只放不敏感的配置；访问口令由 Secret Manager 注入。
    umask 077
    cat > "$APP/.env" <<ENV
EVOLVE_DB=$APP/data/evolve.db
EVOLVE_SECRETS=gcp
ENV
fi
chown -R evolve:evolve "$APP"
chmod 600 "$APP/.env"

# Never replace an operator-filled encryption file on later deployments.
if [ ! -e "$APP/ai-secrets.env" ] && [ ! -L "$APP/ai-secrets.env" ]; then
    install -m 600 -o root -g root "$SRC/deploy/server/ai-secrets.env.example" "$APP/ai-secrets.env"
fi
[ ! -L "$APP/ai-secrets.env" ] && [ -f "$APP/ai-secrets.env" ] || { echo "加密配置必须是普通文件"; exit 1; }
chown root:root "$APP/ai-secrets.env"
chmod 600 "$APP/ai-secrets.env"
mkdir -p /etc/systemd/system/evolve.service.d
install -m 644 "$SRC/deploy/server/20-ai-secrets.conf" /etc/systemd/system/evolve.service.d/20-ai-secrets.conf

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
printf '%s {\n\trequest_body {\n\t\tmax_size 2097152\n\t}\n\treverse_proxy 127.0.0.1:8000\n}\n' "$DOMAIN" > /etc/caddy/Caddyfile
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
echo "  你自己的访问口令：   在本机运行 gcloud secrets versions access latest --secret evolve-token"
echo "  邀请朋友：           ./deploy/user.sh invite [天数] [人数]"
echo "（第一次访问时 Caddy 需要几十秒申请 HTTPS 证书）"
