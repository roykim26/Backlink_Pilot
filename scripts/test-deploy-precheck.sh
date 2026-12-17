#!/usr/bin/env bash
# Fail-closed precheck tests for scripts/deploy-prod.sh (P1-06).
# Runs only against temporary env files and fake docker/ss/curl shims; it never
# invokes the real docker daemon and never performs a real deployment.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

WORK="$(mktemp -d "$ROOT/.tmp-deploy-precheck-XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
BIN="$WORK/bin"
mkdir -p "$BIN"
FAKE_DOCKER_LOG="$WORK/docker.log"
: > "$FAKE_DOCKER_LOG"

cat > "$BIN/docker" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_DOCKER_LOG"
if [ "${1:-}" = "inspect" ]; then
  echo "healthy"
fi
exit 0
EOF
cat > "$BIN/ss" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
cat > "$BIN/curl" <<'EOF'
#!/usr/bin/env bash
echo "200"
EOF
chmod +x "$BIN/docker" "$BIN/ss" "$BIN/curl"
export FAKE_DOCKER_LOG

PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); echo "PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL: $1"; }

BASE_ENV="$WORK/base.env"
cat > "$BASE_ENV" <<'EOF'
APP_ENV=production
COOKIE_SECURE=true
BIND_ADDRESS=127.0.0.1
POSTGRES_PASSWORD=prod-db-password-0123456789abcdef
DATABASE_URL=postgresql+psycopg://backlinkpilot:prod-db-password-0123456789abcdef@postgres:5432/backlinkpilot
SECRET_KEY=0123456789abcdef0123456789abcdef0123456789abcdef
INTERNAL_API_TOKEN=fedcba9876543210fedcba9876543210fedcba9876543210
AUTO_SUBMIT_ENABLED=false
AUTO_REGISTER_ENABLED=false
AUTO_EMAIL_ENABLED=false
SEARCH_PROVIDER=none
AI_ENABLED=false
DEEPSEEK_SEARCH_ENABLED=false
BRAVE_SEARCH_ENABLED=false
N8N_ENABLED=false
N8N_IMAGE=n8nio/n8n@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
TRUSTED_PROXIES=172.28.0.10/32
WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60
IMAGE_TAG=1.0.0
EOF

# make_env <name> [override lines...] -> prints path; overrides replace base keys of the same name.
make_env() {
  local name="$1"; shift
  local file="$WORK/$name.env"
  cp "$BASE_ENV" "$file"
  local line key
  for line in "$@"; do
    key="${line%%=*}"
    grep -vE "^${key}=" "$file" > "$file.tmp" || true
    mv "$file.tmp" "$file"
    printf '%s\n' "$line" >> "$file"
  done
  printf '%s\n' "$file"
}

run_precheck() {
  local env_file="$1" out="$2"; shift 2
  : > "$FAKE_DOCKER_LOG"
  set +e
  ENV_FILE="$env_file" PATH="$BIN:$PATH" bash scripts/deploy-prod.sh "$@" > "$out" 2>&1
  local rc=$?
  set -e
  return $rc
}

assert_fail_before_docker() {
  local name="$1" env_file="$2" needle="$3"; shift 3
  local out="$WORK/$name.out"
  if run_precheck "$env_file" "$out" --confirm --no-build "$@"; then
    bad "$name: expected non-zero exit"
  elif ! grep -q "PRECHECK_FAILED" "$out"; then
    bad "$name: missing PRECHECK_FAILED"
  elif ! grep -q "$needle" "$out"; then
    bad "$name: output missing '$needle'"
  elif [ -s "$FAKE_DOCKER_LOG" ]; then
    bad "$name: docker was invoked: $(head -3 "$FAKE_DOCKER_LOG")"
  else
    ok "$name: blocked before any docker call"
  fi
}

# --- Positive control: --precheck-only with valid production env passes, no docker ---
if run_precheck "$BASE_ENV" "$WORK/positive-precheck.out" --precheck-only; then
  if grep -q "PRECHECK_OK" "$WORK/positive-precheck.out" && [ ! -s "$FAKE_DOCKER_LOG" ]; then
    ok "positive --precheck-only: exit 0, PRECHECK_OK, no docker calls"
  else
    bad "positive --precheck-only: missing PRECHECK_OK or docker was called"
  fi
else
  bad "positive --precheck-only: unexpected non-zero exit"
fi

