#!/usr/bin/env bash
# 把 backend 发布到虚拟机。第一次运行会安装依赖并询问 OpenAI API Key，之后每次运行就是更新代码并重启。
# 使用自己的域名：EVOLVE_DOMAIN=api.example.com ./deploy/deploy.sh（先把域名 A 记录指向服务器 IP）
set -euo pipefail

VM="${EVOLVE_VM:-evolve}"
ZONE="${EVOLVE_ZONE:-us-west1-b}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PKG="$(mktemp -d)/evolve.tar.gz"
# 服务器用和这台电脑一样的时区，「今天」才和手机上一致
TZ_NAME="${EVOLVE_TZ:-$(readlink /etc/localtime | sed 's|.*/zoneinfo/||')}"

# 只打包源码，不包含 .env / .venv / 数据库；去掉 macOS 的扩展属性，避免服务器解压时报提示
COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata -czf "$PKG" -C "$ROOT" --exclude __pycache__ \
    backend/app backend/requirements.txt deploy/server

gcloud compute scp --zone "$ZONE" "$PKG" "$VM:/tmp/evolve.tar.gz"
gcloud compute ssh "$VM" --zone "$ZONE" --command "\
    sudo rm -rf /tmp/evolve-src && mkdir -p /tmp/evolve-src && \
    tar -xzf /tmp/evolve.tar.gz -C /tmp/evolve-src && \
    sudo EVOLVE_DOMAIN='${EVOLVE_DOMAIN:-}' EVOLVE_TZ='$TZ_NAME' bash /tmp/evolve-src/deploy/server/install.sh" -- -t
