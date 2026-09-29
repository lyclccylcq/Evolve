#!/bin/sh
# 每天备份一次数据库，保留最近 14 天
set -e
DIR=/opt/evolve/data
[ -f "$DIR/evolve.db" ] || exit 0
sqlite3 "$DIR/evolve.db" ".backup '$DIR/backup-$(date +%F).db'"
find "$DIR" -name 'backup-*.db' -mtime +14 -delete
