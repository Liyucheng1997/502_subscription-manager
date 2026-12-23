#!/usr/bin/env bash
# 首次部署时以 root 运行一次，先把 deploy/ 目录复制到 /tmp/subscription-setup。
set -euo pipefail
cd /tmp/subscription-setup
id subscription >/dev/null 2>&1 || useradd --system --home /var/lib/subscription --shell /usr/sbin/nologin subscription
install -d -o subscription -g subscription -m 700 /var/lib/subscription
install -d -o ubuntu -g ubuntu -m 755 /opt/apps/subscription /opt/apps/subscription/releases
# 加密邮箱授权码的密钥：只生成一次，丢失后需要重新连接邮箱
[[ -e /etc/subscription.env ]] || (umask 077; printf 'SUB_SECRET=%s\n' "$(openssl rand -hex 32)" > /etc/subscription.env)
install -o root -g root -m 755 subscription-deploy /usr/local/bin/subscription-deploy
install -o root -g root -m 644 subscription.service /etc/systemd/system/subscription.service
printf '%s\n' 'ubuntu ALL=(root) NOPASSWD: /usr/bin/systemctl restart subscription.service' > /etc/sudoers.d/subscription-deploy
chmod 440 /etc/sudoers.d/subscription-deploy
visudo -cf /etc/sudoers.d/subscription-deploy
if [[ ! -e /etc/nginx/sites-available/subscription.liyucheng.me ]]; then
  install -o root -g root -m 644 nginx.conf /etc/nginx/sites-available/subscription.liyucheng.me
  ln -s /etc/nginx/sites-available/subscription.liyucheng.me /etc/nginx/sites-enabled/subscription.liyucheng.me
fi
systemctl daemon-reload
systemctl enable subscription.service
nginx -t
systemctl reload nginx
