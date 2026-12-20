@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Electrical Facility Manager - Stop Server
if not exist "data\server.pid" goto :nopid
set "PID="
for /f "usebackq delims=" %%P in ("data\server.pid") do set "PID=%%P"
if not defined PID goto :badpid
echo %PID%| findstr /r "^[0-9][0-9]*$" >nul
if errorlevel 1 goto :badpid
taskkill /PID %PID% /F >nul 2>nul
if errorlevel 1 goto :notrunning
echo [OK] Server stopped. (PID %PID%)
del /f /q "data\server.pid" >nul 2>nul
goto :done
:notrunning
echo [INFO] Server process (PID %PID%) was not running. Removing stale pid file.
del /f /q "data\server.pid" >nul 2>nul
goto :done
:nopid
echo [INFO] data\server.pid not found. The server does not seem to be running.
goto :done
:badpid
echo [ERROR] data\server.pid is invalid. Removing it.
del /f /q "data\server.pid" >nul 2>nul
:done
echo.
pause
exit /b 0