# --- Negative controls: each invalid switch blocks before docker config/build/migration/start ---
assert_fail_before_docker "app-env" "$(make_env app_env 'APP_ENV=development')" "APP_ENV must be production"
assert_fail_before_docker "cookie-secure" "$(make_env cookie_secure 'COOKIE_SECURE=false')" "COOKIE_SECURE must be true"
assert_fail_before_docker "bind-address" "$(make_env bind_address 'BIND_ADDRESS=0.0.0.0')" "BIND_ADDRESS must be 127.0.0.1"
assert_fail_before_docker "auto-submit" "$(make_env auto_submit 'AUTO_SUBMIT_ENABLED=true')" "AUTO_SUBMIT_ENABLED"
# Explicit missing AUT0 key test (base with key removed).
MISSING_AUTO="$WORK/missing_auto.env"
grep -v '^AUTO_REGISTER_ENABLED=' "$BASE_ENV" > "$MISSING_AUTO"
assert_fail_before_docker "auto-register-missing" "$MISSING_AUTO" "AUTO_REGISTER_ENABLED is missing"
assert_fail_before_docker "auto-unknown" "$(make_env auto_unknown 'AUTO_PUBLISH_ENABLED=true')" "AUTO_PUBLISH_ENABLED"
assert_fail_before_docker "search-provider" "$(make_env search_provider 'SEARCH_PROVIDER=brave')" "SEARCH_PROVIDER must be none"
assert_fail_before_docker "ai-enabled" "$(make_env ai_enabled 'AI_ENABLED=true')" "AI_ENABLED must be false"
assert_fail_before_docker "deepseek-enabled" "$(make_env deepseek_enabled 'DEEPSEEK_SEARCH_ENABLED=true')" "DEEPSEEK_SEARCH_ENABLED must be false"
assert_fail_before_docker "brave-enabled" "$(make_env brave_enabled 'BRAVE_SEARCH_ENABLED=true')" "BRAVE_SEARCH_ENABLED must be false"
assert_fail_before_docker "n8n-enabled" "$(make_env n8n_enabled 'N8N_ENABLED=true')" "N8N_ENABLED must be false"
assert_fail_before_docker "n8n-latest" "$(make_env n8n_latest 'N8N_ENABLED=true' 'N8N_IMAGE=n8nio/n8n:latest')" "N8N_IMAGE pinned" --allow-n8n
assert_fail_before_docker "trusted-empty" "$(make_env trusted_empty 'TRUSTED_PROXIES=')" "TRUSTED_PROXIES is required"
assert_fail_before_docker "trusted-all-v4" "$(make_env trusted_all_v4 'TRUSTED_PROXIES=0.0.0.0/0')" "trust-all is forbidden"
assert_fail_before_docker "trusted-all-v6" "$(make_env trusted_all_v6 'TRUSTED_PROXIES=::/0')" "trust-all is forbidden"
assert_fail_before_docker "trusted-invalid" "$(make_env trusted_invalid 'TRUSTED_PROXIES=not-an-ip')" "not a valid IP address or CIDR"
assert_fail_before_docker "scheduler-interval-missing" "$(make_env scheduler_missing 'WORKFLOW_SCHEDULER_INTERVAL_SECONDS=')" "WORKFLOW_SCHEDULER_INTERVAL_SECONDS must be explicitly set to 60"
assert_fail_before_docker "scheduler-interval-legacy-3600" "$(make_env scheduler_legacy 'WORKFLOW_SCHEDULER_INTERVAL_SECONDS=' 'LINK_SCHEDULER_INTERVAL_SECONDS=3600')" "WORKFLOW_SCHEDULER_INTERVAL_SECONDS must be explicitly set to 60"
assert_fail_before_docker "scheduler-interval-wrong" "$(make_env scheduler_wrong 'WORKFLOW_SCHEDULER_INTERVAL_SECONDS=3600')" "WORKFLOW_SCHEDULER_INTERVAL_SECONDS must be explicitly set to 60"

# --- Aggregate: all problems reported in one run, still no docker ---
AGG="$WORK/aggregate.env"
cp "$BASE_ENV" "$AGG"
sed -i 's/^APP_ENV=.*/APP_ENV=staging/; s/^COOKIE_SECURE=.*/COOKIE_SECURE=false/; s/^BIND_ADDRESS=.*/BIND_ADDRESS=0.0.0.0/; s/^AI_ENABLED=.*/AI_ENABLED=true/; s/^TRUSTED_PROXIES=.*/TRUSTED_PROXIES=0.0.0.0\/0/' "$AGG"
if run_precheck "$AGG" "$WORK/aggregate.out" --confirm --no-build; then
  bad "aggregate: expected non-zero exit"
else
  missing=""
  for needle in "APP_ENV must be production" "COOKIE_SECURE must be true" "BIND_ADDRESS must be 127.0.0.1" "AI_ENABLED must be false" "trust-all is forbidden"; do
    grep -q "$needle" "$WORK/aggregate.out" || missing="$missing [$needle]"
  done
  if [ -n "$missing" ]; then
    bad "aggregate: missing reports:$missing"
  elif [ -s "$FAKE_DOCKER_LOG" ]; then
    bad "aggregate: docker was invoked"
  else
    ok "aggregate: every invalid item reported, no docker calls"
  fi
fi

# --- Positive control: valid production env passes precheck and reaches the fake docker deploy path ---
if run_precheck "$BASE_ENV" "$WORK/positive-deploy.out" --confirm --no-build --skip-backup; then
  if grep -q "PRECHECK_OK" "$WORK/positive-deploy.out" \
    && grep -q "DEPLOY_OK" "$WORK/positive-deploy.out" \
    && grep -q "^compose config" "$FAKE_DOCKER_LOG" \
    && grep -q "alembic upgrade head" "$FAKE_DOCKER_LOG" \
    && grep -q "^compose up -d api worker web" "$FAKE_DOCKER_LOG"; then
    ok "positive full deploy (fake docker): valid env passes precheck and proceeds"
  else
    bad "positive full deploy: expected PRECHECK_OK/DEPLOY_OK and docker compose calls"
  fi
else
  bad "positive full deploy: unexpected non-zero exit"
fi

echo "RESULT: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
