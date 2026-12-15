#!/usr/bin/env bash
# BacklinkPilot PostgreSQL backup (Linux server / WSL).
# Usage: scripts/backup-db.sh [--weekly]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

read_env() {
  local key="$1" default="${2:-}"
  local val
  val="$(grep -E "^${key}=" .env 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
  echo "${val:-$default}"
}

DB="$(read_env POSTGRES_DB backlinkpilot)"
USER_NAME="$(read_env POSTGRES_USER backlinkpilot)"
RAW_BACKUP_DIR="$(read_env BACKUP_DIR "")"
DAILY_KEEP="$(read_env BACKUP_DAILY_KEEP 7)"
WEEKLY_KEEP="$(read_env BACKUP_WEEKLY_KEEP 4)"
# Priority: explicit env BACKUP_DIR > .env BACKUP_DIR (Linux/server path or custom local path)
# On Windows Git Bash/MSYS a Linux /var path from .env is ignored for local dev.
if [ -n "${BACKUP_DIR:-}" ]; then
  OUT_DIR="$BACKUP_DIR"
elif [ -n "$RAW_BACKUP_DIR" ]; then
  case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*)
      if [[ "$RAW_BACKUP_DIR" == /var/* ]]; then OUT_DIR="$ROOT/data/backups"; else OUT_DIR="$RAW_BACKUP_DIR"; fi
      ;;
    *) OUT_DIR="$RAW_BACKUP_DIR" ;;
  esac
else
  OUT_DIR="$ROOT/data/backups"
fi
mkdir -p "$OUT_DIR/daily" "$OUT_DIR/config"

TS="$(date +%Y%m%d-%H%M%S)"
FILE_NAME="backlinkpilot-$TS.dump"
LOCAL_FILE="$OUT_DIR/daily/$FILE_NAME"
TMP_NAME="bp_backup_$TS.dump"

echo "Dumping database '$DB' ..."
docker compose exec -T postgres sh -c "pg_dump -U $USER_NAME -d $DB -Fc -f /tmp/$TMP_NAME"
docker compose cp "postgres:/tmp/$TMP_NAME" "$LOCAL_FILE"
docker compose exec -T postgres sh -c "pg_restore -l /tmp/$TMP_NAME > /dev/null && rm -f /tmp/$TMP_NAME"
echo "Backup OK: $LOCAL_FILE ($(wc -c < "$LOCAL_FILE") bytes)"

# Keep newest DAILY_KEEP daily backups
ls -1t "$OUT_DIR/daily"/backlinkpilot-*.dump 2>/dev/null | tail -n +$((DAILY_KEEP + 1)) | xargs -r rm -f

if [ "${1:-}" = "--weekly" ] || [ "$(date +%u)" = "7" ]; then
  mkdir -p "$OUT_DIR/weekly"
  cp -f "$LOCAL_FILE" "$OUT_DIR/weekly/$FILE_NAME"
  ls -1t "$OUT_DIR/weekly"/backlinkpilot-*.dump 2>/dev/null | tail -n +$((WEEKLY_KEEP + 1)) | xargs -r rm -f
  echo "Weekly copy stored: $OUT_DIR/weekly/$FILE_NAME"
fi

if [ -f .env ]; then
  cp -f .env "$OUT_DIR/config/.env.$TS"
  chmod 600 "$OUT_DIR/config/.env.$TS"
  echo "Env backup stored: $OUT_DIR/config/.env.$TS"
fi
echo "BACKUP_DONE $LOCAL_FILE"