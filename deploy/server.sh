#!/bin/sh
# 在服务器上以 root 运行，由 push.sh 调用。
# server.sh setup 域名 | server.sh data 数据包 | server.sh release 版本 代码包 | server.sh rollback 版本
set -eu
D=/var/lib/grading
R=/opt/grading

activate() {
    ln -sfn "$R/releases/$1" "$R/current"
    cp "$R/current/deploy/grading.service" /etc/systemd/system/grading.service
    systemctl daemon-reload
    systemctl enable -q grading
    systemctl restart grading
    for i in 1 2 3 4 5 6 7 8 9 10; do
        sleep 1
        curl -fsS -o /dev/null http://127.0.0.1:8850/ && return 0
    done
    return 1
}

case "$1" in
setup)
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q
    apt-get install -yq python3 python3-openpyxl sqlite3 curl caddy ufw unattended-upgrades
    id grading >/dev/null 2>&1 || useradd --system --home-dir "$D" --shell /usr/sbin/nologin grading
    install -d -o grading -g grading -m 700 "$D" "$D/backups"
    install -d -m 755 "$R" "$R/releases"
    printf '%s {\n    encode gzip\n    header Strict-Transport-Security "max-age=31536000"\n    reverse_proxy 127.0.0.1:8850\n}\n' "$2" > /etc/caddy/Caddyfile
    systemctl enable -q caddy
    systemctl restart caddy
    ufw allow OpenSSH >/dev/null
    ufw allow 80/tcp >/dev/null
    ufw allow 443/tcp >/dev/null
    ufw --force enable >/dev/null
    ;;
data)
    # 题目和图片每次覆盖；答案库只在服务器上还没有时才放，绝不覆盖线上答案
    T=$(mktemp -d)
    tar -xzf "$2" -C "$T"
    if [ -e "$D/db.sqlite" ]; then
        echo "服务器上已有答案库，保留不动"
    else
        install -o grading -g grading -m 600 "$T/db.sqlite" "$D/db.sqlite"
    fi
    rm -rf "$D/content.new"
    cp -R "$T/content" "$D/content.new"
    chown -R grading:grading "$D/content.new"
    rm -rf "$D/content.old"
    [ ! -e "$D/content" ] || mv "$D/content" "$D/content.old"
    mv "$D/content.new" "$D/content"
    rm -rf "$T" "$2"
    ;;
release)
    OLD=$(readlink "$R/current" || true)
    [ ! -e "$D/db.sqlite" ] || sqlite3 "$D/db.sqlite" ".backup '$D/backups/before-$2.sqlite'"
    rm -rf "$R/releases/$2"
    mkdir "$R/releases/$2"
    tar -xzf "$3" -C "$R/releases/$2" --no-same-owner
    rm -f "$3"
    if activate "$2"; then
        echo "已上线 $2"
    else
        echo "新版本起不来" >&2
        journalctl -u grading -n 20 --no-pager >&2
        [ -z "$OLD" ] || { activate "$(basename "$OLD")" && echo "已退回 $(basename "$OLD")" >&2; }
        exit 1
    fi
    ;;
rollback)
    activate "$2"
    echo "已切到 $2"
    ;;
*)
    echo "不认识的命令 $1" >&2
    exit 1
    ;;
esac
