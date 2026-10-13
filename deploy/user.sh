#!/usr/bin/env bash
# 管理服务器上的用户：每个用户一个访问口令、一份独立的数据。
#
#   ./deploy/user.sh add <名字>      新建用户，输出口令（只显示这一次，发给对方填进 App）
#   ./deploy/user.sh rotate <名字>   换口令，旧口令立即失效
#   ./deploy/user.sh remove <名字>   删除用户（数据库文件保留在服务器上）
#   ./deploy/user.sh list
set -euo pipefail

VM="${EVOLVE_VM:-evolve}"
ZONE="${EVOLVE_ZONE:-us-west1-b}"
CMD="${1:?用法: ./deploy/user.sh add|rotate|remove|list [名字]}"
NAME="${2:-}"
if [ -n "$NAME" ] && ! [[ "$NAME" =~ ^[a-z0-9][a-z0-9_-]{0,31}$ ]]; then
    echo "名字只能用小写字母、数字、- 和 _，最长 32 个字符" >&2
    exit 2
fi

gcloud compute ssh "$VM" --zone "$ZONE" --command \
    "sudo -u evolve sh -c 'cd /opt/evolve && set -a && . ./.env && set +a && .venv/bin/python -m app.users $CMD $NAME'"
