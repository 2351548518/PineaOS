@echo off
setlocal
cd /d "%~dp0"
python -I -B -X utf8 "%~dp0tools\community.py"
if errorlevel 1 pause
