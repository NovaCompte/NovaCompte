# Stops then starts the NovaCompte server.
# Usage: .\restart.ps1 [-Port 8000] [-ListenHost 127.0.0.1]
param([int]$Port = 8000, [string]$ListenHost = '127.0.0.1')

& (Join-Path $PSScriptRoot 'stop.ps1') -Port $Port
if ($LASTEXITCODE -ne 0) {
    Write-Warning 'Redemarrage annule.'
    exit 1
}
& (Join-Path $PSScriptRoot 'start.ps1') -Port $Port -ListenHost $ListenHost
exit $LASTEXITCODE
