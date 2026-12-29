<#
.SYNOPSIS
Build NovaCompte for Windows: NovaCompte-<version>.zip and NovaCompte-Setup-<version>.exe in
<OutDir>\dist. Every build carries the Java runtime of the Money (.mny) import.

.DESCRIPTION
1. Downloads the official embeddable Python of the version of the development venv, checks its
   SHA-256 (pinned below), unpacks it and enables its site-packages in the ._pth file.
2. Installs requirements.txt without the test tools into that Python, with the pip of the venv
   (--target, wheels only), the other libraries pinned to the versions of the venv.
3. Copies an explicit whitelist of the repository, taken from the commit -Ref (HEAD by default)
   with git archive, never from the working tree: a file being edited (by hand or by another
   session) is never shipped half-written, an uncommitted change is never shipped at all (backlog
   C-137). The whitelisted files that differ from that commit are listed as a warning.
4. Adds the Java runtime of the Money import to the staged folder: MnyExtract compiled to a .jar,
   a Java runtime reduced to the modules it needs (jlink), the Jackcess and Bouncy Castle libraries
   (money\), and the licence texts (licenses\). Fails when no complete JDK is found, at the start.
5. Fails when the staged folder is not blank (packaging\check_clean.py).
6. Zips the staged folder and, when Inno Setup is found, compiles packaging\newmoney.iss.

7. Checks every archive (each entry read back, its CRC compared) and writes its SHA-256 next to it.

Staging folder and outputs live outside the repository, in %LOCALAPPDATA%\NewMoney-build\build and
%LOCALAPPDATA%\NewMoney-build\dist by default: the checkout sits in a Synology Drive folder, and
archives written there came out truncated or with runs of zero bytes (backlog C-135).

.PARAMETER OutDir
Root of the staging folder (build\) and of the outputs (dist\); default %LOCALAPPDATA%\NewMoney-build.
A beta version (-beta in its number, for example 3.0.0-beta.1) is built in dist\beta, then moved to
dist\beta of this checkout (ignored by git), each file checked against its .sha256 after the copy.
Keep it out of any synchronised folder (Synology Drive, OneDrive...).

.PARAMETER Ref
The commit (or branch, tag) to build; default HEAD. Its files are exported, the working tree is
not read for the application.

.PARAMETER Version
Version number given to the build (file names, VERSION of the shipped folder), for example
2.2.0-dev.test1; default the VERSION file of -Ref. The repository is not modified.

.PARAMETER MoneyRuntime
Folder holding jdk\ (Temurin JDK 21, with jmods) and lib\*.jar; default tools\mny\.runtime of
this checkout (see tools\mny\README.md). Every build needs it.

.PARAMETER Python
The python.exe of the development venv; default .venv\Scripts\python.exe of this checkout.
#>
param(
    [string]$MoneyRuntime,
    [string]$Python,
    [string]$OutDir,
    [string]$Ref = "HEAD",
    [string]$Version
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # Invoke-WebRequest is very slow with its progress bar

$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not $OutDir) { $OutDir = Join-Path $env:LOCALAPPDATA "NewMoney-build" }
$BuildDir = Join-Path $OutDir "build"
$CacheDir = Join-Path $BuildDir "cache"
$DistDir = Join-Path $OutDir "dist"
# The files of -Ref exported by git archive (Export-Source): the only source of what is shipped.
$SourceRoot = Join-Path $BuildDir "source"
$CheckClean = Join-Path $PSScriptRoot "check_clean.py"

$PythonVersion = "3.13.17"
$PythonZipName = "python-$PythonVersion-embed-amd64.zip"
$PythonZipUrl = "https://www.python.org/ftp/python/$PythonVersion/$PythonZipName"
# The digest signed in the official sigstore bundle of the file ($PythonZipUrl.sigstore, signed by
# thomas@python.org, checked with "sigstore verify identity").
$PythonZipSha256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"

