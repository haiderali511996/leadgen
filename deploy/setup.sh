#!/usr/bin/env bash
# Installs or updates the lead app on an Ubuntu or Debian server.
# Usage: sudo bash setup.sh <domain> <folder holding mailapp.py, leadwatch.py, outreach.html>
# Safe to run again; it never touches the data folder (settings, leads, access code).
set -euo pipefail

DOMAIN="${1:?domain is required, e.g. leads.example.com}"
SRC="${2:?source folder is required}"
APP=/opt/leadgen

if ! [[ "$DOMAIN" =~ ^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$ ]]; then
  echo "Domain looks wrong: $DOMAIN" >&2; exit 1
fi
if ! command -v apt-get >/dev/null; then
  echo "This script supports Ubuntu and Debian only." >&2; exit 1
fi

export DEBIAN_FRONTEND=noninteractive
command -v python3 >/dev/null || { apt-get update -y; apt-get install -y python3; }
command -v caddy   >/dev/null || { apt-get update -y; apt-get install -y caddy; }

id leadgen >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin leadgen
install -d -m 755 "$APP" "$APP/app"
install -d -m 700 -o leadgen -g leadgen "$APP/data"
install -m 644 "$SRC/mailapp.py" "$SRC/leadwatch.py" "$SRC/outreach.html" "$APP/app/"

cat > /etc/caddy/Caddyfile <<CADDY
$DOMAIN {
	encode gzip
	header Strict-Transport-Security "max-age=31536000"
	reverse_proxy 127.0.0.1:8765
}
CADDY

unit() {  # unit <name> <description> <script>
cat > "/etc/systemd/system/$1.service" <<UNIT
[Unit]
Description=$2
After=network-online.target
Wants=network-online.target

[Service]
User=leadgen
Group=leadgen
WorkingDirectory=$APP/app
Environment=APP_HOST=$DOMAIN
Environment=APP_URL=https://$DOMAIN
Environment=MAIL_ENV=$APP/data/mail.env
Environment=LEADWATCH_DIR=$APP/data
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 $APP/app/$3
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$APP/data

[Install]
WantedBy=multi-user.target
UNIT
}
unit leadgen-app   "Lead app (web page, email)"        mailapp.py
unit leadgen-watch "Lead watcher (checks feeds)"       leadwatch.py

systemctl daemon-reload
systemctl enable --now leadgen-app leadgen-watch caddy
systemctl restart leadgen-app leadgen-watch
systemctl reload caddy || systemctl restart caddy

echo "Deployed. Open https://$DOMAIN"
echo "To see your access code, run on the server:  sudo cat $APP/data/app_code.txt"
