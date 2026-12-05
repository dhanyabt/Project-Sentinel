param(
    [switch]$Quiet
)

$checks = @(
    @{ Name = "demo-app (/health)";   Url = "http://localhost:8001/health" },
    @{ Name = "demo-app (/metrics)";  Url = "http://localhost:8001/metrics?format=json" },
    @{ Name = "backend (/health)";    Url = "http://localhost:8000/health" },
    @{ Name = "ml-worker (/health)";  Url = "http://localhost:8002/health" },
    @{ Name = "dashboard (UI)";       Url = "http://localhost:5173/" }
)

$allOk = $true
foreach ($c in $checks) {
    try {
        $resp = Invoke-WebRequest -Uri $c.Url -UseBasicParsing -TimeoutSec 3
        if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 300) {
            if (-not $Quiet) {
                Write-Host ("[PASS] {0,-24} -> HTTP {1}" -f $c.Name, $resp.StatusCode) -ForegroundColor Green
            }
        } else {
            $allOk = $false
            if (-not $Quiet) {
                Write-Host ("[FAIL] {0,-24} -> HTTP {1}" -f $c.Name, $resp.StatusCode) -ForegroundColor Red
            }
        }
    } catch {
        $allOk = $false
        if (-not $Quiet) {
            Write-Host ("[FAIL] {0,-24} -> {1}" -f $c.Name, $_.Exception.Message) -ForegroundColor Red
        }
    }
}

if ($allOk) { exit 0 } else { exit 1 }
