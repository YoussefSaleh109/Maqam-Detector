#!/bin/bash
# Build "Maqam Detector.exe" (Windows, one file) on a Linux server with wine.
#
# One-time setup in $B (default ~/maqam-winbuild):
#   wine11/   portable Wine 11 (github.com/Kron4ek/Wine-Builds, wine-11.0-amd64-wow64.tar.xz); Ubuntu's wine 6 is too old
#   py/       Windows Python 3.11 from nuget.org/packages/python (unzipped .nupkg)
#             then: wpy -m pip install numpy onnxruntime "PySide6==6.8.3" yt-dlp yt-dlp-ejs imageio-ffmpeg pyinstaller
#             (PySide6 6.9+ needs Windows' icuuc.dll, which wine does not have; 6.8 LTS works the same for this app)
#   deno/deno.exe  from github.com/denoland/deno releases (YouTube needs a JavaScript runtime)
#   Wine-only workarounds, they do not change the exe:
#     - py/tools/qt.conf with "[Paths]" "Prefix = Lib/site-packages/PySide6" (Qt finds its plugins)
#     - copy PySide6's shiboken6/shiboken6.abi3.dll into py/tools/
#     - in PyInstaller/isolated/_parent.py use close_fds=False instead of the handle_list STARTUPINFO
#     - wine reg add 'HKCU\Software\Wine\Drivers' /v Audio /d "" (no sound card on a server)
# Check a build: wine "dist/Maqam Detector.exe" --check song.mp3 result.json
set -e
B=${B:-$HOME/maqam-winbuild}
SRC=$(cd "$(dirname "$0")/.." && pwd)
export WINEPREFIX=$B/prefix WINEDEBUG=-all
W() { echo "Z:${1//\//\\}"; }
wpy() { script -qec "$B/wine11/bin/wine $B/py/tools/python.exe $(printf ' %q' "$@")" /dev/null </dev/null; }
SP=$B/py/tools/Lib/site-packages/PySide6
# Qt's audio plugin needs these FFmpeg DLLs; wine's dependency scan misses them, so they are listed by hand
FF=""
for d in avcodec-61 avformat-61 avutil-59 swresample-5 swscale-8; do FF="$FF --add-binary $(W $SP/$d.dll);."; done
cd "$B"
wpy -m PyInstaller --noconfirm --clean --onefile --windowed --name "Maqam Detector" \
  --icon "$(W $SRC/packaging/icon.ico)" \
  --distpath "$(W $B/dist)" --workpath "$(W $B/build)" --specpath "$(W $B/spec)" --paths "$(W $SRC)" \
  --add-data "$(W $SRC/maqam_detector/model.json);maqam_detector" \
  --add-data "$(W $SRC/maqam_detector/crepe-tiny.onnx);maqam_detector" \
  --add-data "$(W $SRC/maqam_detector/fonts);maqam_detector/fonts" \
  --add-data "$(W $SRC/packaging/icon.ico);maqam_detector" \
  --add-binary "$(W $B/deno/deno.exe);deno" \
  --add-binary "$(W $B/py/tools/Lib/site-packages/shiboken6/shiboken6.abi3.dll);." $FF \
  --collect-data yt_dlp_ejs --collect-data imageio_ffmpeg --collect-binaries imageio_ffmpeg \
  --collect-binaries onnxruntime --collect-binaries shiboken6 \
  --exclude-module torch --exclude-module torchcrepe --exclude-module tkinter \
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtPdf \
  "$(W $SRC/app.py)" | tail -3
ls -la "$B/dist/"
