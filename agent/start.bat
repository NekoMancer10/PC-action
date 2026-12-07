@echo off
chcp 65001 >nul
cd /d "%~dp0"
call .venv\Scripts\activate.bat
:loop
python agent.py
if %errorlevel%==3 goto loop
pause
