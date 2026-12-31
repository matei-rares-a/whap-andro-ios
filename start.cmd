@echo off
rem Double-click to install what is needed (first run only) and open the app.
setlocal
cd /d "%~dp0"

set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY python --version >nul 2>&1 && set "PY=python"
if not defined PY (
    echo Python 3.10 or newer is needed. Install it from https://www.python.org/downloads/ and run this file again.
    goto failed
)
%PY% -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
    echo Python 3.10 or newer with tkinter is needed. Install it from https://www.python.org/downloads/ and run this file again.
    goto failed
)

if not exist ".venv\Scripts\python.exe" (
    echo Preparing the first run...
    %PY% -m venv .venv || goto failed
)

rem Install again only when a requirements file has changed since the last successful install.
copy /b requirements.txt + requirements-iphone.txt ".venv\wanted.txt" >nul || goto failed
fc /b ".venv\wanted.txt" ".venv\installed.txt" >nul 2>&1
if errorlevel 1 (
    echo Downloading the needed packages. This can take a few minutes...
    ".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt -r requirements-iphone.txt || goto failed
    copy /y ".venv\wanted.txt" ".venv\installed.txt" >nul || goto failed
)

start "" ".venv\Scripts\pythonw.exe" app.py
exit /b 0

:failed
echo.
echo The app could not be started. See the message above.
pause
exit /b 1
