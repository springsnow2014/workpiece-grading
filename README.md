# 工件难度评审系统

按账号分发难度评审题目、收集答案、定结论。

## 本机运行

    pip install -r requirements.txt
    python app/server.py 8850

打开 http://127.0.0.1:8850。首次启动会建账号，初始密码写在数据目录的 `initial-passwords.txt`。

账号名单放在数据目录的 `accounts.json`：`[["账号", "姓名", "角色"], ...]`，只在首次启动时读取。角色：`admin` 管理员，`engineer` 工艺师，`director` 总监兼工艺师（答题，另可看统计、审题、定结论）。

## 数据目录

默认是本目录旁边的 `<目录名>-数据`，可用环境变量 `DATA_DIR` 指定。题目、图纸、答案、备份都在里面，**不提交到 Git**。

    content/packs/*.json   题包（改动后立即生效；改过题面的题，旧答案自动不再计入）
    content/img/           图片
    db.sqlite              账号和答案
    backups/               每天一份，保留 30 份
    snapshots/             每次导出留一份，用于对比变化

## 规则

- 6 人中 5 人一致锁定；4 人一致为“接近一致”；2 人以上“没做过”暂定；2 人以上标“存疑”单独处理。
- 只统计已提交的套题。提交后要改，由管理员退回。

## 测试

    python tests/test_app.py

## 分支与发布

`dev` 开发，`main` 是线上版。推到 GitHub 后自动跑测试；上线用 `deploy/push.sh`，见 `deploy/README.md`。
