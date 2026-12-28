# 部署说明（给测试专员）

系统：Ubuntu 24.04，2 核 4G，40G 硬盘。外网访问，HTTPS。

## 一、你需要的东西

- 服务器：root 或 sudo 权限，能 SSH 登录，安全组放行 22、80、443。
- 域名：一个子域名（如 `grading.xxx.com`），解析到服务器公网 IP。
- 服务器能访问外网（安装软件包、申请证书）。
- 部署包（由负责人提供）：程序包 `app.tgz`、数据包 `data.tgz`。两个包不含明文密码，答案库单独给。

## 二、部署步骤

以下命令在服务器上以 root 执行。

1. 装基础软件：

       apt-get update && apt-get install -y python3 python3-openpyxl sqlite3 curl caddy ufw unattended-upgrades

2. 建运行用户和目录：

       useradd --system --home-dir /var/lib/grading --shell /usr/sbin/nologin grading
       install -d -o grading -g grading -m 700 /var/lib/grading /var/lib/grading/backups
       install -d -m 755 /opt/grading/releases

3. 放程序和数据：

       mkdir /opt/grading/releases/first && tar -xzf app.tgz -C /opt/grading/releases/first
       ln -sfn /opt/grading/releases/first /opt/grading/current
       tar -xzf data.tgz -C /var/lib/grading
       chown -R grading:grading /var/lib/grading

   如果数据包里有 `db.sqlite`，它就是账号和答案库，权限保持 600。

4. 装服务：

       cp /opt/grading/current/deploy/grading.service /etc/systemd/system/
       systemctl daemon-reload && systemctl enable --now grading
       curl -fsS http://127.0.0.1:8850/ >/dev/null && echo 服务正常

5. 配置 HTTPS。把 `/etc/caddy/Caddyfile` 改成：

       grading.你的域名.com {
           encode gzip
           header Strict-Transport-Security "max-age=31536000"
           reverse_proxy 127.0.0.1:8850
       }

   然后：

       systemctl restart caddy

   Caddy 会自动申请证书，需要 80、443 端口能从外网访问。

6. 防火墙：

       ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable

7. 备份：每天备份一次数据库到另一台机器，至少保留 30 份。

## 三、检查是否正常

- 浏览器打开 `https://grading.你的域名.com`，应看到登录页，地址栏显示锁形图标。
- 用负责人给的测试账号登录，首次要求改密码。
- 检查三件事：题包列表显示 11 套（第 10、11 套为锁定状态）；用负责人提供的测试账号登录后能看到题目；总监账号能打开结果页。

## 四、更新

程序更新由负责人在本地打包，你按下面做：

    cd /opt/grading && tar -xzf 新的app.tgz -C releases/版本号
    sqlite3 /var/lib/grading/db.sqlite ".backup '/var/lib/grading/backups/before-版本号.sqlite'"
    ln -sfn /opt/grading/releases/版本号 /opt/grading/current
    systemctl restart grading

**更新前一定先做备份。** 数据库在 `/var/lib/grading/db.sqlite`，不要用新的数据包覆盖它。

## 五、出错时

- 服务起不来：`journalctl -u grading -n 50 --no-pager`，把输出发给负责人。
- 退回旧版：`ln -sfn /opt/grading/releases/旧版本号 /opt/grading/current && systemctl restart grading`。
- 网址打不开：先检查域名解析和 80/443 端口，再看 `systemctl status caddy`。

## 六、不能做的事

- 不要把数据库或答案文件发到群里或个人邮箱。
- 不要在服务器上直接改答案。
- 不要关闭 HTTPS。
- 图纸是客户资料，只留在服务器上。
