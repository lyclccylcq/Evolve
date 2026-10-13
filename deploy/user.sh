#!/usr/bin/env bash
# 管理服务器上的用户：每个用户一个访问口令、一份独立的数据。
#
#   ./deploy/user.sh invite [天数] [人数]   生成邀请码发到群里，默认 7 天内有效、最多 10 人
#                                          朋友在 App「设置 → 用邀请码加入」填邀请码和名字即可
#   ./deploy/user.sh invites               所有邀请码和使用情况
#   ./deploy/user.sh revoke <邀请码>       提前作废邀请码（已经加入的人不受影响）
#   ./deploy/user.sh list                  所有用户（编号、名字）和今天的 AI 次数
#   ./deploy/user.sh rotate <编号>         换口令，旧口令立即失效（朋友重装 App 丢了口令时用，把新口令发给他）
#   ./deploy/user.sh remove <编号>         删除用户（数据库文件保留在服务器上）
#   ./deploy/user.sh add <编号>            不用邀请码，直接新建用户并输出口令
set -euo pipefail

VM="${EVOLVE_VM:-evolve}"
ZONE="${EVOLVE_ZONE:-us-west1-b}"
[ $# -ge 1 ] || { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
for ARG in "$@"; do
    if ! [[ "$ARG" =~ ^[A-Za-z0-9_-]{1,32}$ ]]; then
        echo "参数只能用字母、数字、- 和 _：$ARG" >&2
        exit 2
    fi
done

gcloud compute ssh "$VM" --zone "$ZONE" --command \
    "sudo -u evolve sh -c 'cd /opt/evolve && set -a && . ./.env && set +a && .venv/bin/python -m app.users $*'"
