#!/usr/bin/env bash
# Intentionally does not buy/provision resources, set firewall, start services,
# request certificates, change Caddy configuration, or overwrite existing secrets.
set -euo pipefail
cd /opt/task-life-assistant
if [[ ${EUID} -ne 0 ]]; then echo "Run with sudo on the server"; exit 1; fi
[[ -f mvp/app.py && -f deploy/linux/mvp.env.example ]] || exit 1
python3 -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ required"'
if ! id tasklife >/dev/null 2>&1; then
  useradd --system --user-group --no-create-home --shell /usr/sbin/nologin tasklife
fi
install -d -m 0700 -o tasklife -g tasklife /var/lib/task-life-assistant
if [[ ! -e /etc/task-life-assistant.env ]]; then
  install -m 0600 -o root -g root deploy/linux/mvp.env.example /etc/task-life-assistant.env
fi
for unit in task-life-assistant.service task-life-reminders.service task-life-reminders.timer; do
  install -m 0644 "deploy/linux/$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
echo "Installed units only. Edit /etc/task-life-assistant.env; configure HTTPS, then start services."
