@echo off
cd /d "%~dp0"
.\.venv\Scripts\python.exe promo_cli.py --once --show-all
pause
