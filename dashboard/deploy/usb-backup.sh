#!/bin/sh
# One-time setup of the daily USB-stick backup on a dedicated Raspberry Pi.
# Run as root.  Safe to re-run.
#
#   sudo sh usb-backup.sh                 (service user "fermenter", as set up by install.sh)
#   sudo SVC_USER=pi sh usb-backup.sh     (dashboard run as user "pi")
#
# The stick: FAT32 or exFAT, named FERMBACKUP.  This adds an /etc/fstab entry
# that lets the service user mount it at /mnt/fermbackup; the dashboard then
# mounts it once a day, writes the backup, prunes old ones and unmounts it.
set -eu

SVC_USER=${SVC_USER:-fermenter}
LABEL=FERMBACKUP
MNT=/mnt/fermbackup

if [ "$(id -u)" -ne 0 ]; then
    echo "run as root" >&2; exit 1
fi
if ! id -u "$SVC_USER" >/dev/null 2>&1; then
    echo "no user '$SVC_USER' - set SVC_USER to the user the dashboard runs as" >&2; exit 1
fi
U=$(id -u "$SVC_USER"); G=$(id -g "$SVC_USER")

echo "== mount point $MNT"
mkdir -p "$MNT"

echo "== /etc/fstab"
cp /etc/fstab /etc/fstab.before-fermbackup
grep -v "[[:space:]]$MNT[[:space:]]" /etc/fstab.before-fermbackup > /etc/fstab.new || true
echo "LABEL=$LABEL $MNT auto noauto,nofail,user,uid=$U,gid=$G,umask=077 0 0" >> /etc/fstab.new
mv /etc/fstab.new /etc/fstab
systemctl daemon-reload 2>/dev/null || true

if [ -e "/dev/disk/by-label/$LABEL" ]; then
    echo "== test: mount and unmount as $SVC_USER"
    if runuser -u "$SVC_USER" -- mount "$MNT" && runuser -u "$SVC_USER" -- touch "$MNT/.fermbackup-test" \
        && rm -f "$MNT/.fermbackup-test" && runuser -u "$SVC_USER" -- umount "$MNT"; then
        echo "== OK - the dashboard backs up to the stick once a day (System -> Backup)"
    else
        echo "== the stick did not mount: is it FAT32 or exFAT? (ext4 does not take the uid option)" >&2
        exit 1
    fi
else
    echo "== set up. No stick named $LABEL plugged in right now: plug it in and check System -> Backup."
fi
