@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Electrical Facility Manager v1.3.0
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

if exist "%~dp0python\python.exe" goto :use_bundled
where python >nul 2>nul
if not errorlevel 1 goto :use_python
where py >nul 2>nul
if not errorlevel 1 goto :use_py
goto :nopython

:use_bundled
"%~dp0python\python.exe" server.py --open
goto :done

:use_python
python server.py --open
goto :done

:use_py
py -3 server.py --open
goto :done

:nopython
echo.
echo [ERROR] Python 3 not found. Please extract the zip file completely first.
echo.
pause
exit /b 1

:done
echo.
pause
exit /b 0
