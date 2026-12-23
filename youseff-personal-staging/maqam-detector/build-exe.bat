@echo off
rem Makes "dist\Maqam Detector.exe" (one file, no install needed). Run install.bat first.
rem For YouTube links put deno.exe (https://deno.com) in packaging\deno\ before building.
cd /d "%~dp0"
.venv\Scripts\python -m pip install pyinstaller yt-dlp-ejs || exit /b 1
set DENO=
if exist packaging\deno\deno.exe set DENO=--add-binary "packaging\deno\deno.exe;deno"
.venv\Scripts\pyinstaller --noconfirm --onefile --windowed --name "Maqam Detector" --icon packaging\icon.ico ^
  --add-data "maqam_detector\model.json;maqam_detector" --add-data "maqam_detector\crepe-tiny.onnx;maqam_detector" ^
  --add-data "maqam_detector\fonts;maqam_detector\fonts" --add-data "packaging\icon.ico;maqam_detector" ^
  --collect-data yt_dlp_ejs --collect-data imageio_ffmpeg --collect-binaries imageio_ffmpeg %DENO% app.py
echo.
echo The app is dist\Maqam Detector.exe
pause
