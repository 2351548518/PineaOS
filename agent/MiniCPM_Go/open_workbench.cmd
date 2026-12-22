@echo off
cd /d "%~dp0"
python -B tools\desktop.py --allow-pc "%~dp0app"
pause
