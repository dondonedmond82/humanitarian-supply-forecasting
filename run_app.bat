@echo off
setlocal EnableExtensions
title Supply Chain Monitor

rem ============================================================================
rem  Supply Chain Monitor - launcher for Windows
rem
rem  Double-click this file, or run it from PowerShell / Command Prompt:
rem     run_app.bat            start the dashboard (http://localhost:5006)
rem     run_app.bat refresh    rebuild the synthetic data, then start
rem     run_app.bat users      list user accounts
rem     run_app.bat passwd     change a password (asks for the user name)
rem     run_app.bat test       run the automated tests
rem ============================================================================

pushd "%~dp0"

rem ---------------------------------------------------------------- find Python
set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY (
    where python >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo.
    echo [ERROR] Python was not found. Install Python 3.10 or newer from
    echo         https://www.python.org/downloads/ and tick "Add python.exe to PATH".
    goto :fail
)

rem ----------------------------------------------------- virtual environment
set "VPY=.venv\Scripts\python.exe"

rem A .venv made by a Python that was since updated or removed no longer works: rebuild it
if exist "%VPY%" (
    "%VPY%" -c "import encodings, venv" >nul 2>&1
    if errorlevel 1 (
        echo The Python environment in .venv is broken. Rebuilding it...
        rmdir /s /q ".venv"
    )
)
if not exist "%VPY%" (
    echo Creating the Python environment in .venv ...
    %PY% -m venv .venv || goto :fail
)

if not exist ".venv\installed.txt" (
    echo Installing the requirements (first time only, a few minutes^)...
    "%VPY%" -m pip install --upgrade pip >nul
    "%VPY%" -m pip install -r requirements.txt || goto :fail
    echo done> ".venv\installed.txt"
)

rem ---------------------------------------------------------------- actions
set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=app"

if /i "%ACTION%"=="app"     goto :app
if /i "%ACTION%"=="refresh" goto :refresh
if /i "%ACTION%"=="users"   goto :users
if /i "%ACTION%"=="passwd"  goto :passwd
if /i "%ACTION%"=="test"    goto :test
echo Unknown option "%ACTION%". Use: app, refresh, users, passwd or test.
goto :fail

:refresh
"%VPY%" -m supplychain.pipeline || goto :fail
goto :app

:users
"%VPY%" -m supplychain.users list
goto :done

:passwd
set /p "WHO=User name: "
"%VPY%" -m supplychain.users passwd %WHO%
goto :done

:test
"%VPY%" -m pytest -q || goto :fail
goto :done

:app
echo.
echo Starting the Supply Chain Monitor at http://localhost:5006
echo Keep this window open while you use it. Press Ctrl+C to stop.
echo.
"%VPY%" -m supplychain.serve
goto :done

:fail
popd
echo.
pause
exit /b 1

:done
popd
endlocal
exit /b 0
