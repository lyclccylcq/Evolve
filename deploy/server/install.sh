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
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

cp "$SRC/deploy/server/start.sh" "$SRC/deploy/server/fetch_secrets.py" "$APP/"

if [ ! -f "$APP/.env" ]; then
    echo "==> 首次配置"
    # 只放不敏感的配置；OpenAI key 和访问口令在 Secret Manager 里（create-vm.sh 创建）。
    # 不写 OPENAI_MODEL：用代码里的默认模型，以后换默认模型只改代码
    umask 077
    cat > "$APP/.env" <<ENV
EVOLVE_DB=$APP/data/evolve.db
EVOLVE_SECRETS=gcp
ENV
fi
# 以前首次配置时写进去的旧默认模型会盖住代码里的默认值，去掉；自己改过的模型名保留
if grep -qx 'OPENAI_MODEL=gpt-5.4-mini' "$APP/.env"; then
    echo "==> 去掉 .env 里的旧默认模型 gpt-5.4-mini，改用代码里的默认模型"
    sed -i '/^OPENAI_MODEL=gpt-5\.4-mini$/d' "$APP/.env"
fi
if grep -q '^OPENAI_MODEL=' "$APP/.env"; then
    echo "提示：.env 里指定了 $(grep '^OPENAI_MODEL=' "$APP/.env")，会覆盖代码里的默认模型"
fi
if grep -qE '^(OPENAI_API_KEY|EVOLVE_TOKEN)=' "$APP/.env"; then
    echo "提示：.env 里还有明文密钥。确认 Secret Manager 可用后，请删除这两行并加上 EVOLVE_SECRETS=gcp"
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
echo "  你自己的访问口令：   在本机运行 gcloud secrets versions access latest --secret evolve-token"
echo "  邀请朋友：           ./deploy/user.sh invite [天数] [人数]"
echo "（第一次访问时 Caddy 需要几十秒申请 HTTPS 证书）"
