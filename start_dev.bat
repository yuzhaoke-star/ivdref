@echo off
setlocal
REM One-click start for the local dev environment:
REM   1) make sure Docker engine is running (launches Docker Desktop if needed)
REM   2) start the PostgreSQL container and wait until it is healthy
REM   3) start the FastAPI server and open the browser
REM Keep this file ASCII-only (cmd.exe garbles non-ASCII text).
REM Usage: double-click this file, or run start_dev.bat in a terminal.

cd /d "%~dp0"

echo [1/3] Checking Docker engine...
docker info >nul 2>&1
if errorlevel 1 goto start_docker
goto engine_ok

:start_docker
echo Docker engine is not running. Starting Docker Desktop...
if not exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
    echo Could not find Docker Desktop.exe under "%ProgramFiles%\Docker\Docker".
    echo Start Docker Desktop manually, then run this file again.
    pause
    exit /b 1
)
start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
echo Waiting for Docker engine, this can take 1-2 minutes...
set /a tries=0
:wait_engine
docker info >nul 2>&1
if not errorlevel 1 goto engine_ok
set /a tries+=1
if %tries% geq 90 goto engine_timeout
timeout /t 2 /nobreak >nul
goto wait_engine

:engine_timeout
echo Docker engine did not become ready in time.
echo Open Docker Desktop, check its window for errors, then run this file again.
pause
exit /b 1

:engine_ok
echo [2/3] Starting PostgreSQL container...
docker compose up -d
if errorlevel 1 goto compose_failed
set /a tries=0
:wait_db
docker inspect --format "{{.State.Health.Status}}" ivdref-db 2>nul | findstr /i "healthy" >nul
if not errorlevel 1 goto db_ok
set /a tries+=1
if %tries% geq 60 goto db_timeout
timeout /t 2 /nobreak >nul
goto wait_db

:db_timeout
echo Database container did not become healthy in time. Run "docker ps" and check.
pause
exit /b 1

:compose_failed
echo Failed to start the database container. Run "docker ps" and check.
pause
exit /b 1

:db_ok
python -c "import uvicorn" >nul 2>&1
if not errorlevel 1 goto api_ok
echo.
echo [ERROR] The "python" in this window cannot import uvicorn.
echo Current python:
python -c "import sys; print(sys.executable)"
echo Fix: run the following once, then run this file again:
echo   python -m pip install -r requirements.txt
echo.
pause
exit /b 1

:api_ok
echo [3/3] Starting API server...
echo.
echo   Web UI : http://127.0.0.1:8000/
echo   API doc: http://127.0.0.1:8000/docs
echo.
echo Keep this window open while you use the app. Press Ctrl+C to stop.
echo.
start "" /min cmd /c "ping -n 4 127.0.0.1 >nul & start http://127.0.0.1:8000/"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
pause
