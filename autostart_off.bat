@echo off
rem Share Sathi ko hamesha ke liye band karo: is file par double-click karo.
rem Ye autostart hatata hai, "Allow wake timers" wapas pehle jaisa karta hai,
rem aur app band karta hai. Dobara chalana ho to start.bat chalao.
setlocal
cd /d "%~dp0"
title Share Sathi autostart band

if not exist ".venv\Scripts\python.exe" goto not_installed

".venv\Scripts\python.exe" -m sharesathi --autostart off
set "RESULT=%errorlevel%"
echo.
pause
exit /b %RESULT%

:not_installed
echo.
echo Share Sathi ka .venv folder nahi mila.
echo Pehle start.bat ek baar chalao, phir autostart_off.bat dobara chalao.
echo.
pause
exit /b 1
