#!/bin/sh
# 在 Mac 上运行。
#   push.sh first  root@服务器 域名    第一次上线：装环境、传题目和答案库、启动
#   push.sh update root@服务器         以后更新程序和题目，不动线上答案
#   push.sh backup root@服务器         把线上答案库拷回本机数据目录
set -eu
MODE="$1"
HOST="$2"
APP=$(cd "$(dirname "$0")/.." && pwd)
DATA="${DATA_DIR:-$APP-数据}"
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export COPYFILE_DISABLE=1

if [ "$MODE" = backup ]; then
    OUT="$DATA/backups/cloud-$(date +%Y%m%d-%H%M%S).sqlite"
    ssh "$HOST" "sqlite3 /var/lib/grading/db.sqlite \".backup '/root/grading-copy.sqlite'\""
    scp -q "$HOST:/root/grading-copy.sqlite" "$OUT"
    ssh "$HOST" rm -f /root/grading-copy.sqlite
    chmod 600 "$OUT"
    sqlite3 "$OUT" "pragma integrity_check" "select '答案数', count(*) from answers"
    echo "$OUT"
    exit 0
fi

[ -z "$(git -C "$APP" status --porcelain)" ] || { echo "代码有没提交的改动，先提交" >&2; exit 1; }
VERSION="$(date +%Y%m%d-%H%M%S)-$(git -C "$APP" rev-parse --short HEAD)"
git -C "$APP" archive --format=tar.gz -o "$T/app.tgz" HEAD
mkdir "$T/data"
mkdir "$T/data/content"
cp -R "$DATA/content/packs" "$DATA/content/img" "$T/data/content/"
if [ "$MODE" = first ]; then
    sqlite3 "$DATA/db.sqlite" ".backup '$T/data/db.sqlite'"
    sqlite3 "$T/data/db.sqlite" "delete from sessions"
    tar -czf "$T/data.tgz" -C "$T/data" content db.sqlite
else
    tar -czf "$T/data.tgz" -C "$T/data" content
fi
scp -q "$APP/deploy/server.sh" "$T/app.tgz" "$T/data.tgz" "$HOST:/root/"
[ "$MODE" != first ] || ssh "$HOST" sh /root/server.sh setup "$3"
ssh "$HOST" sh /root/server.sh data /root/data.tgz
ssh "$HOST" sh /root/server.sh release "$VERSION" /root/app.tgz
