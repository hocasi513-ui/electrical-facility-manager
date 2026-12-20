@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title 전기 설비 관리 시스템 v1.2
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PYEXE="
set "PYARG="

rem 1) 패키지에 함께 들어 있는 Windows용 Python (설치 불필요)
if exist "%~dp0python\python.exe" (
    set "PYEXE=%~dp0python\python.exe"
    goto :run
)

rem 2) 시스템에 설치된 python
where python >nul 2>nul
if not errorlevel 1 (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PYEXE=python"
        goto :run
    )
)

rem 3) Python 런처 (py -3)
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PYEXE=py"
        set "PYARG=-3"
        goto :run
    )
)
goto :nopython

:run
echo.
echo  [전기 설비 관리 시스템] 서버를 시작합니다. 잠시만 기다려 주세요...
echo  * 이 검은 창을 닫으면 서버(와 동료들의 접속)가 종료됩니다.
echo  * 브라우저가 자동으로 열리지 않으면 http://localhost:8080 을 직접 입력하세요.
echo.
if "%PYARG%"=="" (
    "%PYEXE%" server.py --open
) else (
    "%PYEXE%" %PYARG% server.py --open
)
if errorlevel 1 (
    echo.
    echo  [안내] 서버가 비정상 종료되었습니다. 위 오류 메시지를 확인한 뒤 다시 실행해 주세요.
)
echo.
pause
exit /b 0

:nopython
echo.
echo  ============================================================
echo   Python 3 를 찾을 수 없습니다.
echo  ============================================================
echo.
echo  이 폴더 안의 python 폴더가 지워졌거나 손상되었습니다.
echo  해결 방법:
echo    1) 받은 압축 파일을 다시 풀어 python 폴더를 복원하세요.
echo    2) 또는 https://www.python.org/downloads/ 에서 Python 3.10 이상을
echo       설치할 때 "Add python.exe to PATH"를 체크하세요.
echo.
pause
exit /b 1
