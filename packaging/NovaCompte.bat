@echo off
rem Starts NovaCompte from the unzipped folder, without a console (the installer makes shortcuts instead).
cd /d "%~dp0"
start "" "%~dp0python\pythonw.exe" "%~dp0launcher\newmoney_launcher.py"
