#!/usr/bin/env bash
# BacklinkPilot PostgreSQL restore (Linux server / WSL).
# Usage: scripts/restore-db.sh <backup.dump> [target_db]
# Default target_db is backlinkpilot_restore (safe verification restore).
set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "Usage: $0 <backup.dump> [target_db]" >&2
  exit 2
fi
BACKUP_FILE="$1"
TARGET_DB="${2:-backlinkpilot_restore}"
if ! [[ "$TARGET_DB" =~ ^[a-z0-9_]+$ ]]; then
  echo "Invalid target database name (lowercase letters, digits, underscore only)" >&2
  exit 2
fi
if [ ! -f "$BACKUP_FILE" ]; then
  echo "Backup file not found: $BACKUP_FILE" >&2
  exit 2
fi
ABS_FILE="$(cd "$(dirname "$BACKUP_FILE")" && pwd)/$(basename "$BACKUP_FILE")"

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
if [ "$TARGET_DB" = "$DB" ] && [ "${ALLOW_OVERWRITE:-0}" != "1" ]; then
  echo "Refusing to overwrite production database '$DB'; set ALLOW_OVERWRITE=1 to confirm" >&2
  exit 3
fi

TS="$(date +%Y%m%d%H%M%S)"
TMP_NAME="bp_restore_$TS.dump"
docker compose cp "$ABS_FILE" "postgres:/tmp/$TMP_NAME"
docker compose exec -T postgres psql -U "$USER_NAME" -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS \"$TARGET_DB\" WITH (FORCE);"
docker compose exec -T postgres psql -U "$USER_NAME" -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE \"$TARGET_DB\";"
docker compose exec -T postgres pg_restore -U "$USER_NAME" -d "$TARGET_DB" --no-owner --no-privileges "/tmp/$TMP_NAME"
docker compose exec -T postgres sh -c "rm -f /tmp/$TMP_NAME"
docker compose exec -T postgres psql -U "$USER_NAME" -d "$TARGET_DB" -t -A -v ON_ERROR_STOP=1 -c "SELECT 'users=' || count(*) FROM users; SELECT 'audit_logs=' || count(*) FROM audit_logs; SELECT 'alembic_version=' || version_num FROM alembic_version;"
echo "RESTORE_OK target=$TARGET_DB file=$ABS_FILE"