# Explicit whitelist of what the application folder holds, besides Python and its libraries.
# The documents are the ones the Help tab reads (backend/services/help_docs.py).
$AppFiles = @(
    "backend",
    "frontend",
    "launcher",
    "VERSION",
    "README.md",
    "LICENSE",
    "docs/demarrage.md",
    "docs/guide-utilisateur.md",
    "docs/architecture.md",
    "docs/developpeur.md",
    "docs/en/demarrage.md",
    "docs/en/guide-utilisateur.md"
)
# What the Money import adds to every build (compiled from the exported commit, see Add-MoneyRuntime).
$MoneyToolSource = "tools/mny/MnyExtract.java"
$MoneyLicenses = "packaging/licenses"
# Modules needed by MnyExtract and its libraries (jdeps --print-module-deps), plus the extra
# character sets and the French locale data a Money file may need.
$JreModules = "java.base,java.naming,java.scripting,java.sql,java.xml,jdk.charsets,jdk.localedata"

function Write-Step([string]$Text) {
    Write-Host ""
    Write-Host "== $Text" -ForegroundColor Cyan
}

function Invoke-Checked([string]$What, [scriptblock]$Command) {
    # Run a native command; stop the build when it fails.
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$What : échec (code $LASTEXITCODE)." }
}

function Reset-Folder([string]$Path) {
    if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $Path | Out-Null
}

function Get-TrackedFiles([string[]]$Entries) {
    # The files of commit $Ref under each entry, as paths relative to the repository (forward slashes).
    $previous = [Console]::OutputEncoding
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    try {
        $output = & git -C $RepoRoot ls-tree -r -z --name-only $Ref -- @Entries
        if ($LASTEXITCODE -ne 0) { throw "git ls-tree $Ref : échec (code $LASTEXITCODE)." }
    } finally {
        [Console]::OutputEncoding = $previous
    }
    $files = @(($output -join "") -split "`0" | Where-Object { $_ })
    foreach ($entry in $Entries) {
        if (-not ($files | Where-Object { $_ -eq $entry -or $_.StartsWith("$entry/") })) {
            throw "Aucun fichier suivi par git pour $entry."
        }
    }
    return $files
}

