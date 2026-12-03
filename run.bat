@echo off
rem OpenPhotos ^| Maintainer: OpenPhotos contributors ^| Updated: 2026-12-03
rem Start the local library using an installed Python 3 interpreter.
setlocal
title OpenPhotos - Your local photo library
cd /d "%~dp0"

set "PY="
py -3 -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul
if not errorlevel 1 (
  set "PY=py -3"
) else (
  python -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo Python 3.10 or newer is required. Install it and enable its launcher or PATH option.
  pause
  exit /b 1
)

echo.
echo   OpenPhotos
echo   Starting local photo library at http://127.0.0.1:8765
echo.

%PY% -m pip show Pillow >nul 2>nul
if errorlevel 1 (
  echo Installing the image library ^(Pillow^)...
  %PY% -m pip install -r requirements.txt
  if errorlevel 1 (
    pause
    exit /b 1
  )
)

%PY% app\server.py
if errorlevel 1 pause
