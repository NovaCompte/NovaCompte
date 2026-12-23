@echo off
rem Stops then starts the NovaCompte server.
call "%~dp0stop.bat"
if errorlevel 1 (
    echo Redemarrage annule.
    pause
    exit /b 1
)
call "%~dp0start.bat" %1
