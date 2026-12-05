$ErrorActionPreference = "SilentlyContinue"
$Root = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $Root ".local_pids.json"

if (Test-Path $PidFile) {
    $pids = Get-Content $PidFile -Raw | ConvertFrom-Json
    $pids.PSObject.Properties | ForEach-Object {
        $svc = $_.Name
        $procId = [int]$_.Value
        if ($procId -gt 0) {
            cmd /c "taskkill /PID $procId /T /F" | Out-Null
            Write-Host "Stopped $svc (PID $procId)"
        }
    }
    Remove-Item $PidFile -Force
}

# Also clean up any leftover listeners on local Sentra ports
foreach ($port in @(8000, 8001, 8002, 5173)) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        if ($c.OwningProcess -gt 0) {
            cmd /c "taskkill /PID $($c.OwningProcess) /T /F" | Out-Null
        }
    }
}

Write-Host "Sentra AI local services stopped." -ForegroundColor Yellow
