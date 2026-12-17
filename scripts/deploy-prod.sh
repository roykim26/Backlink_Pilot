#!/usr/bin/env bash
# BacklinkPilot V1.0 production deployment script (Linux server).
# IMPORTANT: only touches the independent compose project "backlinkpilot".
# It never modifies ShikakuCheck, Caddy, firewall, DNS, or existing services.
#
# Usage (on the server, from project root):
#   bash scripts/deploy-prod.sh --confirm [--no-build] [--skip-backup] [--allow-n8n]
#   bash scripts/deploy-prod.sh --precheck-only [--allow-n8n]
#   ENV_FILE=/path/to/env bash scripts/deploy-prod.sh --precheck-only   # for tests / dry validation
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
PRECHECK_ONLY=0
ALLOW_N8N=0
for arg in "$@"; do
  case "$arg" in
    --confirm) CONFIRM=1 ;;
    --no-build) NO_BUILD=1 ;;
    --skip-backup) SKIP_BACKUP=1 ;;
    --precheck-only) PRECHECK_ONLY=1 ;;
    --allow-n8n) ALLOW_N8N=1 ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done
if [ "$CONFIRM" != "1" ] && [ "$PRECHECK_ONLY" != "1" ]; then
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
ENV_FILE="${ENV_FILE:-$ROOT/.env}"
if [ ! -f "$ENV_FILE" ]; then fail ".env not found (ENV_FILE=$ENV_FILE)"; fi

read_env() {
  local key="$1" default="${2:-}"
  local val
  val="$(grep -E "^${key}=" "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
  echo "${val:-$default}"
}

PRECHECK_ERRORS=()
precheck_err() { PRECHECK_ERRORS+=("$1"); }

