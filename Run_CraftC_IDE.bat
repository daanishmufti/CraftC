@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_toolchain.ps1"
if errorlevel 1 (
    echo Toolchain setup failed.
    pause
    exit /b 1
)
where py >nul 2>nul && (set PY=py) || (set PY=python)
echo Starting CraftC IDE...
%PY% ui\gui.py
if errorlevel 1 pause
