@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === PC Agent setup ===
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || goto :err
echo.
echo === Downloading the model (about 6.6 GB) ===
ollama pull qwen3.5:9b || echo Failed: install Ollama from ollama.com (or: winget install Ollama.Ollama) and run setup.bat again.
echo.
echo Done. Now run start.bat
pause
exit /b 0
:err
echo Setup failed. Make sure Python 3.11+ is installed and added to PATH.
pause
exit /b 1
