# Starts the NovaCompte server on http://127.0.0.1:8000 (PowerShell version of start.bat).
# Usage: .\start.ps1 [-Port 8000] [-ListenHost 127.0.0.1]
# -ListenHost 0.0.0.0 makes the server reachable from other devices on the local network.
# A password protects the data but traffic is HTTP, so the default stays 127.0.0.1 (this PC only).
param([int]$Port = 8000, [string]$ListenHost = '127.0.0.1')

Set-Location -LiteralPath $PSScriptRoot

if (-not (Test-Path -LiteralPath '.venv')) {
    Write-Host 'Creating virtual environment...'
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { Write-Error 'Creation du venv impossible.'; exit 1 }
}

$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'

Write-Host 'Installing dependencies...'
& $python -m pip install -q -r requirements.txt -c constraints.txt
if ($LASTEXITCODE -ne 0) { Write-Error 'Installation des dependances impossible.'; exit 1 }

# Refuse to start when NovaCompte already runs (launcher or start.bat): same mutex.
& $python -m launcher.instance
if ($LASTEXITCODE -ne 0) { exit 1 }

Start-Process "http://127.0.0.1:$Port"

Write-Host "Starting NovaCompte server on ${ListenHost}:$Port ..."
if ($ListenHost -ne '127.0.0.1') {
    Write-Warning 'Mode reseau : un mot de passe protege les donnees, mais le trafic n''est pas chiffre (HTTP).'
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
        ForEach-Object { Write-Host "  Acces reseau : http://$($_.IPAddress):$Port" }
}
# backend.serve is uvicorn with its server registered, so NovaCompte can stop itself cleanly.
& $python -m backend.serve --host $ListenHost --port $Port
exit $LASTEXITCODE
