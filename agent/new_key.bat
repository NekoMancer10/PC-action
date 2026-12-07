@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Creating a new access key. All paired phones will have to scan the QR again.
call .venv\Scripts\activate.bat
python agent.py --new-key
pause
