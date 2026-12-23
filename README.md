# 订阅管家

把各处按月、按年付费的订阅收在一起：哪天扣、扣多少、用哪个账号开的。访问 https://subscription.liyucheng.me ，注册账号即可使用，手机上可以添加到主屏幕。

## 使用

- **日历**：每个扣费日显示服务图标，左右滑动翻月，点某天看当天明细；顶部是当月合计，已扣的图标变淡。
- **添加**：名称、金额、周期、下次扣费日，一屏填完，备注可不填。116 个常见服务点图标即可带出名称、图标和分类。选了按月付、日期却在几个月后时会提醒核对。
- **统计**：每月平均、近 12 个月花费、各分类占比，外币按欧洲央行汇率折算。
- **提醒**：手机推送，或把扣费日订阅到系统日历。

设置里的「批量录入」可以从支付宝、微信、PayPal、银行账单（CSV / XLSX）、粘贴的收据、手机转发的扣费通知里找订阅，识别规则在 `recognize.py` 和 `billfile.py`。认识的服务直接归入订阅，不认识的商家规律扣款三次后列为“可能是订阅”等待确认。

增加服务或图标：编辑 `tools/build_catalog.py`，重新生成 `catalog.json` 和 `icons/brands/`。

## 本地运行

需要 Python 3.12+：

```sh
pip install -r requirements.txt
python server.py            # http://127.0.0.1:4982
python -m unittest discover -s tests -v
node --test tests/calc.test.mjs
python tests/ui_smoke.py    # 手机界面走查，需要 playwright，截图在 test-results/
```

环境变量：`PORT`、`SUB_ORIGIN`（必须与浏览器访问地址一致）、`SUB_DB`。

## 生产部署

推送到 main 后，GitHub Actions 跑完测试再通过 SSH 部署对应 commit。Secrets：`SUB_DEPLOY_KEY`、`SUB_KNOWN_HOSTS`、`SUB_DEPLOY_HOST`。部署密钥只能运行固定的部署命令。

代码在 `/opt/apps/subscription/releases/<commit>`，`current` 指向运行版本；systemd 服务 `subscription.service` 只监听 `127.0.0.1:4502`，Nginx 提供域名与 HTTPS。数据库在 `/var/lib/subscription/`。健康检查失败会自动退回上个版本，所以数据库结构变更须向后兼容。首次部署运行 `deploy/bootstrap.sh`。

```sh
sudo systemctl status subscription
sudo journalctl -u subscription -n 100
```

备份时用 SQLite backup API，不要直接复制正在写入的数据库文件。

品牌图标来自 [Simple Icons](https://simpleicons.org)（CC0）、[SVG Logos](https://github.com/gilbarbara/logos)（CC0）和 [LobeHub Icons](https://github.com/lobehub/lobe-icons)（MIT），界面图标来自 [Lucide](https://lucide.dev)（ISC）。汇率来自欧洲央行。
