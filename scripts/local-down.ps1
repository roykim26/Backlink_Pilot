# 停止本地 BacklinkPilot（保留数据库卷；如需清空数据请手动执行 docker compose down -v）
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
docker compose down
