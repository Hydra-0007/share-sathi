@echo off
rem Share Sathi ko apne aap chalao: is file par double-click karo.
rem Ye app ko login par, aur Monday se Friday subah 8:30 baje chalata hai.
rem Laptop Sleep me ho to 8:30 baje use jagata hai. Hatane ke liye autostart_off.bat.
setlocal
cd /d "%~dp0"
title Share Sathi autostart

if not exist ".venv\Scripts\python.exe" goto not_installed

".venv\Scripts\python.exe" -m sharesathi --autostart on
set "RESULT=%errorlevel%"
echo.
pause
exit /b %RESULT%

:not_installed
echo.
echo Share Sathi abhi install nahi hua (.venv folder nahi mila).
echo Pehle start.bat chalao aur Telegram setup poora karo. Phir autostart_on.bat chalao.
echo.
pause
exit /b 1
