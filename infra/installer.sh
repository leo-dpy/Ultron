#!/usr/bin/env bash
# Installation d'Ultron dans le conteneur (à lancer UNE fois, en root). Ne contient aucun secret.
# Prérequis : Debian 12, utilisateur leo avec Claude Code connecté (~/.local/bin/claude).
set -euo pipefail
apt-get update -qq && apt-get install -y -qq git curl python3-venv >/dev/null
id runner >/dev/null 2>&1 || useradd -r -m -s /bin/bash runner
if [ ! -d /opt/ultron/.git ]; then
  install -d -o runner -g runner /opt/ultron
  su runner -c "git clone -q https://github.com/leo-dpy/ultron /opt/ultron"
fi
install -m 755 /opt/ultron/infra/deploy-site /usr/local/bin/deploy-site
install -m 644 /opt/ultron/infra/deploy.service /opt/ultron/infra/deploy.timer /opt/ultron/infra/ultron.service /etc/systemd/system/
install -d /etc/deploy
[ -f /etc/deploy/site.env ] && grep -q "BUILD_CMD=\"python3" /etc/deploy/site.env || install -m 644 /opt/ultron/infra/site.env.example /etc/deploy/site.env
echo "runner ALL=(root) NOPASSWD: /usr/bin/systemctl restart ultron" > /etc/sudoers.d/ultron-deploy
chmod 440 /etc/sudoers.d/ultron-deploy && visudo -cf /etc/sudoers.d/ultron-deploy
systemctl daemon-reload
systemctl enable ultron.service deploy.timer
rm -f /var/lib/deploy/deployed               # force un déploiement complet (venv + redémarrage)
systemctl restart deploy.timer
echo "Installé. Suivi : journalctl -u deploy.service -u ultron.service -f"
