@echo off
rem Share Sathi ka autostart hatao: is file par double-click karo.
rem Iske baad app sirf start.bat se chalega.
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
