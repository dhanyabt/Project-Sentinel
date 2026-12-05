param(
    [switch]$ForceInstall,
    [switch]$KeepAlive,
    [int]$VerificationWindowSeconds = 60
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "=== Sentra AI Local Mode Launcher (DATA_SOURCE=local) ===" -ForegroundColor Cyan

# 1. Ensure .env exists (defaulting to local mode if newly created)
if (-not (Test-Path ".env")) {
    $envContent = Get-Content ".env.example" -Raw
    $envContent = $envContent -replace "DATA_SOURCE=lgtm", "DATA_SOURCE=local"
    $envContent = $envContent -replace "BACKEND_URL=http://backend:8000", "BACKEND_URL=http://localhost:8000"
    $envContent = $envContent -replace "DEMO_APP_URL=http://demo-app:8001", "DEMO_APP_URL=http://localhost:8001"
    $envContent = $envContent -replace "OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317", "OTEL_EXPORTER_OTLP_ENDPOINT="
    Set-Content ".env" $envContent -Encoding UTF8
    Write-Host "Created .env from .env.example (configured for DATA_SOURCE=local)" -ForegroundColor Green
}

# 2. Find real Python 3.11+ interpreter (avoid WindowsApps Store stub)
function Find-Python {
    $candidates = @(
        "$env:LOCALAPPDATA\Python\bin\python3.12.exe",
        "$env:LOCALAPPDATA\Python\bin\python.exe",
        (Get-Command python3.12 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
        (Get-Command python -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike "*WindowsApps*" } | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) { return $c }
    }
    throw "Python 3.11+ not found. Please install Python 3.11+."
}

$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    $SysPy = Find-Python
    Write-Host "Creating Python virtual environment using $SysPy..."
    & $SysPy -m venv .venv
}

# 3. Install Python & Node dependencies if needed
$Marker = Join-Path $Root ".venv\.sentra_local_installed"
if ($ForceInstall -or -not (Test-Path $Marker)) {
    Write-Host "Installing Python dependencies..."
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -r demo-app/requirements.txt
    & $VenvPython -m pip install -r ml-worker/requirements.txt
    & $VenvPython -m pip install sqlalchemy==2.0.36 pgvector==0.3.6 networkx==3.4.2 google-genai==1.2.0 docker==7.1.0 kubernetes==31.0.0 python-multipart==0.0.19 websockets==14.1 python-dotenv==1.0.1 pytest ruff
    New-Item -ItemType File -Path $Marker -Force | Out-Null
}

if ($ForceInstall -or -not (Test-Path (Join-Path $Root "dashboard\node_modules"))) {
    Write-Host "Installing dashboard npm dependencies..."
    Push-Location (Join-Path $Root "dashboard")
    npm install --no-audit --no-fund
    Pop-Location
}

# 4. Stop previous local run if active
if (Test-Path (Join-Path $Root ".local_pids.json")) {
    & (Join-Path $PSScriptRoot "stop_local.ps1")
}

# 5. Prepare logs directory and local mode environment variables
$LogsDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null

# Load key/values from .env without overriding explicit local-mode settings
Get-Content (Join-Path $Root ".env") | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $parts = $line.Split("=", 2)
        [Environment]::SetEnvironmentVariable($parts[0].Trim(), $parts[1].Trim(), "Process")
    }
}

$env:DATA_SOURCE = "local"
$env:DATABASE_URL = "sqlite:///./sentra_local.db"
$env:LOCAL_LOG_FILE = (Join-Path $LogsDir "demo-app.jsonl")
$env:LOCAL_TRACES_DB = (Join-Path $Root "sentra_local.db")
$env:ML_STATE_DIR = (Join-Path $Root "ml_state")
$env:DEMO_APP_URL = "http://localhost:8001"
$env:BACKEND_URL = "http://localhost:8000"
$env:OTEL_EXPORTER_OTLP_ENDPOINT = ""
$env:ML_POLL_INTERVAL_SECONDS = "15"
$env:VERIFICATION_WINDOW_SECONDS = "$VerificationWindowSeconds"
$env:VERIFICATION_POLL_SECONDS = "5"

# 6. Start all 4 services as separate processes with stdout/stderr logs in /logs
$env:PYTHONPATH = (Join-Path $Root "demo-app")
$pDemo = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001" `
    -WorkingDirectory $Root `
    -RedirectStandardOutput (Join-Path $LogsDir "demo-app.log") `
    -RedirectStandardError (Join-Path $LogsDir "demo-app.err.log") `
    -WindowStyle Hidden -PassThru

$env:PYTHONPATH = (Join-Path $Root "backend")
$pBackend = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000" `
    -WorkingDirectory $Root `
    -RedirectStandardOutput (Join-Path $LogsDir "backend.log") `
    -RedirectStandardError (Join-Path $LogsDir "backend.err.log") `
    -WindowStyle Hidden -PassThru

$env:PYTHONPATH = (Join-Path $Root "ml-worker")
$pMl = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "ml_worker.main" `
    -WorkingDirectory $Root `
    -RedirectStandardOutput (Join-Path $LogsDir "ml-worker.log") `
    -RedirectStandardError (Join-Path $LogsDir "ml-worker.err.log") `
    -WindowStyle Hidden -PassThru

$NpmCmd = (Get-Command npm.cmd -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
if (-not $NpmCmd) { $NpmCmd = "npm" }
$pDash = Start-Process -FilePath $NpmCmd `
    -ArgumentList "run", "dev" `
    -WorkingDirectory (Join-Path $Root "dashboard") `
    -RedirectStandardOutput (Join-Path $LogsDir "dashboard.log") `
    -RedirectStandardError (Join-Path $LogsDir "dashboard.err.log") `
    -WindowStyle Hidden -PassThru

$pids = @{
    "demo-app"  = $pDemo.Id
    "backend"   = $pBackend.Id
    "ml-worker" = $pMl.Id
    "dashboard" = $pDash.Id
}
$pids | ConvertTo-Json | Set-Content (Join-Path $Root ".local_pids.json") -Encoding UTF8

Write-Host "Started PIDs: demo-app=$($pDemo.Id), backend=$($pBackend.Id), ml-worker=$($pMl.Id), dashboard=$($pDash.Id)"
Write-Host "Waiting for services to initialize..."

for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Seconds 2
    & (Join-Path $PSScriptRoot "health_check.ps1") -Quiet
    if ($LASTEXITCODE -eq 0) { break }
}

& (Join-Path $PSScriptRoot "health_check.ps1")
if ($LASTEXITCODE -ne 0) {
    Write-Host "One or more services failed health check. Inspect logs under $LogsDir" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Sentra AI Local Mode is ready:" -ForegroundColor Green
Write-Host "  Dashboard : http://localhost:5173"
Write-Host "  Backend   : http://localhost:8000/docs"
Write-Host "  Demo App  : http://localhost:8001/docs"
Write-Host "  ML Worker : http://localhost:8002/health"
Write-Host "  Logs      : $LogsDir"

if ($KeepAlive) {
    Write-Host "KeepAlive enabled; waiting on child processes (Ctrl+C or stop_local.ps1 to stop)..." -ForegroundColor Yellow
    Wait-Process -Id $pDemo.Id, $pBackend.Id, $pMl.Id, $pDash.Id -ErrorAction SilentlyContinue
}
