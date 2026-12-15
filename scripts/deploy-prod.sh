#!/usr/bin/env bash
# BacklinkPilot V1.0 production deployment script (Linux server).
# IMPORTANT: only touches the independent compose project "backlinkpilot".
# It never modifies ShikakuCheck, Caddy, firewall, DNS, or existing services.
#
# Usage (on the server, from project root):
#   bash scripts/deploy-prod.sh --confirm [--no-build] [--skip-backup]
#
# Preconditions:
#   - .env prepared with production values (APP_ENV=production, COOKIE_SECURE=true, strong secrets)
#   - Docker Engine + Compose v2 available
#   - Ports 8100/8101 (and 8102 if n8n profile enabled) free or owned by existing backlinkpilot containers
#   - Images loaded or built locally; with --no-build images must already exist locally
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
CONFIRM=0
NO_BUILD=0
SKIP_BACKUP=0
for arg in "$@"; do
  case "$arg" in
    --confirm) CONFIRM=1 ;;
    --no-build) NO_BUILD=1 ;;
    --skip-backup) SKIP_BACKUP=1 ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done
if [ "$CONFIRM" != "1" ]; then
  echo "Refusing to deploy without --confirm." >&2
  echo "This script will build/start BacklinkPilot containers and run database migrations." >&2
  exit 2
fi

TS="$(date +%Y%m%d-%H%M%S)"
LOG_DIR="$ROOT/logs"
mkdir -p "$LOG_DIR"
REPORT="$LOG_DIR/deploy-$TS.log"
: > "$REPORT"
exec > >(tee -a "$REPORT") 2>&1
log() { echo "[$(date +%H:%M:%S)] $*"; }
fail() { log "DEPLOY_FAILED: $*"; log "Report: $REPORT"; log "Rollback: bash scripts/rollback.sh --confirm --reason '<reason>'"; exit 1; }

log "BacklinkPilot deploy started at $(date -Is)"
if [ ! -f .env ]; then fail ".env not found in $ROOT"; fi

read_env() {
  local key="$1" default="${2:-}"
  local val
  val="$(grep -E "^${key}=" .env 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
  echo "${val:-$default}"
}

log "Step 1/9: checking environment variables ..."
DB_PASSWORD="$(read_env POSTGRES_PASSWORD "")"
DATABASE_URL="$(read_env DATABASE_URL "")"
SECRET_KEY="$(read_env SECRET_KEY "")"
INTERNAL_TOKEN="$(read_env INTERNAL_API_TOKEN "")"
APP_ENV="$(read_env APP_ENV development)"
COOKIE_SECURE="$(read_env COOKIE_SECURE false)"
for pair in "POSTGRES_PASSWORD:$DB_PASSWORD" "DATABASE_URL:$DATABASE_URL" "SECRET_KEY:$SECRET_KEY" "INTERNAL_API_TOKEN:$INTERNAL_TOKEN"; do
  name="${pair%%:*}"; value="${pair#*:}"
  if [ -z "$value" ] || [[ "$value" == *CHANGE_ME* ]]; then fail "$name is missing or still contains CHANGE_ME"; fi
done
if [ "${#SECRET_KEY}" -lt 32 ]; then fail "SECRET_KEY must be at least 32 characters"; fi
if [ "${#INTERNAL_TOKEN}" -lt 32 ]; then fail "INTERNAL_API_TOKEN must be at least 32 characters"; fi
if [ "$APP_ENV" != "production" ]; then log "WARNING: APP_ENV=$APP_ENV (production should be production)"; fi
if [ "$COOKIE_SECURE" != "true" ]; then log "WARNING: COOKIE_SECURE=$COOKIE_SECURE (must be true behind HTTPS)"; fi
for sw in AUTO_SUBMIT_ENABLED AUTO_REGISTER_ENABLED AUTO_EMAIL_ENABLED; do
  v="$(read_env $sw false)"
  if [ "$v" = "true" ]; then fail "$sw=true is forbidden by project policy"; fi
done
N8N_ENABLED="$(read_env N8N_ENABLED false)"
IMAGE_TAG="$(read_env IMAGE_TAG 1.0.0)"
case "$IMAGE_TAG" in ""|*[!A-Za-z0-9_.-]*) fail "IMAGE_TAG is empty or contains invalid characters: $IMAGE_TAG" ;; esac
docker compose config -q || fail "docker compose config validation failed"
log "Environment OK."

