#!/usr/bin/env bash
# 创建 n8n 使用的独立 PostgreSQL 数据库和用户（只读 .env 配置，不修改业务数据库）
# 用法：在项目根目录执行  bash scripts/init-n8n-db.sh
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -f .env ]; then echo "未找到 .env，请先复制 .env.example 为 .env 并填写。"; exit 1; fi
read_env() {
  local key="$1" default="$2"
  local val
  val="$(grep -E "^${key}=" .env | tail -n 1 | cut -d= -f2- | tr -d '\r')"
  if [ -z "${val}" ]; then echo -n "$default"; else echo -n "$val"; fi
}
DB_NAME="$(read_env N8N_DB_NAME backlinkpilot_n8n)"
DB_USER="$(read_env N8N_DB_USER n8n)"
DB_PASS="$(read_env N8N_DB_PASSWORD '')"
PG_USER="$(read_env POSTGRES_USER backlinkpilot)"
if ! [[ "$DB_NAME" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || ! [[ "$DB_USER" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
  echo "N8N_DB_NAME / N8N_DB_USER 只能包含字母、数字、下划线。"; exit 1
fi
if [ -z "$DB_PASS" ] || [[ "$DB_PASS" == CHANGE_ME* ]]; then
  echo "请先在 .env 中把 N8N_DB_PASSWORD 改成强随机密码，再运行本脚本。"; exit 1
fi
SQL_PASS="${DB_PASS//\'/\'\'}"
echo "正在创建/更新 n8n 数据库用户: $DB_USER，数据库: $DB_NAME ..."
docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U "$PG_USER" -d postgres <<SQL
DO \$do\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '${DB_USER}') THEN
    CREATE ROLE "${DB_USER}" LOGIN PASSWORD '${SQL_PASS}';
  ELSE
    ALTER ROLE "${DB_USER}" WITH LOGIN PASSWORD '${SQL_PASS}';
  END IF;
END \$do\$;
SELECT 'CREATE DATABASE "${DB_NAME}" OWNER "${DB_USER}"' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${DB_NAME}')\gexec
GRANT ALL PRIVILEGES ON DATABASE "${DB_NAME}" TO "${DB_USER}";
SQL
echo "n8n 数据库初始化完成。现在可以执行: docker compose --profile n8n up -d n8n"