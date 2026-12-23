@echo off
cd /d "%~dp0"
echo Installing Maqam Detector (first time takes a few minutes)...
where py >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Get it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
py -3 -m venv .venv || goto :fail
.venv\Scripts\python -m pip install --upgrade pip || goto :fail
.venv\Scripts\python -m pip install -r requirements.txt || goto :fail
echo.
echo Done. Double-click run.bat to open the app.
pause
exit /b 0
:fail
echo Install failed. Send a screenshot of this window.
pause
exit /b 1
