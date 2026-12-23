<#
.SYNOPSIS
Extract a Microsoft Money .mny file to JSON Lines, read-only, on a temporary copy.

.DESCRIPTION
Copies the .mny next to the output folder, asks for the Money password (never written to disk),
runs MnyExtract.java with the portable JDK of tools/mny/.runtime, then deletes the copy.
The original file is never opened.

.PARAMETER MnyFile
The Money file (Money must be closed).

.PARAMETER OutDir
Folder that receives one .jsonl per Money table. Default: data/mny_extract.
#>
param(
    [Parameter(Mandatory = $true)][string]$MnyFile,
    [string]$OutDir = (Join-Path $PSScriptRoot "..\..\data\mny_extract")
)

$ErrorActionPreference = "Stop"
$runtime = Join-Path $PSScriptRoot ".runtime"
$java = Join-Path $runtime "jdk\bin\java.exe"
if (-not (Test-Path -LiteralPath $java)) { throw "JDK introuvable : $java (voir tools/mny/README.md)" }
$lib = Join-Path $runtime "lib"
$classpath = (Get-ChildItem -LiteralPath $lib -Filter *.jar | ForEach-Object FullName) -join ";"

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$copy = Join-Path $OutDir "money-copy.mny"
Copy-Item -LiteralPath $MnyFile -Destination $copy -Force
try {
    $secure = Read-Host "Mot de passe Money (vide si aucun)" -AsSecureString
    $env:MNY_PASSWORD = [System.Net.NetworkCredential]::new("", $secure).Password
    & $java -cp $classpath (Join-Path $PSScriptRoot "MnyExtract.java") $copy $OutDir
    if ($LASTEXITCODE -ne 0) { throw "Echec de l'extraction (code $LASTEXITCODE)" }
}
finally {
    Remove-Item Env:MNY_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $copy -Force -ErrorAction SilentlyContinue
}
Write-Host "Extraction terminee dans $OutDir"
