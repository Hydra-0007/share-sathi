@echo off
rem Share Sathi ko band karo: is file par double-click karo.
setlocal
cd /d "%~dp0"
title Share Sathi band kar raha hai

if not exist ".venv\Scripts\python.exe" goto not_installed

".venv\Scripts\python.exe" -m sharesathi --stop
if errorlevel 1 goto failed

echo.
echo Ye window 5 second me apne aap band ho jayegi.
timeout /t 5 /nobreak >nul
exit /b 0

:not_installed
echo.
echo Share Sathi abhi install nahi hua (.venv folder nahi mila).
echo Pehle start.bat chalao. Ya agar app chal raha hai, to uski kaali window khud band kar do.
echo.
pause
exit /b 1

:failed
echo.
pause
exit /b 1
