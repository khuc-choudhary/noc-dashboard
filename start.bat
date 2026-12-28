@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo First run: creating the environment. This takes a minute.
    python -m venv .venv || goto failed
)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || goto failed
".venv\Scripts\python.exe" app.py
goto end
:failed
echo.
echo Setup failed. Check that Python is installed and you are online, then try again.
pause
:end
