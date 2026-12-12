#!/bin/sh
# 后端启动入口。账号口令由 GCP 注入；加密主密钥由独立 EnvironmentFile 注入。
set -e
if [ "${EVOLVE_SECRETS:-}" = "gcp" ]; then
    # Assignment preserves the fetch exit code. Never eval partial output after a failed fetch.
    secret_exports="$(/usr/bin/python3 /opt/evolve/fetch_secrets.py)"
    eval "$secret_exports"
    unset secret_exports
    : "${EVOLVE_TOKEN:?Account authentication secret is required}"
fi
exec /opt/evolve/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