valid_ipv4() {
  local ip="$1" octet
  [[ "$ip" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
  for octet in "${BASH_REMATCH[@]:1}"; do
    if ! (( 10#$octet <= 255 )); then return 1; fi
  done
  return 0
}

valid_ipv6() {
  local ip="$1" tmp removed count=0 part
  [[ "$ip" == *:* ]] || return 1
  [[ "$ip" =~ ^[0-9A-Fa-f:]+$ ]] || return 1
  [[ "$ip" == *:::* ]] && return 1
  if [[ "$ip" == :* && "$ip" != ::* ]]; then return 1; fi
  if [[ "$ip" == *: && "$ip" != *:: ]]; then return 1; fi
  tmp="${ip//::/}"
  removed=$(( (${#ip} - ${#tmp}) / 2 ))
  if [ "$removed" -gt 1 ]; then return 1; fi
  local IFS=':'
  for part in $ip; do
    [ -z "$part" ] && continue
    [[ "$part" =~ ^[0-9A-Fa-f]{1,4}$ ]] || return 1
    count=$((count + 1))
  done
  if [ "$removed" -eq 1 ]; then
    [ "$count" -lt 8 ] || return 1
  else
    [ "$count" -eq 8 ] || return 1
  fi
  return 0
}

validate_trusted_network() {
  local entry="$1" addr prefix
  addr="$entry"
  prefix=""
  if [[ "$entry" == */* ]]; then
    addr="${entry%%/*}"
    prefix="${entry#*/}"
    [[ "$prefix" =~ ^[0-9]{1,3}$ ]] || { precheck_err "TRUSTED_PROXIES entry '$entry' has an invalid prefix length"; return 1; }
  fi
  if valid_ipv4 "$addr"; then
    if [ -n "$prefix" ]; then
      if ! (( 10#$prefix >= 1 && 10#$prefix <= 32 )); then
        precheck_err "TRUSTED_PROXIES entry '$entry' is not allowed: IPv4 prefix must be 1..32 (0.0.0.0/0 trust-all is forbidden)"
        return 1
      fi
    fi
    return 0
  fi
  if valid_ipv6 "$addr"; then
    if [ -n "$prefix" ]; then
      if ! (( 10#$prefix >= 1 && 10#$prefix <= 128 )); then
        precheck_err "TRUSTED_PROXIES entry '$entry' is not allowed: IPv6 prefix must be 1..128 (::/0 trust-all is forbidden)"
        return 1
      fi
    fi
    return 0
  fi
  precheck_err "TRUSTED_PROXIES entry '$entry' is not a valid IP address or CIDR"
  return 1
}

log "Step 1/9: checking environment variables ..."
DB_PASSWORD="$(read_env POSTGRES_PASSWORD "")"
DATABASE_URL="$(read_env DATABASE_URL "")"
SECRET_KEY="$(read_env SECRET_KEY "")"
INTERNAL_TOKEN="$(read_env INTERNAL_API_TOKEN "")"
APP_ENV="$(read_env APP_ENV "")"
COOKIE_SECURE="$(read_env COOKIE_SECURE "")"
BIND_ADDRESS="$(read_env BIND_ADDRESS "")"
for pair in "POSTGRES_PASSWORD:$DB_PASSWORD" "DATABASE_URL:$DATABASE_URL" "SECRET_KEY:$SECRET_KEY" "INTERNAL_API_TOKEN:$INTERNAL_TOKEN"; do
  name="${pair%%:*}"; value="${pair#*:}"
  if [ -z "$value" ] || [[ "$value" == *CHANGE_ME* ]]; then precheck_err "$name is missing or still contains CHANGE_ME"; fi
done
if [ "${#SECRET_KEY}" -lt 32 ]; then precheck_err "SECRET_KEY must be at least 32 characters"; fi
if [ "${#INTERNAL_TOKEN}" -lt 32 ]; then precheck_err "INTERNAL_API_TOKEN must be at least 32 characters"; fi

if [ "$APP_ENV" != "production" ]; then precheck_err "APP_ENV must be production in production deployment (got '${APP_ENV:-<unset>}')"; fi
if [ "$COOKIE_SECURE" != "true" ]; then precheck_err "COOKIE_SECURE must be true in production deployment (got '${COOKIE_SECURE:-<unset>}')"; fi
if [ "$BIND_ADDRESS" != "127.0.0.1" ]; then precheck_err "BIND_ADDRESS must be 127.0.0.1 in production deployment (got '${BIND_ADDRESS:-<unset>}')"; fi

# All AUTO_* switches: the known mandatory switches must be explicitly present and false,
# and any other AUTO_*-prefixed switch present in the env file must also be false.
for sw in AUTO_SUBMIT_ENABLED AUTO_REGISTER_ENABLED AUTO_EMAIL_ENABLED; do
  if ! grep -qE "^[[:space:]]*(export[[:space:]]+)?${sw}=" "$ENV_FILE"; then
    precheck_err "$sw is missing; it must be explicitly set to false in production"
  fi
done
while IFS= read -r line; do
  sw_key="${line%%=*}"
  sw_val="${line#*=}"
  sw_val="${sw_val%$'\r'}"
  if [ "$sw_val" != "false" ]; then
    precheck_err "$sw_key=$sw_val is forbidden by project policy (must be false)"
  fi
done < <(grep -E '^[[:space:]]*(export[[:space:]]+)?AUTO_[A-Za-z0-9_]+=' "$ENV_FILE" 2>/dev/null | sed -E 's/^[[:space:]]*(export[[:space:]]+)?//' | tr -d '\r' || true)

# Paid search / AI switches must be explicitly closed in production.
SEARCH_PROVIDER="$(read_env SEARCH_PROVIDER "")"
if [ "$SEARCH_PROVIDER" != "none" ]; then
  precheck_err "SEARCH_PROVIDER must be none in production deployment (paid search disabled; got '${SEARCH_PROVIDER:-<unset>}')"
fi
for pair in "AI_ENABLED:false" "DEEPSEEK_SEARCH_ENABLED:false" "BRAVE_SEARCH_ENABLED:false"; do
  key="${pair%%:*}"; want="${pair#*:}"
  v="$(read_env "$key" "")"
  if [ "$v" != "$want" ]; then
    precheck_err "$key must be false in production deployment (paid AI/search disabled; got '${v:-<unset>}')"
  fi
done

N8N_ENABLED="$(read_env N8N_ENABLED false)"
if [ "$N8N_ENABLED" != "false" ]; then
  if [ "$ALLOW_N8N" != "1" ]; then
    precheck_err "N8N_ENABLED must be false in production deployment unless --allow-n8n is explicitly passed (got '$N8N_ENABLED')"
  elif [ "$N8N_ENABLED" != "true" ]; then
    precheck_err "N8N_ENABLED must be false or true (got '$N8N_ENABLED')"
  else
    n8n_image="$(read_env N8N_IMAGE "")"
    n8n_ref="${n8n_image##*/}"
    if [ -z "$n8n_image" ] || [[ "$n8n_image" == *:latest* ]] || { [[ "$n8n_image" != *@sha256:* ]] && [[ "$n8n_ref" != *:* ]]; }; then
      precheck_err "N8N_ENABLED=true requires N8N_IMAGE pinned to an explicit version or sha256 digest (latest/unpinned is forbidden); got '$n8n_image'"
    fi
  fi
fi

TRUSTED_PROXIES="$(read_env TRUSTED_PROXIES "")"
if [ -z "$TRUSTED_PROXIES" ]; then
  precheck_err "TRUSTED_PROXIES is required in production (set the Web container IP/CIDR on backlinkpilot_net; empty and trust-all are forbidden)"
else
  IFS=',' read -ra proxy_entries <<< "$TRUSTED_PROXIES"
  for raw_entry in "${proxy_entries[@]}"; do
    entry="$(printf '%s' "$raw_entry" | tr -d '[:space:]')"
    if [ -z "$entry" ]; then
      precheck_err "TRUSTED_PROXIES contains an empty entry"
      continue
    fi
    validate_trusted_network "$entry" || true
  done
fi

IMAGE_TAG="$(read_env IMAGE_TAG 1.0.0)"
case "$IMAGE_TAG" in ""|*[!A-Za-z0-9_.-]*) precheck_err "IMAGE_TAG is empty or contains invalid characters: $IMAGE_TAG" ;; esac

WORKFLOW_SCHEDULER_INTERVAL_SECONDS="$(read_env WORKFLOW_SCHEDULER_INTERVAL_SECONDS "")"
if [ "$WORKFLOW_SCHEDULER_INTERVAL_SECONDS" != "60" ]; then
  precheck_err "WORKFLOW_SCHEDULER_INTERVAL_SECONDS must be explicitly set to 60 in production (got '$WORKFLOW_SCHEDULER_INTERVAL_SECONDS'); legacy LINK_SCHEDULER_INTERVAL_SECONDS fallback (3600) delays schedules"
fi

if [ "${#PRECHECK_ERRORS[@]}" -gt 0 ]; then
  for msg in "${PRECHECK_ERRORS[@]}"; do
    log "PRECHECK_FAIL: $msg"
  done
  log "PRECHECK_FAILED: ${#PRECHECK_ERRORS[@]} production configuration issue(s); deployment aborted before docker config/build/migration/start. Report: $REPORT"
  exit 1
fi
log "PRECHECK_OK: production configuration passed fail-closed prechecks."
if [ "$PRECHECK_ONLY" = "1" ]; then
  log "PRECHECK_ONLY: skipping docker config/build/migration/start."
  exit 0
fi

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
