@echo off
REM Start the local dev environment: database container + API server.
REM Keep this file ASCII-only (cmd.exe garbles non-ASCII text).
REM Usage: double-click this file, or run start_dev.bat in a terminal.

cd /d "%~dp0"

echo [1/2] Starting PostgreSQL container...
docker compose up -d
if errorlevel 1 (
    echo.
    echo Docker is not running. Start Docker Desktop first, wait until it is ready, then run this again.
    pause
    exit /b 1
)

echo.
echo [2/2] Starting API server with hot reload...
echo When you see "Application startup complete", open: http://127.0.0.1:8000/docs
echo Press Ctrl+C to stop.
echo.
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
