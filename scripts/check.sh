#!/usr/bin/env bash
# 跨平台全量自动化检查（GitHub Actions 与本地 Git hooks 共用）。
# 用法：bash scripts/check.sh [--fast]
#   --fast：跳过 Next.js 生产构建，其余检查与全量一致（用于 pre-commit）；
#   pre-push 与 CI 使用默认全量模式（含 pnpm build）。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

FAST=0
for arg in "$@"; do
  case "$arg" in
    --fast) FAST=1 ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done

section() { printf '\n==> %s\n' "$1"; }

pick_python() {
  local candidate
  for candidate in \
    "$ROOT/apps/api/.venv/Scripts/python.exe" \
    "$ROOT/apps/api/.venv/bin/python" \
    "$ROOT/apps/api/.venv/bin/python3"; do
    if [ -x "$candidate" ]; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  if command -v python3 >/dev/null 2>&1; then
    printf 'python3'
    return 0
  fi
  if command -v python >/dev/null 2>&1; then
    printf 'python'
    return 0
  fi
  echo "找不到 Python 解释器；请设置 API_PYTHON 或安装 Python 3.13" >&2
  return 1
}

pick_worker_python() {
  local candidate
  for candidate in \
    "$ROOT/workers/backlink_worker/.venv/Scripts/python.exe" \
    "$ROOT/workers/backlink_worker/.venv/bin/python" \
    "$ROOT/workers/backlink_worker/.venv/bin/python3"; do
    if [ -x "$candidate" ]; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  printf '%s' "$PY"
}

if [ -n "${API_PYTHON:-}" ]; then
  PY="$API_PYTHON"
else
  PY="$(pick_python)"
fi
if [ -n "${WORKER_PYTHON:-}" ]; then
  WORKER_PY="$WORKER_PYTHON"
else
  WORKER_PY="$(pick_worker_python)"
fi
export PYTHONUTF8=1

section "镜像固定检查"
"$PY" scripts/check_image_pins.py

section "文档链接检查"
"$PY" scripts/check_doc_links.py

section "后端测试 (pytest)"
(cd apps/api && PYTHONPATH=. "$PY" -m pytest -q)

section "Worker 单元测试 (unittest)"
(cd workers/backlink_worker && "$WORKER_PY" -m unittest discover -s tests -v)

section "前端类型检查 + 单测 + 构建"
if ! command -v pnpm >/dev/null 2>&1; then
  echo "找不到 pnpm；请安装 Node 24 并执行 corepack enable" >&2
  exit 1
fi
(
  cd apps/web
  pnpm typecheck
  pnpm exec vitest run --pool=threads
  if [ "$FAST" = "1" ]; then
    echo "(fast 模式：跳过 pnpm build)"
  else
    pnpm build
  fi
)

section "部署预检负控 (bash)"
bash scripts/test-deploy-precheck.sh

echo
echo "全部检查通过。"
