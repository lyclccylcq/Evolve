#!/bin/sh
# 后端启动入口（systemd 调用）。EVOLVE_SECRETS=gcp 时先从 Secret Manager 读取密钥。
set -e
if [ "${EVOLVE_SECRETS:-}" = "gcp" ]; then
    eval "$(/usr/bin/python3 /opt/evolve/fetch_secrets.py)"
fi
exec /opt/evolve/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
