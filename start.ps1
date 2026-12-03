# ==============================================================================
# One Radar Local Startup Script (Windows PowerShell)
# Starts PostgreSQL (port 5433), FastAPI Backend (port 3001), and Web UI (port 3000)
# ==============================================================================

$rootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $rootDir) { $rootDir = (Get-Location).Path }
Set-Location $rootDir

Write-Host "`n========================================================" -ForegroundColor Cyan
Write-Host "             Starting One Radar Platform                 " -ForegroundColor Green
Write-Host "========================================================`n" -ForegroundColor Cyan

# 1. PostgreSQL setup
$pgDataDir = Join-Path $rootDir "postgres_data"
$pgBin = "C:\Program Files\PostgreSQL\18\bin"

if (-not (Test-Path "$pgBin\pg_ctl.exe")) {
    $alt = Get-ChildItem "C:\Program Files\PostgreSQL" -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
    if ($alt) {
        $pgBin = "$($alt.FullName)\bin"
    }
}

if (-not (Test-Path $pgDataDir)) {
    Write-Host "[1/3] Initializing local PostgreSQL cluster..." -ForegroundColor Yellow
    & "$pgBin\initdb.exe" -D $pgDataDir -U postgres -A trust
    
    $conf = Join-Path $pgDataDir "postgresql.conf"
    (Get-Content $conf) -replace '#port = 5432', 'port = 5433' -replace 'port = 5432', 'port = 5433' | Set-Content $conf
}

Write-Host "[1/3] Starting PostgreSQL (port 5433)..." -ForegroundColor Yellow
& "$pgBin\pg_ctl.exe" -D $pgDataDir -l (Join-Path $rootDir "postgres_server.log") start
Start-Sleep -Seconds 2

# Ensure one_radar database exists
& "$pgBin\createdb.exe" -h 127.0.0.1 -p 5433 -U postgres one_radar 2>$null

# Ensure .env exists with correct DATABASE_URL
$envFile = Join-Path $rootDir ".env"
if (-not (Test-Path $envFile)) {
    @"
ENVIRONMENT=development
PORT=3001
DATABASE_URL=postgres://postgres@127.0.0.1:5433/one_radar
RATE_LIMIT_ENABLED=false
APP_URL=http://localhost:3000
"@ | Set-Content $envFile
}

# 2. Launch Frontend UI server
Write-Host "[2/3] Launching Frontend Web Server (port 3000)..." -ForegroundColor Yellow
$frontendProc = Start-Process -FilePath "node" `
    -ArgumentList "frontend/server.js" `
    -WorkingDirectory $rootDir `
    -PassThru

Start-Sleep -Seconds 2

# 3. Open Browser
Write-Host "[3/3] Opening One Radar in your default browser..." -ForegroundColor Yellow
Start-Process "http://localhost:3000"

Write-Host "`n========================================================" -ForegroundColor Green
Write-Host "  One Radar is running!" -ForegroundColor Green
Write-Host "  -> Web UI:    http://localhost:3000" -ForegroundColor Cyan
Write-Host "  -> API Docs:  http://127.0.0.1:3001/docs" -ForegroundColor Cyan
Write-Host "  -> Health:    http://127.0.0.1:3001/health" -ForegroundColor Cyan
Write-Host "========================================================`n" -ForegroundColor Green
Write-Host "Starting FastAPI Backend server (Press Ctrl+C to stop)...`n" -ForegroundColor Gray

# Run FastAPI backend in foreground
python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 3001