log "Step 2/9: checking ports ..."
port_owned_by_backlinkpilot() {
  local port="$1"
  docker ps --format '{{.Names}} {{.Ports}}' 2>/dev/null | grep -Eq "^backlinkpilot-[a-z0-9_-]+ .*:$port->"
}
for port in 8100 8101; do
  if ss -ltn "sport = :$port" 2>/dev/null | grep -q LISTEN; then
    if port_owned_by_backlinkpilot "$port"; then
      log "Port $port is already used by a running BacklinkPilot container; continuing (re-deploy)."
    else
      fail "Port $port is in use by another process. Resolve before deploying."
    fi
  fi
done
if [ "$N8N_ENABLED" = "true" ] && ss -ltn "sport = :8102" 2>/dev/null | grep -q LISTEN; then
  docker ps --format '{{.Names}} {{.Ports}}' 2>/dev/null | grep -Eq '^backlinkpilot-n8n .*:8102->' || fail "Port 8102 is in use by another process."
fi
log "Ports OK."

log "Step 3/9: tagging current images for rollback ..."
for svc in api worker web; do
  if docker image inspect "backlinkpilot-$svc:$IMAGE_TAG" >/dev/null 2>&1; then
    docker image tag "backlinkpilot-$svc:$IMAGE_TAG" "backlinkpilot-$svc:rollback-last"
    log "Tagged backlinkpilot-$svc:$IMAGE_TAG as rollback-last"
  else
    log "No existing backlinkpilot-$svc:$IMAGE_TAG image (first deploy or version changed)."
  fi
done

if [ "$SKIP_BACKUP" != "1" ]; then
  if docker ps --format '{{.Names}}' | grep -q '^backlinkpilot-postgres$'; then
    log "Step 4/9: backing up database before migration ..."
    bash scripts/backup-db.sh || fail "pre-deploy database backup failed"
  else
    log "Step 4/9: no existing backlinkpilot postgres container; skipping pre-migration backup."
  fi
else
  log "Step 4/9: --skip-backup specified."
fi

if [ "$NO_BUILD" = "1" ]; then
  log "Step 5/9: using prebuilt images (--no-build) ..."
  for svc in api worker web; do
    docker image inspect "backlinkpilot-$svc:$IMAGE_TAG" >/dev/null 2>&1 || fail "Image backlinkpilot-$svc:$IMAGE_TAG not found; load images first or omit --no-build"
  done
else
  log "Step 5/9: building images ..."
  docker compose build api worker web || fail "image build failed"
fi

log "Step 6/9: starting postgres and waiting for healthy ..."
docker compose up -d postgres || fail "failed to start postgres"
for i in $(seq 1 40); do
  st="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' backlinkpilot-postgres 2>/dev/null || true)"
  [ "$st" = "healthy" ] && break
  sleep 3
done
[ "$st" = "healthy" ] || fail "postgres did not become healthy (state=$st)"

log "Step 7/9: running database migrations (alembic upgrade head) ..."
docker compose run --rm api alembic upgrade head || fail "alembic upgrade head failed; restore from backup if needed"

log "Step 8/9: starting api/worker/web ..."
if [ "$N8N_ENABLED" = "true" ]; then
  docker compose --profile n8n up -d api worker web n8n || fail "failed to start services"
else
  docker compose up -d api worker web || fail "failed to start services"
fi

log "Step 9/9: waiting for healthy containers and endpoint checks ..."
for i in $(seq 1 60); do
  all_ok=1
  for c in backlinkpilot-api backlinkpilot-worker backlinkpilot-web; do
    st="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$c" 2>/dev/null || true)"
    [ "$st" = "healthy" ] || all_ok=0
  done
  [ "$all_ok" = "1" ] && break
  sleep 3
done
for c in backlinkpilot-api backlinkpilot-worker backlinkpilot-web; do
  st="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$c" 2>/dev/null || true)"
  log "container $c: $st"
  [ "$st" = "healthy" ] || fail "container $c not healthy (state=$st)"
done

code_api="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8101/api/v1/health/ready || true)"
log "API /api/v1/health/ready -> $code_api"
[ "$code_api" = "200" ] || fail "API health check failed (HTTP $code_api)"
code_web="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8100/login || true)"
log "Web /login -> $code_web"
[ "$code_web" = "200" ] || fail "Web login page check failed (HTTP $code_web)"

if [ "$N8N_ENABLED" = "true" ]; then
  code_n8n="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8102/healthz || true)"
  log "n8n /healthz -> $code_n8n"
  [ "$code_n8n" = "200" ] || fail "n8n health check failed (HTTP $code_n8n)"
  log "NOTE: n8n owner account must be created on first access through a protected tunnel; see docs/RUNBOOK.md."
else
  log "n8n profile is disabled (N8N_ENABLED=$N8N_ENABLED); skipped n8n check."
fi

log "DEPLOY_OK report=$REPORT"
log "Next: verify via https://backlink.shikakucheck.com/login after Caddy/DNS is configured."
