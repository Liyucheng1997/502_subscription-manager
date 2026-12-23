# 订阅管家

把各处按月、按年付费的订阅收在一起：哪天扣、扣多少、用哪个账号开的。访问 https://subscription.liyucheng.me ，注册账号即可使用，手机上可以添加到主屏幕。

## 自动识别

所有来源走同一套识别规则（`recognize.py`，中、英、意等多语言），认出商家、套餐、金额、周期和下次扣费日，再合并到对应的订阅。

| 来源 | 做法 |
| --- | --- |
| 邮箱（主力） | IMAP 只读连接 Gmail、QQ、163、iCloud 等，首次扫描近 14 个月，之后每 3 小时增量扫描 |
| Google 脚本 | 在自己的 Google 账号里运行，把 Gmail 收据推过来，本站拿不到密码 |
| 账单文件 | 支付宝、微信、PayPal、银行的 CSV / XLSX，只留下认识的服务和规律扣款 |
| 手机通知 | iPhone 快捷指令或安卓 MacroDroid 把扣费短信、通知发到 `/api/ingest` |
| 粘贴、分享 | 粘贴收据或短信；安卓可以从其他应用直接分享过来 |

- 目录里的 115 个服务，收据里写明周期或有规律地扣过费，就自动建订阅；不认识的商家至少规律扣款三次，列为“可能是订阅”等待确认。
- 一次性充值、API 额度、退款、营销邮件不算订阅。
- 同一笔扣费的发票、收据、银行短信会合并；同一服务的两个账号会分开。
- 涨价、取消、扣款失败、该来的收据没来，都会在概览里提示并推送。
- 到了日子没有收据的，先按预计金额记账，收据到了再替换。

增加服务：编辑 `tools/build_catalog.py` 里的列表，重新生成 `catalog.json`。

## 隐私

授权码用 AES-256-GCM 加密后存入数据库，密钥在服务器的 `/etc/subscription.env`，与数据库分开。邮件原文识别后即丢弃，只保存商家、金额、日期等字段。只允许连接 `mailbox.py` 里列出的邮箱服务器，并校验证书。

## 本地运行

需要 Python 3.12+：

```sh
pip install -r requirements.txt
python server.py            # http://127.0.0.1:4982
python -m unittest discover -s tests -v
node --test tests/calc.test.mjs
python tests/ui_smoke.py    # 手机界面走查，需要 playwright，截图在 test-results/
```

环境变量：`PORT`、`SUB_ORIGIN`（必须与浏览器访问地址一致）、`SUB_DB`、`SUB_SECRET`（生产环境必填，至少 32 位）。

## 生产部署

推送到 main 后，GitHub Actions 跑完测试再通过 SSH 部署对应 commit。Secrets：`SUB_DEPLOY_KEY`、`SUB_KNOWN_HOSTS`、`SUB_DEPLOY_HOST`。部署密钥只能运行固定的部署命令。

代码在 `/opt/apps/subscription/releases/<commit>`，`current` 指向运行版本；systemd 服务 `subscription.service` 只监听 `127.0.0.1:4502`，Nginx 提供域名与 HTTPS。数据库在 `/var/lib/subscription/`。健康检查失败会自动退回上个版本，所以数据库结构变更须向后兼容。首次部署运行 `deploy/bootstrap.sh`。

```sh
sudo systemctl status subscription
sudo journalctl -u subscription -n 100
```

备份时用 SQLite backup API，并同时备份 `/etc/subscription.env`，缺了它已保存的授权码无法解密。

品牌图标来自 [Simple Icons](https://simpleicons.org)（CC0），界面图标来自 [Lucide](https://lucide.dev)（ISC）。汇率来自欧洲央行。
