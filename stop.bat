@echo off
rem Stops the NovaCompte server listening on port 8000 (any version, launcher included).
rem Usage: stop.bat [port]
setlocal EnableDelayedExpansion

set "PORT=%~1"
if "%PORT%"=="" set "PORT=8000"

set "FOUND="
set "FAILED="
for /f "tokens=5" %%P in ('netstat -ano -p tcp ^| findstr /r /c:":%PORT% .*LISTENING"') do (
    if not "%%P"=="0" if not defined SEEN_%%P (
        set "SEEN_%%P=1"
        set "FOUND=1"
        call :stop_pid %%P
        if errorlevel 1 set "FAILED=1"
    )
)

if not defined FOUND (
    echo NovaCompte ne tourne pas sur le port %PORT%.
    exit /b 0
)
if defined FAILED exit /b 1

rem Wait up to 10 seconds for the port to be released.
for /l %%i in (1,1,10) do (
    netstat -ano -p tcp | findstr /r /c:":%PORT% .*LISTENING" >nul
    if errorlevel 1 goto :released
    ping -n 2 127.0.0.1 >nul
)
echo Le port %PORT% est toujours occupe.
exit /b 1

:released
echo NovaCompte est arrete.
exit /b 0

:stop_pid
rem Only stop the process if its command line runs NovaCompte: uvicorn backend.main:app (before 2.1),
rem python -m backend.serve (start.bat) or the launcher newmoney_launcher.py.
powershell -NoProfile -Command "$c = (Get-CimInstance Win32_Process -Filter 'ProcessId = %1').CommandLine; if ($c -like '*backend.main:app*' -or $c -like '*backend.serve*' -or $c -like '*newmoney_launcher*') { exit 0 } else { exit 1 }"
if errorlevel 1 goto :not_ours
taskkill /PID %1 /T /F >nul 2>&1
echo Arret du serveur NovaCompte, PID %1.
exit /b 0

:not_ours
echo Le port %PORT% est utilise par un autre programme, PID %1 : rien n'a ete arrete.
exit /b 1
