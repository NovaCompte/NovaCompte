@echo off
setlocal

rem Optional first argument: listen address. Default 127.0.0.1 (this PC only).
rem Use "start.bat 0.0.0.0" to reach the server from other devices on the local network.
set "LISTEN_HOST=%~1"
if "%LISTEN_HOST%"=="" set "LISTEN_HOST=127.0.0.1"

cd /d "%~dp0"

if not exist ".venv" (
    echo Creating virtual environment...
    python -m venv .venv
)

call ".venv\Scripts\activate.bat"

echo Installing dependencies...
pip install -q -r requirements.txt -c constraints.txt

rem Refuse to start when NovaCompte already runs (launcher or another start.bat): same mutex.
python -m launcher.instance
if errorlevel 1 (
    pause
    exit /b 1
)

start "" http://127.0.0.1:8000

echo Starting NovaCompte server on %LISTEN_HOST%:8000 ...
if not "%LISTEN_HOST%"=="127.0.0.1" echo WARNING: network mode. A password protects the data, but traffic is not encrypted (HTTP).
rem backend.serve is uvicorn with its server registered, so NovaCompte can stop itself cleanly.
python -m backend.serve --host %LISTEN_HOST% --port 8000
rem 3 startup failure, 4 NovaCompte already runs, 5 port in use: keep the message on screen.
if errorlevel 3 pause
