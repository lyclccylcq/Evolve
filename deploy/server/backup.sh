#!/bin/sh
# 每天备份一次所有用户的数据库，保留最近 14 天
set -e
DIR=/opt/evolve/data
DEST="$DIR/backups/$(date +%F)"
mkdir -p "$DEST"
[ -f "$DIR/evolve.db" ] && sqlite3 "$DIR/evolve.db" ".backup '$DEST/evolve.db'"
for DB in "$DIR"/users/*.db; do
    [ -f "$DB" ] && sqlite3 "$DB" ".backup '$DEST/$(basename "$DB")'"
done
[ -f "$DIR/users.json" ] && cp "$DIR/users.json" "$DEST/"
chown -R evolve:evolve "$DIR/backups"
find "$DIR/backups" -mindepth 1 -maxdepth 1 -type d -mtime +14 -exec rm -rf {} +
# 旧版备份文件
find "$DIR" -maxdepth 1 -name 'backup-*.db' -mtime +14 -delete
