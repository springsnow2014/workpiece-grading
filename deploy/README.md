# 上云

服务器：Ubuntu 24.04，2 核 4G，40G 硬盘；放行 22、80、443；域名解析到服务器公网 IP。

    deploy/push.sh first  root@服务器 grading.公司域名    # 第一次
    deploy/push.sh update root@服务器                    # 以后更新
    deploy/push.sh backup root@服务器                    # 拷回线上答案

- 更新前自动备份答案库；新版本起不来会自动退回上一版。
- 线上答案库只在第一次上传，之后任何更新都不覆盖它。
- 手动退回：在服务器上 `sh /root/server.sh rollback 版本号`，版本号见 `/opt/grading/releases`。
- 正式上线后不要再在本机答题，本机和云端的答案不会互相同步。
