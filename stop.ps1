# Stop One Radar services
Write-Host "Stopping One Radar services..." -ForegroundColor Yellow

$rootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $rootDir) { $rootDir = Get-Location }

# Kill uvicorn on port 3001
Get-NetTCPConnection -LocalPort 3001 -ErrorAction SilentlyContinue | ForEach-Object {
    Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
}

# Kill node on port 3000
Get-NetTCPConnection -LocalPort 3000 -ErrorAction SilentlyContinue | ForEach-Object {
    Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
}

# Stop PostgreSQL
$pgDataDir = Join-Path $rootDir "postgres_data"
$pgBin = "C:\Program Files\PostgreSQL\18\bin"
if (Test-Path "$pgBin\pg_ctl.exe") {
    & "$pgBin\pg_ctl.exe" -D $pgDataDir stop -m fast 2>$null
}

Write-Host "All One Radar services stopped." -ForegroundColor Green
