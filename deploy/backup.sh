#!/usr/bin/env bash
# Nightly encrypted backup with restic. Configure once in /etc/finance-backup.env:
#   RESTIC_REPOSITORY=...        (offsite, e.g. b2:bucket:finance or an SFTP host)
#   RESTIC_PASSWORD_FILE=/root/.finance-restic-pass
#   LOCAL_REPOSITORY=/mnt/usb/finance-restic   (optional second copy)
set -euo pipefail
set -a  # restic reads its password and storage keys from the environment
source /etc/finance-backup.env
set +a
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
MNT=${MNT:-/srv/finance}

mountpoint -q "$MNT" || { echo "Encrypted volume is locked; skipping backup."; exit 1; }
docker compose -f "$APP_DIR/docker-compose.yml" exec -T app python -m app.cli backup /data/backup/finance.db

for repo in "$RESTIC_REPOSITORY" ${LOCAL_REPOSITORY:-}; do
  RESTIC_REPOSITORY="$repo" restic backup --tag finance "$MNT/data/backup/finance.db"
  RESTIC_REPOSITORY="$repo" restic forget --tag finance --keep-daily 30 --keep-monthly 24 --prune
done
