@echo off
setlocal
cd /d "%~dp0"
title CEREBRO
set "CEREBRO_STARTER=1"

if not exist "cerebro.py" goto not_unzipped

rem ---- find Python 3.10 or newer ----
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
if not defined PY goto get_python
:have_python

rem ---- ffmpeg, for videos that stream in pieces (it works without, those videos are then listed) ----
set "PATH=%PATH%;%LOCALAPPDATA%\Microsoft\WinGet\Links"
where ffmpeg >nul 2>nul
if not errorlevel 1 goto have_ffmpeg
where winget >nul 2>nul
if errorlevel 1 goto have_ffmpeg
echo Getting ffmpeg (for the site's own videos) - one time only...
winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements --silent >nul 2>nul
:have_ffmpeg

rem ---- first time only: the parts it needs ----
%PY% -c "import playwright, requests, markdownify, PIL, yt_dlp" >nul 2>nul
if not errorlevel 1 goto have_parts
echo Getting things ready - the first time this takes a few minutes...
%PY% -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto pip_failed
:have_parts
%PY% -m playwright install chromium
if errorlevel 1 goto browser_failed
echo.

rem ---- run it: it asks its questions itself ----
%PY% cerebro.py %*
if errorlevel 1 goto crashed
echo.
echo  Finished for now. You can close this window.
echo.
pause
exit /b 0

:crashed
echo.
echo  The agent stopped because of an error - the message is just above.
echo  Everything so far is kept: double-click start_windows.bat again to continue.
echo  If it keeps happening, send the file log.txt from the _agent_state folder
echo  inside your save folder.
echo.
pause
exit /b 1

:not_unzipped
echo.
echo  This is running from inside the ZIP file, so the program can't be found.
echo  Right-click the CEREBRO ZIP file, choose "Extract All", open the new folder,
echo  and double-click start_windows.bat in there.
echo.
pause
exit /b 1

:get_python
rem ---- no Python yet: get it with Windows' own installer (winget), then carry on ----
where winget >nul 2>nul
if errorlevel 1 goto no_python
echo Python is not installed yet - getting it now (one time only, a few minutes)...
winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements --silent
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
if not defined PY py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY goto no_python
goto have_python

:no_python
echo.
echo  Python is not installed yet (or it is older than version 3.10), and it
echo  couldn't be installed automatically on this computer.
echo.
echo  1. Open https://www.python.org/downloads/ and click the big yellow Download button.
echo  2. Run the installer. On its first screen, TICK the box "Add python.exe to PATH",
echo     then click "Install Now".
echo  3. When it has finished, double-click start_windows.bat again.
echo.
pause
exit /b 1

:pip_failed
echo.
echo  Couldn't download the parts it needs. Check the internet connection and
echo  double-click start_windows.bat again.
echo.
pause
exit /b 1

:browser_failed
echo.
echo  Couldn't download the browser it uses. Check the internet connection and
echo  double-click start_windows.bat again.
echo.
pause
exit /b 1