function Copy-Tracked([string[]]$Entries, [string]$Destination, [string]$StripPrefix = "") {
    # Copy the tracked files of Entries into Destination, keeping their paths (minus StripPrefix).
    foreach ($relative in Get-TrackedFiles $Entries) {
        $target = $relative
        if ($StripPrefix -and $target.StartsWith($StripPrefix)) { $target = $target.Substring($StripPrefix.Length) }
        $to = Join-Path $Destination ($target -replace "/", "\")
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null
        Copy-Item -LiteralPath (Join-Path $SourceRoot ($relative -replace "/", "\")) -Destination $to
    }
}

function Export-Source([string[]]$Entries) {
    # Export the files of commit $Ref under Entries into $SourceRoot (git archive to a zip, then
    # unzipped: a binary pipe would be altered by Windows PowerShell). Every copy of the build
    # reads from there, so the working tree never reaches the package (backlog C-137).
    Write-Step "Export de $Ref (git archive)"
    Reset-Folder $SourceRoot
    $archive = Join-Path $BuildDir "source.zip"
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive -Force }
    Invoke-Checked "git archive $Ref" { & git -C $RepoRoot archive --format=zip -o $archive $Ref -- @Entries }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($archive, $SourceRoot)
    Remove-Item -LiteralPath $archive -Force
    $commit = (& git -C $RepoRoot rev-parse --short "$Ref^{commit}").Trim()
    Write-Host "Commit construit : $commit"
}

function Write-UncommittedWarning([string[]]$Entries) {
    # List the whitelisted files that differ from $Ref in the working tree: they are NOT shipped.
    $previous = [Console]::OutputEncoding
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    try {
        $changed = @(& git -C $RepoRoot diff --name-only $Ref -- @Entries) + @(& git -C $RepoRoot ls-files --others --exclude-standard -- @Entries)
    } finally {
        [Console]::OutputEncoding = $previous
    }
    $changed = @($changed | Where-Object { $_ })
    if ($changed.Count -gt 0) {
        Write-Host ""
        Write-Host "Attention : $($changed.Count) fichier(s) différent(s) de $Ref ne sont PAS livrés (commitez-les d'abord) :" -ForegroundColor Yellow
        $changed | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
    }
}

function Get-DistDir([string]$Root, [string]$BuildVersion) {
    # Folder of the outputs: <Root>\dist, or <Root>\dist\beta for a beta version, kept apart from
    # the release candidates and test builds of the next release (user's choice, 27/11/2026).
    $dist = Join-Path $Root "dist"
    if ($BuildVersion -match '-beta') { return (Join-Path $dist "beta") }
    return $dist
}

function Move-BetaToCheckout([string]$From, [string]$BuildVersion) {
    # Move the outputs of a beta build to dist\beta of this checkout, where the user keeps the betas
    # sent out (27/11/2026). They are built outside (the checkout is in a Synology Drive folder,
    # C-135), so each copy is checked against the .sha256 written before; the original is deleted
    # only then. Returns the target folder.
    $to = Join-Path (Join-Path $RepoRoot "dist") "beta"
    New-Item -ItemType Directory -Force -Path $to | Out-Null
    $files = Get-ChildItem -LiteralPath $From -File | Where-Object { $_.Name -like "*-$BuildVersion.*" }
    foreach ($file in $files) { Copy-Item -LiteralPath $file.FullName -Destination $to -Force }
    foreach ($sum in $files | Where-Object { $_.Name -like "*.sha256" }) {
        $expected = ((Get-Content -LiteralPath $sum.FullName -Raw).Trim() -split '\s+')[0]
        $copy = Join-Path $to ($sum.Name -replace '\.sha256$', '')
        $actual = (Get-FileHash -LiteralPath $copy -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $expected) { throw "Copie abîmée : $copy (l'original reste dans $From)." }
    }
    foreach ($file in $files) { Remove-Item -LiteralPath $file.FullName -Force }
    # Nothing left behind outside the checkout: the emptied build folder goes too.
    if (-not (Get-ChildItem -LiteralPath $From -Force)) { Remove-Item -LiteralPath $From -Force }
    return $to
}

function Resolve-BuildVersion([string]$Requested) {
    # The version of the build: -Version when given (checked), else the VERSION file of $Ref.
    if ($Requested) {
        if ($Requested -notmatch '^\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?$') {
            throw "Version invalide : $Requested (attendu par exemple 2.2.0 ou 2.2.0-dev.test1)."
        }
        return $Requested
    }
    return (Get-Content -LiteralPath (Join-Path $SourceRoot "VERSION") -Raw).Trim()
}

function Assert-Clean([string]$Folder) {
    Write-Step "Contrôle de virginité : $Folder"
    & $Python $CheckClean $Folder
    if ($LASTEXITCODE -ne 0) { throw "Le dossier construit n'est pas vierge : construction arrêtée." }
}

function New-ZipFromFolder([string]$Folder, [string]$Destination) {
    # Zip Folder (as the top folder of the archive) with forward-slash entry names.
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (Test-Path -LiteralPath $Destination) { Remove-Item -LiteralPath $Destination -Force }
    $base = Split-Path -Leaf $Folder
    $root = (Resolve-Path -LiteralPath $Folder).Path.TrimEnd("\")
    $zip = [System.IO.Compression.ZipFile]::Open($Destination, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($file in Get-ChildItem -LiteralPath $root -Recurse -File -Force) {
            $name = $base + "/" + $file.FullName.Substring($root.Length + 1).Replace("\", "/")
            [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $zip, $file.FullName, $name, [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
        }
    } finally {
        $zip.Dispose()
    }
}

function Write-Sha256([string]$Path) {
    # Write <file>.sha256 ("<hash>  <name>", the sha256sum format) so that a copy can be checked later.
    $hash = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    $line = "$hash  $(Split-Path -Leaf $Path)"
    [System.IO.File]::WriteAllText("$Path.sha256", "$line`n", (New-Object System.Text.ASCIIEncoding))
    Write-Host $line
}

function Assert-Archive([string]$Path) {
    # Read back every entry of a freshly written zip (zipfile.testzip compares each CRC), then write
    # its SHA-256: a damaged archive stops the build instead of being shipped (backlog C-135).
    $check = "import sys, zipfile`nwith zipfile.ZipFile(sys.argv[1]) as z:`n    bad = z.testzip()`nsys.exit('Entree abimee : ' + bad if bad else 0)"
    Invoke-Checked "contrôle de $Path" { & $Python -c $check $Path }
    Write-Sha256 $Path
}

function Get-PythonZip {
    # The embeddable Python zip, downloaded once into the cache; its SHA-256 is checked every time.
    New-Item -ItemType Directory -Force -Path $CacheDir | Out-Null
    $path = Join-Path $CacheDir $PythonZipName
    if (-not (Test-Path -LiteralPath $path)) {
        Write-Step "Téléchargement de $PythonZipUrl"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $partial = "$path.partial"
        Invoke-WebRequest -UseBasicParsing -Uri $PythonZipUrl -OutFile $partial
        Move-Item -LiteralPath $partial -Destination $path -Force
    }
    $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $PythonZipSha256) {
        Remove-Item -LiteralPath $path -Force
        throw "Empreinte SHA-256 inattendue pour $PythonZipName ($actual) : fichier supprimé, construction arrêtée."
    }
    return $path
}

function Get-AppRequirements([string[]]$Lines) {
    # The lines of requirements.txt the installed application needs: no comment, no test tool
    # (pytest*, and playwright, which drives a browser in the end-to-end tests).
    return @($Lines |
        Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("#") } |
        Where-Object { (($_ -split "[=<>!~\[; ]")[0].Trim()) -notmatch "^(pytest|playwright)" })
}

function Find-Iscc {
    # The Inno Setup compiler (version 7 or 6), or $null.
    $candidates = @()
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, (Join-Path $env:LOCALAPPDATA "Programs"))) {
        if (-not $base) { continue }
        foreach ($name in @("Inno Setup 7", "Inno Setup 6")) { $candidates += Join-Path $base "$name\ISCC.exe" }
    }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) { return $candidate }
    }
    $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    return $null
}

