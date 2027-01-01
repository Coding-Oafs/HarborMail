@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title Harbor Mail
echo Starting Harbor Mail...
echo Keep this window open while using the client.
echo.

set "MODE="
if /i "%~1"=="phone" set "MODE=--phone"
if /i "%~1"=="startup-phone" set "MODE=--phone --remember-phone"
rem Check for a usable Python version (not just a Windows Store alias).
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
    if not errorlevel 1 goto launch_py
)
if exist "%USERPROFILE%\anaconda3\python.exe" (
    "%USERPROFILE%\anaconda3\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
    if not errorlevel 1 goto launch_conda
)
where python >nul 2>&1
if not errorlevel 1 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
    if not errorlevel 1 goto launch_path
)
echo Python 3.11 or later was not found.
echo Install Python from python.org or use a current Anaconda environment.
pause
exit /b 1

:launch_py
py -3 "%~dp0app.py" --data-dir "%~dp0.maildata" %MODE%
goto done

:launch_conda
"%USERPROFILE%\anaconda3\python.exe" "%~dp0app.py" --data-dir "%~dp0.maildata" %MODE%
goto done

:launch_path
python "%~dp0app.py" --data-dir "%~dp0.maildata" %MODE%

:done
if errorlevel 1 (
    echo.
    echo Harbor Mail stopped with an error. See the message above.
    pause
    exit /b 1
)
exit /b 0
