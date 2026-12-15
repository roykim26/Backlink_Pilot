# 运行 Sprint 1 全部自动化检查（后端 pytest、worker 单测、前端 typecheck/test/build）
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "==> 后端测试 (pytest)" -ForegroundColor Cyan
Push-Location (Join-Path $root "apps\api")
$env:PYTHONUTF8 = "1"
$env:PYTHONPATH = "."
& .\.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }
Pop-Location

Write-Host "==> Worker 单元测试 (unittest)" -ForegroundColor Cyan
Push-Location (Join-Path $root "workers\backlink_worker")
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }
Pop-Location

Write-Host "==> 前端类型检查 + 单测 + 构建" -ForegroundColor Cyan
Push-Location (Join-Path $root "apps\web")
pnpm typecheck; if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }
pnpm test; if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }
pnpm build; if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }
Pop-Location

Write-Host "全部检查通过。" -ForegroundColor Green
