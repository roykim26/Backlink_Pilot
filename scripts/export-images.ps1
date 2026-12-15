# BacklinkPilot image export (Windows local build machine).
# Builds api/worker/web images and exports them as one tar for transfer to the server.
# Usage: powershell -ExecutionPolicy Bypass -File .\scripts\export-images.ps1 [-SkipBuild]
param([switch]$SkipBuild)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$tag = "1.0.0"
if (-not $SkipBuild) {
    Write-Host "Building images (api/worker/web) ..."
    docker compose build api worker web
    if ($LASTEXITCODE -ne 0) { throw "docker compose build failed" }
}
$outDir = Join-Path $root "data\exports\images"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$ts = Get-Date -Format "yyyyMMdd-HHmmss"
$tar = Join-Path $outDir "backlinkpilot-images-$tag-$ts.tar"
Write-Host "Exporting images to $tar ..."
docker save -o $tar "backlinkpilot-api:$tag" "backlinkpilot-worker:$tag" "backlinkpilot-web:$tag"
if ($LASTEXITCODE -ne 0) { throw "docker save failed" }
$size = (Get-Item $tar).Length
$hash = (Get-FileHash $tar -Algorithm SHA256).Hash.ToLower()
$hashFile = "$tar.sha256"
"$hash  $(Split-Path -Leaf $tar)" | Set-Content -Path $hashFile -Encoding ASCII
Write-Host "Export OK: $tar ($size bytes)"
Write-Host "SHA256: $hash"
Write-Host "Transfer example (run from local PowerShell):"
Write-Host ('  scp "{0}" root@47.79.87.163:/tmp/' -f $tar)
Write-Host ('  scp "{0}" root@47.79.87.163:/tmp/' -f $hashFile)
