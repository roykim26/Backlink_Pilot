#!/usr/bin/env bash
# 启用仓库内版本化的 Git hooks（.githooks/pre-commit 与 pre-push）。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
git -C "$ROOT" config core.hooksPath .githooks
chmod +x "$ROOT/.githooks/pre-commit" "$ROOT/.githooks/pre-push" "$ROOT/scripts/check.sh" 2>/dev/null || true
echo "已启用版本化 Git hooks：core.hooksPath=.githooks"
echo "  pre-commit -> bash scripts/check.sh --fast（跳过 Next 构建）"
echo "  pre-push   -> bash scripts/check.sh（全量，含 Next 构建）"
