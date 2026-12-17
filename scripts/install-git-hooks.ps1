# 启用仓库内版本化的 Git hooks（.githooks/pre-commit 与 pre-push）。
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
foreach ($hook in @(".githooks\pre-commit", ".githooks\pre-push", "scripts\check.sh")) {
  if (-not (Test-Path (Join-Path $root $hook))) {
    Write-Error "缺少文件：$hook"
    exit 1
  }
}
git -C $root config core.hooksPath .githooks
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "已启用版本化 Git hooks：core.hooksPath=.githooks" -ForegroundColor Green
Write-Host "  pre-commit -> bash scripts/check.sh --fast（跳过 Next 构建）"
Write-Host "  pre-push   -> bash scripts/check.sh（全量，含 Next 构建）"
