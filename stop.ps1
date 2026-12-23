# Stops the NovaCompte server listening on port 8000 (any version, launcher included).
# Only stops a process whose command line runs NovaCompte: uvicorn backend.main:app (before 2.1),
# python -m backend.serve (start.ps1) or the launcher newmoney_launcher.py.
# Usage: .\stop.ps1 [-Port 8000]
param([int]$Port = 8000)

$NewMoneyCommandLines = @('*backend.main:app*', '*backend.serve*', '*newmoney_launcher*')

$connections = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (-not $connections) {
    Write-Host "NovaCompte ne tourne pas sur le port $Port."
    exit 0
}

$failed = $false
foreach ($procId in ($connections | Select-Object -ExpandProperty OwningProcess -Unique)) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $procId"
    if ($process -and @($NewMoneyCommandLines | Where-Object { $process.CommandLine -like $_ }).Count -gt 0) {
        Write-Host "Arret du serveur NovaCompte, PID $procId."
        Stop-Process -Id $procId -Force
    } else {
        $name = if ($process) { $process.Name } else { 'inconnu' }
        Write-Warning "Le port $Port est utilise par un autre programme ($name, PID $procId) : rien n'a ete arrete."
        $failed = $true
    }
}
if ($failed) { exit 1 }

# Wait up to 10 seconds for the port to be released.
for ($i = 0; $i -lt 20; $i++) {
    if (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) {
        Write-Host 'NovaCompte est arrete.'
        exit 0
    }
    Start-Sleep -Milliseconds 500
}
Write-Warning "Le port $Port est toujours occupe."
exit 1
