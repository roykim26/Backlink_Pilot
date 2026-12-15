# BacklinkPilot database restore (Windows local / Dev)
# Usage: powershell -ExecutionPolicy Bypass -File .\scripts\restore-db.ps1 -File .\data\backups\daily\<file>.dump [-TargetDb backlinkpilot_restore] [-Yes]
param(
    [Parameter(Mandatory=$true)][string]$File,
    [string]$TargetDb = "backlinkpilot_restore",
    [switch]$Yes
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Read-DotEnv([string]$path) {
    $map = @{}
    if (-not (Test-Path $path)) { return $map }
    foreach ($line in Get-Content $path -Encoding UTF8) {
        $t = $line.Trim()
        if ($t -eq "" -or $t.StartsWith("#")) { continue }
        $i = $t.IndexOf("=")
        if ($i -gt 0) { $map[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim() }
    }
    return $map
}
$envMap = Read-DotEnv (Join-Path $root ".env")
$db = if ($envMap.ContainsKey("POSTGRES_DB")) { $envMap["POSTGRES_DB"] } else { "backlinkpilot" }
$user = if ($envMap.ContainsKey("POSTGRES_USER")) { $envMap["POSTGRES_USER"] } else { "backlinkpilot" }
if ($TargetDb -notmatch "^[a-z0-9_]+$") { throw "Invalid target database name (lowercase letters, digits, underscore only)" }
if ($TargetDb -eq $db -and -not $Yes) { throw "Refusing to overwrite production database '$db' without -Yes" }

if (-not (Test-Path $File)) { throw "Backup file not found: $File" }
$absFile = (Resolve-Path $File).Path
$ts = Get-Date -Format "yyyyMMddHHmmss"
$tmpName = "bp_restore_$ts.dump"
Write-Host "Copying backup into postgres container ..."
docker compose cp $absFile "postgres:/tmp/$tmpName"
if ($LASTEXITCODE -ne 0) { throw "failed to copy backup into container" }

Write-Host "Recreating target database '$TargetDb' ..."
docker compose exec -T postgres psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $TargetDb WITH (FORCE);"
if ($LASTEXITCODE -ne 0) { throw "drop database failed" }
docker compose exec -T postgres psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE $TargetDb;"
if ($LASTEXITCODE -ne 0) { throw "create database failed" }

Write-Host "Restoring ..."
docker compose exec -T postgres pg_restore -U $user -d $TargetDb --no-owner --no-privileges "/tmp/$tmpName"
if ($LASTEXITCODE -ne 0) { throw "pg_restore failed (exit $LASTEXITCODE)" }
docker compose exec -T postgres sh -c "rm -f /tmp/$tmpName" | Out-Null

Write-Host "Verifying restored data ..."
$checkSql = "SELECT 'users=' || count(*) FROM users; SELECT 'audit_logs=' || count(*) FROM audit_logs; SELECT 'alembic_version=' || version_num FROM alembic_version;"
docker compose exec -T postgres psql -U $user -d $TargetDb -t -A -v ON_ERROR_STOP=1 -c $checkSql
if ($LASTEXITCODE -ne 0) { throw "restore verification query failed" }
Write-Host "RESTORE_OK target=$TargetDb file=$absFile"
