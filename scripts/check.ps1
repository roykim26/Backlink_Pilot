# 运行全部自动化检查（后端 pytest、worker 单测、部署预检负控、前端 typecheck/test/build）
# 注意：Windows PowerShell 5.1 会把原生命令写到 stderr 的日志当成错误记录，
# 因此这里统一用 Continue，并逐个检查 $LASTEXITCODE 判断成败。
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$env:PYTHONUTF8 = "1"

Write-Host "==> 镜像固定检查" -ForegroundColor Cyan
Push-Location $root
& (Join-Path $root "apps\api\.venv\Scripts\python.exe") (Join-Path $root "scripts\check_image_pins.py")
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { exit $code }

Write-Host "==> 文档链接检查" -ForegroundColor Cyan
Push-Location $root
& (Join-Path $root "apps\api\.venv\Scripts\python.exe") (Join-Path $root "scripts\check_doc_links.py")
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { exit $code }

Write-Host "==> 后端测试 (pytest)" -ForegroundColor Cyan
Push-Location (Join-Path $root "apps\api")
$env:PYTHONPATH = "."
& .\.venv\Scripts\python.exe -m pytest -q
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { exit $code }

Write-Host "==> Worker 单元测试 (unittest)" -ForegroundColor Cyan
Push-Location (Join-Path $root "workers\backlink_worker")
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { exit $code }

Write-Host "==> 前端类型检查 + 单测 + 构建" -ForegroundColor Cyan
Push-Location (Join-Path $root "apps\web")
pnpm typecheck
$code = $LASTEXITCODE
# 部分受限环境（DSH 沙箱）禁止 Node 以 forks 子进程启动 vitest worker（spawn EPERM），
# threads pool 不改变测试断言，可在同样环境下稳定运行。
if ($code -eq 0) { pnpm exec vitest run --pool=threads; $code = $LASTEXITCODE }
if ($code -eq 0) { pnpm build; $code = $LASTEXITCODE }
Pop-Location
if ($code -ne 0) { exit $code }

Write-Host "==> 部署预检负控 (bash)" -ForegroundColor Cyan
Push-Location $root
bash scripts/test-deploy-precheck.sh
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { exit $code }

Write-Host "全部检查通过。" -ForegroundColor Green
