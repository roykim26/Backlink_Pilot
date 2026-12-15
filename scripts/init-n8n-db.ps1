# 创建 n8n 使用的独立 PostgreSQL 数据库和用户（只读 .env 配置，不修改业务数据库）
# 用法：在项目根目录的 PowerShell 中执行  .\scripts\init-n8n-db.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not (Test-Path ".env")) { Write-Host "未找到 .env，请先复制 .env.example 为 .env 并填写。" -ForegroundColor Red; exit 1 }
$envMap = @{}
Get-Content ".env" | ForEach-Object {
  $line = $_.Trim()
  if ($line -and -not $line.StartsWith("#") -and $line -match '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
    $envMap[$matches[1]] = $matches[2].Trim()
  }
}
$dbName = if ($envMap.ContainsKey("N8N_DB_NAME")) { $envMap["N8N_DB_NAME"] } else { "backlinkpilot_n8n" }
$dbUser = if ($envMap.ContainsKey("N8N_DB_USER")) { $envMap["N8N_DB_USER"] } else { "n8n" }
$dbPass = if ($envMap.ContainsKey("N8N_DB_PASSWORD")) { $envMap["N8N_DB_PASSWORD"] } else { "" }
$pgUser = if ($envMap.ContainsKey("POSTGRES_USER")) { $envMap["POSTGRES_USER"] } else { "backlinkpilot" }
if ($dbName -notmatch '^[A-Za-z_][A-Za-z0-9_]*$' -or $dbUser -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') { Write-Host "N8N_DB_NAME / N8N_DB_USER 只能包含字母、数字、下划线。" -ForegroundColor Red; exit 1 }
if ([string]::IsNullOrWhiteSpace($dbPass) -or $dbPass -like "CHANGE_ME*") { Write-Host "请先在 .env 中把 N8N_DB_PASSWORD 改成强随机密码，再运行本脚本。" -ForegroundColor Red; exit 1 }
$sqlPass = $dbPass.Replace("'", "''")
$sql = @"
DO `$do`$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{1}') THEN
    CREATE ROLE "{1}" LOGIN PASSWORD '{2}';
  ELSE
    ALTER ROLE "{1}" WITH LOGIN PASSWORD '{2}';
  END IF;
END `$do`$;
SELECT 'CREATE DATABASE "{0}" OWNER "{1}"' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '{0}')\gexec
GRANT ALL PRIVILEGES ON DATABASE "{0}" TO "{1}";
"@ -f $dbName, $dbUser, $sqlPass
Write-Host "正在创建/更新 n8n 数据库用户: $dbUser，数据库: $dbName ..." -ForegroundColor Cyan
$sql | & docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U $pgUser -d postgres
if ($LASTEXITCODE -ne 0) { Write-Host "初始化失败，请检查 postgres 容器是否健康以及 .env 配置。" -ForegroundColor Red; exit $LASTEXITCODE }
Write-Host "n8n 数据库初始化完成。现在可以执行: docker compose --profile n8n up -d n8n" -ForegroundColor Green