function Build-App([string]$Version) {
    $stage = Join-Path $BuildDir "NovaCompte"
    $pythonDir = Join-Path $stage "python"
    $sitePackages = Join-Path $pythonDir "Lib\site-packages"
    Reset-Folder $stage

    Write-Step "Python embarquable $PythonVersion"
    $zipPath = Get-PythonZip
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($zipPath, $pythonDir)
    # Paths relative to the folder of the ._pth file: the standard library, the libraries, and the
    # application folder (so that "launcher" and "backend" import). "import site" runs the .pth
    # files of the libraries (pywin32 needs it).
    $pth = @("python313.zip", ".", "Lib\site-packages", "..", "import site")
    [System.IO.File]::WriteAllLines((Join-Path $pythonDir "python313._pth"), $pth, (New-Object System.Text.ASCIIEncoding))

    Write-Step "Bibliothèques (requirements.txt sans les outils de test)"
    $requirements = Get-AppRequirements (Get-Content -LiteralPath (Join-Path $RepoRoot "requirements.txt") -Encoding UTF8)
    $requirementsFile = Join-Path $BuildDir "requirements-app.txt"
    [System.IO.File]::WriteAllLines($requirementsFile, [string[]]$requirements, (New-Object System.Text.UTF8Encoding($false)))
    # The libraries pulled in by requirements.txt get the versions of the venv, the ones the tests ran with.
    $frozen = & $Python -m pip freeze --exclude-editable --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { throw "pip freeze : échec (code $LASTEXITCODE)." }
    $constraints = @($frozen | Where-Object { $_ -match "^[A-Za-z0-9._-]+==" })
    $constraintsFile = Join-Path $BuildDir "constraints-venv.txt"
    [System.IO.File]::WriteAllLines($constraintsFile, [string[]]$constraints, (New-Object System.Text.UTF8Encoding($false)))
    Invoke-Checked "pip install" {
        & $Python -m pip install --disable-pip-version-check --no-input --no-compile --no-warn-script-location `
            --only-binary=:all: --target $sitePackages -r $requirementsFile -c $constraintsFile
    }
    # Console scripts made by pip point at the venv's python.exe: useless here, and they hold a path of this PC.
    $scripts = Join-Path $sitePackages "bin"
    if (Test-Path -LiteralPath $scripts) { Remove-Item -LiteralPath $scripts -Recurse -Force }
    # Compiled with the staged Python, hash-checked (valid whatever the file dates after a zip or an
    # install), with the build folder stripped from the paths written into the compiled files. Forced:
    # starting Python already compiled the module of pywin32.pth, with the full path of this PC.
    Invoke-Checked "compileall" {
        & (Join-Path $pythonDir "python.exe") -m compileall -q -f -j 0 --invalidation-mode checked-hash `
            -s $pythonDir $sitePackages
    }

    Write-Step "Code de l'application (liste blanche)"
    Copy-Tracked $AppFiles $stage
    Copy-Tracked @("packaging/NovaCompte.bat") $stage "packaging/"
    # The shipped VERSION is the version of the build (what -Version asked, else the one of $Ref).
    [System.IO.File]::WriteAllText((Join-Path $stage "VERSION"), "$Version`n", (New-Object System.Text.ASCIIEncoding))

    # The Claude Desktop extension, ready to install: Options > Assistants IA shows it in the
    # file explorer. Built by the staged Python from the staged code (-B: no __pycache__ in backend).
    Write-Step "Extension Claude Desktop"
    Invoke-Checked "extension Claude Desktop" {
        & (Join-Path $pythonDir "python.exe") -B -m backend.mcp.desktop_extension (Join-Path $stage "Claude Desktop")
    }

    # The Java runtime of the Money import, before the blank check: it covers what the installer ships.
    Add-MoneyRuntime $stage

    # What pip has just installed is what the licence page describes: same packages, same versions.
    Write-Step "Licences des bibliothèques"
    Invoke-Checked "contrôle des licences" {
        & $Python (Join-Path $PSScriptRoot "third_party.py") --check --site-packages $sitePackages
    }

    Assert-Clean $stage

    New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
    $zip = Join-Path $DistDir "NovaCompte-$Version.zip"
    Write-Step "Archive $zip"
    New-ZipFromFolder $stage $zip
    Assert-Archive $zip

    $iscc = Find-Iscc
    if (-not $iscc) {
        Write-Host ""
        Write-Host "Inno Setup introuvable : seul le zip est construit. Pour le Setup.exe : winget install JRSoftware.InnoSetup" -ForegroundColor Yellow
        return
    }
    Write-Step "Installateur ($iscc)"
    $numeric = ($Version -split "-")[0]
    Invoke-Checked "ISCC" {
        & $iscc /Q "/DAppVersion=$Version" "/DNumericVersion=$numeric" "/DSourceDir=$stage" "/DOutputDir=$DistDir" `
            (Join-Path $PSScriptRoot "newmoney.iss")
    }
    Write-Sha256 (Join-Path $DistDir "NovaCompte-Setup-$Version.exe")
}

function Get-MoneyRuntimeFolder {
    # The folder holding jdk\ and lib\*.jar: -MoneyRuntime, else tools\mny\.runtime of this checkout.
    if ($MoneyRuntime) { return $MoneyRuntime }
    return (Join-Path $RepoRoot "tools\mny\.runtime")
}

function Assert-MoneyRuntime {
    # Fail early, with a clear message, when the JDK or one of the three libraries is missing: every
    # build ships the Money runtime. Returns the JDK folder and the library files.
    $runtime = Get-MoneyRuntimeFolder
    $jdk = Join-Path $runtime "jdk"
    foreach ($required in @("bin\javac.exe", "bin\jar.exe", "bin\jlink.exe", "jmods")) {
        if (-not (Test-Path -LiteralPath (Join-Path $jdk $required))) {
            throw "JDK incomplet : $(Join-Path $jdk $required) introuvable (voir tools\mny\README.md, ou -MoneyRuntime)."
        }
    }
    # licenses\Temurin-NOTICE.txt is always shipped (packaging\licenses\NOTICE.txt says so).
    if (-not (Test-Path -LiteralPath (Join-Path $jdk "NOTICE"))) {
        throw "JDK incomplet : $(Join-Path $jdk "NOTICE") introuvable (texte de licence livré avec l'application)."
    }
    $jars = @(Get-ChildItem -LiteralPath (Join-Path $runtime "lib") -Filter *.jar -ErrorAction SilentlyContinue)
    foreach ($library in @("jackcess-[0-9]*.jar", "jackcess-encrypt-*.jar", "bcprov-*.jar")) {
        if (-not ($jars | Where-Object { $_.Name -like $library })) { throw "Bibliothèque $library introuvable dans $runtime\lib." }
    }
    return @{ Jdk = $jdk; Jars = $jars }
}

function Add-MoneyRuntime([string]$Stage) {
    # Add the Java runtime of the Money import to the staged application, in the layout that
    # backend/services/mny_extract.find_runtime reads: money\jre (jlink), money\lib\*.jar,
    # money\MnyExtract.jar, and licenses\ at the application root. MnyExtract is compiled from the
    # exported commit, like the rest of the application.
    $found = Assert-MoneyRuntime
    $jdk = $found.Jdk
    $jars = $found.Jars
    $classPath = ($jars | ForEach-Object FullName) -join ";"
    $classes = Join-Path $BuildDir "mny-classes"
    Reset-Folder $classes
    $money = Join-Path $Stage "money"
    New-Item -ItemType Directory -Force -Path (Join-Path $money "lib") | Out-Null

    Write-Step "Java de la reprise Money"
    $source = @(Get-TrackedFiles @($MoneyToolSource))
    Invoke-Checked "javac" {
        & (Join-Path $jdk "bin\javac.exe") --release 21 -encoding UTF-8 -cp $classPath -d $classes (Join-Path $SourceRoot $source[0])
    }
    Invoke-Checked "jar" {
        & (Join-Path $jdk "bin\jar.exe") --create --file (Join-Path $money "MnyExtract.jar") -C $classes .
    }
    Invoke-Checked "jlink" {
        & (Join-Path $jdk "bin\jlink.exe") --module-path (Join-Path $jdk "jmods") --add-modules $JreModules `
            --include-locales=en,fr --strip-debug --no-header-files --no-man-pages --compress=zip-6 `
            --output (Join-Path $money "jre")
    }
    foreach ($jar in $jars) { Copy-Item -LiteralPath $jar.FullName -Destination (Join-Path $money "lib") }

    $licenses = Join-Path $Stage "licenses"
    New-Item -ItemType Directory -Force -Path $licenses | Out-Null
    Copy-Tracked @($MoneyLicenses) $licenses "packaging/licenses/"
    $notice = Join-Path $jdk "NOTICE"
    if (-not (Test-Path -LiteralPath $notice)) { throw "JDK incomplet : $notice introuvable." }
    Copy-Item -LiteralPath $notice -Destination (Join-Path $licenses "Temurin-NOTICE.txt")
}

# Dot-sourced (". .\build.ps1", tests/test_packaging.py), the script only defines its functions.
if ($MyInvocation.InvocationName -ne ".") {
    if (-not $Python) { $Python = Join-Path $RepoRoot ".venv\Scripts\python.exe" }
    if (-not (Test-Path -LiteralPath $Python)) { throw "Python du venv introuvable : $Python (option -Python)." }
    $venvVersion = (& $Python -c "import platform, struct; print(platform.python_version(), struct.calcsize('P') * 8)").Trim()
    if ($venvVersion -ne "$PythonVersion 64") {
        throw "Le venv est en Python $venvVersion ; le Python embarqué est $PythonVersion 64 bits. Mettez à jour `$PythonVersion et son empreinte."
    }
    # No JDK, no build: checked before the long steps (download, pip), the Money runtime is in every build.
    Assert-MoneyRuntime | Out-Null
    New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null

    # Everything the build ships comes from commit $Ref (backlog C-137), the build tools excepted
    # (check_clean.py, newmoney.iss: read from this checkout).
    $shipped = $AppFiles + @("packaging/NovaCompte.bat", $MoneyToolSource, $MoneyLicenses)
    Export-Source $shipped
    Write-UncommittedWarning $shipped
    $Version = Resolve-BuildVersion $Version
    $DistDir = Get-DistDir $OutDir $Version
    Write-Host "Version construite : $Version"

    Build-App $Version
    if ($Version -match '-beta') { $DistDir = Move-BetaToCheckout $DistDir $Version }

    # Marker of the last built exe: local tag deploye/exe, moved at each build, never pushed
    # (git log deploye/exe..main lists what the installed build lacks). Never fails the build.
    try {
        $builtCommit = (& git -C $RepoRoot rev-parse "$Ref^{commit}").Trim()
        & git -C $RepoRoot tag -f -a deploye/exe -m "$Version, construit le $(Get-Date -Format 'dd/MM/yyyy')" $builtCommit | Out-Null
    } catch { Write-Host "Repère deploye/exe non posé : $_" -ForegroundColor Yellow }

    Write-Host ""
    Write-Host "Construction terminée : $DistDir" -ForegroundColor Green
}
