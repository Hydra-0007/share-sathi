@echo off
rem Share Sathi for Windows: double-click this file once. After the first-time
rem setup, the app runs in the background, also after a restart (autostart).
setlocal
cd /d "%~dp0"
title Share Sathi

if not exist "sharesathi\__main__.py" goto not_extracted

rem ---- 1. Find Python 3.11 or newer ----
set "PY="
py -3 -c "import sys; raise SystemExit(sys.version_info < (3, 11))" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    python -c "import sys; raise SystemExit(sys.version_info < (3, 11))" >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY goto no_python

rem ---- 2. First run only: create a private Python environment in .venv ----
if not exist ".venv\Scripts\python.exe" (
    echo Pehli baar setup ho raha hai. Isme 1-2 minute lag sakte hain...
    %PY% -m venv .venv
    if errorlevel 1 goto setup_failed
)

rem ---- 3. Install packages. Runs again only when requirements.txt changes ----
fc /b requirements.txt ".venv\requirements.installed" >nul 2>nul
if errorlevel 1 (
    echo Zaroori packages install ho rahe hain...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto setup_failed
    copy /y requirements.txt ".venv\requirements.installed" >nul
)

rem ---- 4. First time only: connect Telegram. It asks in this window ----
".venv\Scripts\python.exe" -m sharesathi --setup
if %errorlevel% equ 3 goto already_running
if errorlevel 1 goto app_failed

rem ---- 5. Run in the background from now on: at login, and at 8:30 AM on weekdays ----
echo.
".venv\Scripts\python.exe" -m sharesathi --autostart on
if errorlevel 1 goto in_window
echo.
echo Ye window 30 second me apne aap band ho jayegi. Abhi band karni ho to koi bhi key dabao.
timeout /t 30 >nul
exit /b 0

:in_window
rem Autostart is off or did not work: run the app in this window, as before.
echo.
".venv\Scripts\python.exe" -m sharesathi
if %errorlevel% equ 3 goto already_running
if errorlevel 1 goto app_failed
exit /b 0

:already_running
rem The app printed why. Keep the window open so the message can be read.
echo.
pause
exit /b 0

:not_extracted
echo.
echo start.bat ko ZIP ke andar se mat chalao.
echo Pehle ZIP par right-click karke "Extract All" karo, phir nikle hue folder me start.bat chalao.
echo.
pause
exit /b 1

:no_python
echo.
echo Python 3.11 ya usse naya version nahi mila.
echo 1. https://www.python.org/downloads/windows/ se Python 3.14 ka "Windows installer (64-bit)" download karo.
echo 2. Installer ki pehli screen par "Add python.exe to PATH" wala box tick karo, phir Install Now dabao.
echo 3. Install hone ke baad start.bat dobara chalao.
echo.
pause
exit /b 1

:setup_failed
echo.
echo Setup poora nahi hua. Internet connection check karke start.bat dobara chalao.
echo Phir bhi na chale, to is window ka screenshot bhejo.
echo.
pause
exit /b 1

:app_failed
echo.
echo App ruk gaya. Upar wala error dekho, ya data\sharesathi.log file bhejo.
echo.
pause
exit /b 1
