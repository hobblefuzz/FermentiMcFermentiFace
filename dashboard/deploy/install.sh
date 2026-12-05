#!/bin/sh
# Install or update the fermenter dashboard on a plain Debian host
# (e.g. a Proxmox LXC container).  Run as root.  Safe to re-run: a second run
# pulls the latest code, refreshes the venv and restarts the service — so it
# doubles as the update command.
#
#   sh install.sh
#
# Overridable via environment: REPO_URL, DIR, SVC_USER.
set -eu

REPO_URL=${REPO_URL:-https://github.com/hobblefuzz/FermentiMcFermentiFace.git}
DIR=${DIR:-/opt/FermentiMcFermentiFace}
SVC_USER=${SVC_USER:-fermenter}
APP="$DIR/dashboard"

if [ "$(id -u)" -ne 0 ]; then
    echo "run as root" >&2; exit 1
fi

echo "== packages"
apt-get update -q
apt-get install -y -q git python3-venv sqlite3 ca-certificates

echo "== service user '$SVC_USER'"
# A plain system user without sudo rights: the dashboard's power buttons then
# can't shut the container down (they are meant for a dedicated Pi).
id -u "$SVC_USER" >/dev/null 2>&1 || \
    useradd --system --create-home --shell /usr/sbin/nologin "$SVC_USER"

echo "== code in $DIR"
if [ -d "$DIR/.git" ]; then
    runuser -u "$SVC_USER" -- git -C "$DIR" pull --ff-only
else
    git clone "$REPO_URL" "$DIR"
    chown -R "$SVC_USER": "$DIR"
fi
runuser -u "$SVC_USER" -- mkdir -p "$APP/data"

echo "== python venv"
[ -x "$APP/venv/bin/python" ] || runuser -u "$SVC_USER" -- python3 -m venv "$APP/venv"
runuser -u "$SVC_USER" -- "$APP/venv/bin/pip" install -q --upgrade pip
runuser -u "$SVC_USER" -- "$APP/venv/bin/pip" install -q -r "$APP/requirements.txt"

echo "== systemd unit"
cat > /etc/systemd/system/fermenter.service <<EOF
[Unit]
Description=FermentiMcFermentiFace dashboard
After=network-online.target
Wants=network-online.target

[Service]
User=$SVC_USER
WorkingDirectory=$APP
ExecStart=$APP/venv/bin/python server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable fermenter >/dev/null
systemctl restart fermenter

sleep 3
if systemctl is-active --quiet fermenter; then
    echo "== OK — dashboard on http://$(hostname -I | awk '{print $1}'):8080/"
else
    echo "== service failed to start:" >&2
    journalctl -u fermenter -n 30 --no-pager >&2
    exit 1
fi
