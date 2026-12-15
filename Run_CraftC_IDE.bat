@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py) || (set PY=python)
echo Installing ply + mcrcon if needed...
%PY% -m pip install --quiet ply mcrcon
echo Starting CraftC IDE...
%PY% ui\gui.py
if errorlevel 1 pause
