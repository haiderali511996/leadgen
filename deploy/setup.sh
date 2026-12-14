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

id leadgen >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin leadgen
install -d -m 755 "$APP" "$APP/app"
install -d -m 700 -o leadgen -g leadgen "$APP/data"
install -m 644 "$SRC/mailapp.py" "$SRC/leadwatch.py" "$SRC/bizfinder.py" "$SRC/outreach.html" "$SRC/tracker.html" "$APP/app/"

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
systemctl enable --now leadgen-app leadgen-watch
systemctl restart leadgen-app leadgen-watch
sleep 3
if ! systemctl is-active --quiet leadgen-app; then
  echo "The app did not start. Its last log lines:" >&2
  journalctl -u leadgen-app -n 20 --no-pager >&2 || true
  exit 1
fi

# ---- HTTPS front end -------------------------------------------------------
# Uses whatever web server this machine already has, and never edits other sites.
port_owner() { ss -ltnpH "sport = :$1" 2>/dev/null | grep -o 'users:(("[^"]*' | head -1 | cut -d'"' -f2; }

if command -v nginx >/dev/null; then
  echo "Found nginx: adding a site for $DOMAIN"
  if [ -d /etc/nginx/sites-available ] && [ -d /etc/nginx/sites-enabled ]; then
    CONF=/etc/nginx/sites-available/leadgen.conf
    LINK=/etc/nginx/sites-enabled/leadgen.conf
  else
    CONF=/etc/nginx/conf.d/leadgen.conf
    LINK=
  fi
  CERT=/etc/letsencrypt/live/$DOMAIN
  PROXY="location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_read_timeout 150s;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }"
  nginx_apply() {  # test the new site; on failure remove it so other sites are unaffected
    [ -z "$LINK" ] || ln -sf "$CONF" "$LINK"
    if ! nginx -t 2>/dev/null; then
      nginx -t || true
      rm -f "$CONF" "$LINK"
      echo "nginx rejected the configuration, so the $DOMAIN site was removed again. Nothing else was changed." >&2
      exit 1
    fi
    systemctl reload nginx
  }
  if [ ! -f "$CERT/fullchain.pem" ]; then
    # Plain HTTP site first, so the certificate can be issued for it.
    cat > "$CONF" <<NGINX
server {
    listen 80;
    server_name $DOMAIN;
    $PROXY
}
NGINX
    nginx_apply
    command -v certbot >/dev/null || { apt-get update -y; apt-get install -y certbot python3-certbot-nginx; }
    # "certonly": certbot only fetches the certificate; this script writes the nginx site itself.
    if ! certbot certonly --nginx -d "$DOMAIN" --non-interactive --agree-tos \
         --register-unsafely-without-email --keep-until-expiring; then
      echo "Could not get an HTTPS certificate for $DOMAIN." >&2
      echo "Check that its DNS A record points at this server and that ports 80 and 443 are open, then run the deploy again." >&2
      exit 1
    fi
  fi
  cat > "$CONF" <<NGINX
server {
    listen 80;
    server_name $DOMAIN;
    return 301 https://\$host\$request_uri;
}
server {
    listen 443 ssl;
    server_name $DOMAIN;
    ssl_certificate     $CERT/fullchain.pem;
    ssl_certificate_key $CERT/privkey.pem;
    add_header Strict-Transport-Security "max-age=31536000" always;
    client_max_body_size 1m;
    $PROXY
}
NGINX
  nginx_apply
elif command -v apache2 >/dev/null; then
  echo "This server runs Apache. The app is running on 127.0.0.1:8765, but this script does not edit Apache." >&2
  echo "Add a virtual host for $DOMAIN that proxies to http://127.0.0.1:8765 and has HTTPS." >&2
  exit 1
else
  if ! command -v caddy >/dev/null; then
    for port in 80 443; do
      owner="$(port_owner "$port")"
      if [ -n "$owner" ]; then
        echo "Port $port is already used by '$owner', so no web server was installed." >&2
        echo "The app is running on 127.0.0.1:8765. Point that program at it for $DOMAIN, with HTTPS." >&2
        exit 1
      fi
    done
    apt-get update -y
    apt-get install -y debian-keyring debian-archive-keyring apt-transport-https curl gnupg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
      | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
      > /etc/apt/sources.list.d/caddy-stable.list
    apt-get update -y
    apt-get install -y caddy
    : > /etc/caddy/Caddyfile        # fresh install: drop the package's sample site
  fi
  if ! grep -q "^$DOMAIN {" /etc/caddy/Caddyfile 2>/dev/null; then
    cat >> /etc/caddy/Caddyfile <<CADDY

$DOMAIN {
	encode gzip
	header Strict-Transport-Security "max-age=31536000"
	reverse_proxy 127.0.0.1:8765
}
CADDY
  fi
  systemctl enable --now caddy
  systemctl reload caddy || systemctl restart caddy
fi

echo "Deployed. Open https://$DOMAIN"
echo "To see your access code, run on the server:  sudo cat $APP/data/app_code.txt"
