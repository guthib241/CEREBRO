@echo off
rem Puts the Vimeo / YouTube videos you downloaded into your offline copy.
rem Put the files in SiteBackup\Files\Videos\Streamed videos first (see the note in that folder).
cd /d "%~dp0"
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
if not defined PY (echo Python is not installed - run start_windows.bat once first. & pause & exit /b 1)
%PY% cerebro.py --add-videos %*
