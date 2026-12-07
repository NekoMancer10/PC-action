@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Установка PC Agent ===
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || goto :err
echo.
echo === Скачиваю модель (около 6.6 ГБ) ===
ollama pull qwen3.5:9b || echo Не получилось: установите Ollama с ollama.com и запустите setup.bat ещё раз.
echo.
echo Готово. Запускайте start.bat
pause
exit /b 0
:err
echo Ошибка установки. Проверьте, что установлен Python 3.11+.
pause
exit /b 1
