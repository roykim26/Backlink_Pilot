#!/usr/bin/env bash
# BacklinkPilot V1.0 rollback script (Linux server).
# Only stops/starts BacklinkPilot api/worker/web containers.
# Never touches ShikakuCheck, Caddy, postgres data, or backups.
#
# Usage: bash scripts/rollback.sh --confirm --reason "why rolling back" [--tag rollback-last]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
CONFIRM=0
REASON=""
TAG="rollback-last"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --confirm) CONFIRM=1; shift ;;
    --reason) REASON="${2:-}"; shift 2 ;;
    --tag) TAG="${2:-}"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
if [ "$CONFIRM" != "1" ]; then echo "Refusing to roll back without --confirm." >&2; exit 2; fi
if [ -z "$REASON" ]; then echo "--reason is required" >&2; exit 2; fi
case "$TAG" in *[!A-Za-z0-9_.-]*) echo "Invalid image tag" >&2; exit 2 ;; esac

TS="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$ROOT/logs"
LOG="$ROOT/logs/rollback-$TS.log"
exec > >(tee -a "$LOG") 2>&1
log() { echo "[$(date +%H:%M:%S)] $*"; }

log "Rollback started at $(date -Is); reason: $REASON; target image tag: $TAG"
for svc in api worker web; do
  docker image inspect "backlinkpilot-$svc:$TAG" >/dev/null 2>&1 || { log "Rollback image backlinkpilot-$svc:$TAG not found; aborting without stopping services."; exit 1; }
done

log "Stopping BacklinkPilot api/worker/web only ..."
docker compose stop api worker web || { log "ROLLBACK_FAILED: stop failed"; exit 1; }

log "Starting previous image tag $TAG ..."
IMAGE_TAG="$TAG" docker compose up -d --no-build api worker web || { log "ROLLBACK_FAILED: start failed"; exit 1; }

for i in $(seq 1 40); do
  ok=1
  for c in backlinkpilot-api backlinkpilot-worker backlinkpilot-web; do
    st="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$c" 2>/dev/null || true)"
    [ "$st" = "healthy" ] || ok=0
  done
  [ "$ok" = "1" ] && break
  sleep 3
done
for c in backlinkpilot-api backlinkpilot-worker backlinkpilot-web; do
  st="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$c" 2>/dev/null || true)"
  log "container $c: $st"
  [ "$st" = "healthy" ] || { log "ROLLBACK_FAILED: $c not healthy"; exit 1; }
done
code_api="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8101/api/v1/health/ready || true)"
log "API /api/v1/health/ready -> $code_api"
[ "$code_api" = "200" ] || { log "ROLLBACK_FAILED: API health check failed"; exit 1; }

log "ROLLBACK_OK tag=$TAG reason=$REASON time=$(date -Is)"
log "NOTE: database schema/data was NOT rolled back. If the new release ran incompatible migrations, either run the tested alembic downgrade or restore the pre-deploy backup (see docs/BACKUP_RESTORE.md). Backups were not deleted."
