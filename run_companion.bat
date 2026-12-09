@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating local virtual environment...
    python -m venv .venv
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\python.exe -m pip install -r requirements.txt
)
".venv\Scripts\python.exe" hal_app.py %*
if errorlevel 1 (
    echo.
    echo HAL exited with an error. The traceback is above.
    pause
)
