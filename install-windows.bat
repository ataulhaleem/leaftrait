@echo off
rem LeafTrait installer for Windows: double-click this file.
rem Installs everything into a ".venv" folder next to this file and puts a LeafTrait icon on the desktop.
setlocal
cd /d "%~dp0"
title LeafTrait installer
echo.
echo  Installing LeafTrait in "%cd%"
echo.

rem 1. Find Python 3.12 or 3.11 (needed for label reading); install 3.12 if missing
set "PY="
py -3.12 -c "import sys" >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3.11 -c "import sys" >nul 2>&1 && set "PY=py -3.11"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY (
  echo  Python 3.12 was not found. Installing it now with winget ...
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)
if not defined PY (
  echo.
  echo  Could not install Python automatically.
  echo  Install Python 3.12 from https://www.python.org/downloads/windows/
  echo  then double-click this file again.
  start "" "https://www.python.org/downloads/windows/"
  goto :fail
)
echo  Using %PY%

rem 2. Private environment with all dependencies
%PY% -m venv .venv || goto :fail
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :fail
".venv\Scripts\python.exe" -m pip install ".[ocr]" || goto :fail

rem 3. Launcher next to this file, and a shortcut to it on the desktop
> "LeafTrait.bat" (
  echo @echo off
  echo cd /d "%%~dp0"
  echo echo Starting LeafTrait. Your browser opens in a moment; close this window to stop LeafTrait.
  echo ".venv\Scripts\leaftrait-app.exe"
)
if not defined LEAFTRAIT_NO_SHORTCUT powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\LeafTrait.lnk'); $s.TargetPath='%cd%\LeafTrait.bat'; $s.WorkingDirectory='%cd%'; $s.Save()"

echo.
echo  Done. Start LeafTrait with the LeafTrait icon on your desktop
echo  (or LeafTrait.bat in this folder).
echo.
pause
exit /b 0

:fail
echo.
echo  Installation did not finish. See the messages above.
pause
exit /b 1
