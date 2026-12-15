# 本地一键启动 BacklinkPilot（不自动执行数据库迁移、不自动创建管理员）
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path ".env")) {
    Write-Host "缺少 .env，请先执行：Copy-Item .env.example .env，并按注释填写随机强密码/密钥。" -ForegroundColor Red
    exit 1
}

Write-Host "构建镜像并启动数据库/API..." -ForegroundColor Cyan
docker compose up -d --build postgres api
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host ""
Write-Host "等待 API 健康检查..." -ForegroundColor Cyan
$ok = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8101/api/v1/health/ready" -TimeoutSec 3
        if ($resp.StatusCode -eq 200) { $ok = $true; break }
    } catch { }
    Start-Sleep -Seconds 2
}
if (-not $ok) {
    Write-Host "API 尚未就绪，请执行 docker compose logs api 查看日志。" -ForegroundColor Yellow
    exit 1
}

Write-Host "执行数据库迁移（alembic upgrade head）..." -ForegroundColor Cyan
docker compose exec -T api alembic upgrade head
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "启动 Worker 与 Web..." -ForegroundColor Cyan
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "等待 Worker 健康检查..." -ForegroundColor Cyan
$workerOk = $false
for ($i = 0; $i -lt 20; $i++) {
    $state = docker inspect --format '{{.State.Health.Status}}' backlinkpilot-worker 2>$null
    if ($state -eq "healthy") { $workerOk = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $workerOk) {
    Write-Host "Worker 尚未就绪，请执行 docker compose logs worker 查看日志。" -ForegroundColor Yellow
    exit 1
}

Write-Host ""
Write-Host "启动完成：" -ForegroundColor Green
Write-Host "  登录页:   http://127.0.0.1:8100/login"
Write-Host "  API 文档: http://127.0.0.1:8101/api/docs"
Write-Host "  健康检查: http://127.0.0.1:8101/api/v1/health/ready"
Write-Host ""
Write-Host "如尚未创建管理员，请运行："
Write-Host "  docker compose exec api python -m app.cli create-admin --email admin@example.com"
