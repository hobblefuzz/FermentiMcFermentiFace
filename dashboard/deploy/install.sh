#!/bin/sh
# Install or update the fermenter dashboard on a plain Debian host
# (e.g. a Proxmox LXC container).  Run as root.  Safe to re-run: a second run
# fetches the code, refreshes the venv and restarts the service — so it
# doubles as the update command.
#
#   sh install.sh                          the latest release
#   sh install.sh --version v0.9.0-beta.2  this release, also on later runs
#   sh install.sh --main                   the current state of development, also on later runs
#   sh install.sh --release                back to the latest release
#
# The choice is kept in the git config of the copy (fmcff.channel). A copy
# installed before there were releases stays on main until it is changed.
# Going back to an older release: the dashboard opens a database that is newer
# than itself for reading only; restore a backup of that time.
#
# Overridable via environment: REPO_URL, DIR, SVC_USER.
set -eu

main() {
REPO_URL=${REPO_URL:-https://github.com/hobblefuzz/FermentiMcFermentiFace.git}
DIR=${DIR:-/opt/FermentiMcFermentiFace}
SVC_USER=${SVC_USER:-fermenter}
APP="$DIR/dashboard"
WANT=""

while [ $# -gt 0 ]; do
    case "$1" in
        --main)    WANT=main ;;
        --release) WANT=release ;;
        --version) shift; WANT=${1:-}
                   case "$WANT" in v[0-9]*) ;; *) echo "--version needs a release, e.g. v0.9.0-beta.2" >&2; exit 2 ;; esac ;;
        *) echo "unknown option $1 (--main, --release, --version v…)" >&2; exit 2 ;;
    esac
    shift
done

if [ "$(id -u)" -ne 0 ]; then
    echo "run as root" >&2; exit 1
fi

if [ -z "${FMCFF_FETCHED:-}" ]; then
echo "== packages"
apt-get update -q
apt-get install -y -q git python3-venv sqlite3 ca-certificates

echo "== service user '$SVC_USER'"
# A plain system user without sudo rights: the dashboard's power buttons then
# can't shut the container down (they are meant for a dedicated Pi).
id -u "$SVC_USER" >/dev/null 2>&1 || \
    useradd --system --create-home --shell /usr/sbin/nologin "$SVC_USER"

echo "== code in $DIR"
as_user() { runuser -u "$SVC_USER" -- git -C "$DIR" "$@"; }
if [ ! -d "$DIR/.git" ]; then
    git clone -q "$REPO_URL" "$DIR"
    chown -R "$SVC_USER": "$DIR"
    WANT=${WANT:-release}
fi
as_user fetch -q --tags origin
CHANNEL=${WANT:-$(as_user config --get fmcff.channel || true)}
CHANNEL=${CHANNEL:-main}
case "$CHANNEL" in
    main)    TAG="" ;;
    release) TAGS=$(as_user -c versionsort.suffix=- tag -l 'v[0-9]*' --sort=-v:refname)
             TAG=$(echo "$TAGS" | grep -v -e - | head -n 1)      # a beta only as long as there is nothing else
             TAG=${TAG:-$(echo "$TAGS" | head -n 1)}
             [ -n "$TAG" ] || echo "   no release yet: the current state of development" ;;
    *)       TAG=$CHANNEL
             as_user rev-parse -q --verify "refs/tags/$TAG" >/dev/null || { echo "there is no release $TAG" >&2; exit 1; } ;;
esac
if [ -n "$TAG" ]; then
    as_user checkout -q --detach "$TAG"
else
    as_user checkout -q main
    as_user merge -q --ff-only origin/main
fi
as_user config fmcff.channel "$CHANNEL"
echo "   $CHANNEL: $(as_user log -1 --format='%h %s')"
# the steps from here on: those of the version just fetched
FMCFF_FETCHED=1 REPO_URL="$REPO_URL" DIR="$DIR" SVC_USER="$SVC_USER" exec sh "$APP/deploy/install.sh"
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
}

main "$@"
