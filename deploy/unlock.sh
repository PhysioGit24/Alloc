#!/usr/bin/env bash
# Unlocks and mounts the encrypted volume after a reboot, then starts the app.
set -euo pipefail
IMG=${IMG:-/var/lib/finance-volume.img}
NAME=finance-data
MNT=${MNT:-/srv/finance}
[[ $EUID -eq 0 ]] || { echo "Run with sudo."; exit 1; }
[[ -e /dev/mapper/$NAME ]] || cryptsetup open "$IMG" "$NAME"
mountpoint -q "$MNT" || mount "/dev/mapper/$NAME" "$MNT"
cd "$(dirname "$0")/.." && docker compose up -d
echo "Unlocked and running."
