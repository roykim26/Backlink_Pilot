# BacklinkPilot database backup (Windows local / Dev)
# Usage: powershell -ExecutionPolicy Bypass -File .\scripts\backup-db.ps1 [-BackupDir <dir>] [-Weekly] [-SkipEnv]
param(
    [string]$BackupDir = "",
    [switch]$Weekly,
    [switch]$SkipEnv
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
if (-not $BackupDir) {
    if ($envMap.ContainsKey("BACKUP_DIR") -and $envMap["BACKUP_DIR"] -and $envMap["BACKUP_DIR"] -notmatch "^/var/") { $BackupDir = $envMap["BACKUP_DIR"] } else { $BackupDir = Join-Path $root "data\backups" }
}
$dailyKeep = if ($envMap.ContainsKey("BACKUP_DAILY_KEEP") -and $envMap["BACKUP_DAILY_KEEP"]) { [int]$envMap["BACKUP_DAILY_KEEP"] } else { 7 }
$weeklyKeep = if ($envMap.ContainsKey("BACKUP_WEEKLY_KEEP") -and $envMap["BACKUP_WEEKLY_KEEP"]) { [int]$envMap["BACKUP_WEEKLY_KEEP"] } else { 4 }
$dailyDir = Join-Path $BackupDir "daily"
New-Item -ItemType Directory -Force -Path $dailyDir | Out-Null

$ts = Get-Date -Format "yyyyMMdd-HHmmss"
$fileName = "backlinkpilot-$ts.dump"
$localFile = Join-Path $dailyDir $fileName
$tmpName = "bp_backup_$ts.dump"

Write-Host "Dumping database '$db' ..."
docker compose exec -T postgres sh -c "pg_dump -U $user -d $db -Fc -f /tmp/$tmpName"
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed (exit $LASTEXITCODE)" }
docker compose cp "postgres:/tmp/$tmpName" $localFile
if ($LASTEXITCODE -ne 0) { throw "docker compose cp failed" }
docker compose exec -T postgres sh -c "pg_restore -l /tmp/$tmpName > /dev/null && rm -f /tmp/$tmpName"
if ($LASTEXITCODE -ne 0) { throw "backup verification (pg_restore -l) failed" }

$size = (Get-Item $localFile).Length
Write-Host "Backup OK: $localFile ($size bytes)"

# Retention: keep newest $dailyKeep daily backups
Get-ChildItem $dailyDir -Filter "backlinkpilot-*.dump" | Sort-Object LastWriteTime -Descending | Select-Object -Skip $dailyKeep | ForEach-Object { Remove-Item $_.FullName -Force }

# Weekly copy on Sunday or when -Weekly is passed
$isSunday = ((Get-Date).DayOfWeek -eq [System.DayOfWeek]::Sunday)
if ($Weekly -or $isSunday) {
    $weeklyDir = Join-Path $BackupDir "weekly"
    New-Item -ItemType Directory -Force -Path $weeklyDir | Out-Null
    Copy-Item $localFile (Join-Path $weeklyDir $fileName) -Force
    Get-ChildItem $weeklyDir -Filter "backlinkpilot-*.dump" | Sort-Object LastWriteTime -Descending | Select-Object -Skip $weeklyKeep | ForEach-Object { Remove-Item $_.FullName -Force }
    Write-Host "Weekly copy stored: $(Join-Path $weeklyDir $fileName)"
}

# Backup .env separately (restricted directory; never commit)
if (-not $SkipEnv) {
    $cfgDir = Join-Path $BackupDir "config"
    New-Item -ItemType Directory -Force -Path $cfgDir | Out-Null
    if (Test-Path (Join-Path $root ".env")) {
        $envFile = Join-Path $cfgDir ".env.$ts"
        Copy-Item (Join-Path $root ".env") $envFile -Force
        Write-Host "Env backup stored: $envFile"
    }
}
Write-Host "BACKUP_DONE $localFile"