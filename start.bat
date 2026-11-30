@echo off
setlocal
rem Start all A2X services, each in its own window.
rem Usage: start.bat          start and open the browser
rem        start.bat nobrowser
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. See README.md for first-time setup.
    pause
    exit /b 1
)
if not exist "frontend\node_modules" (
    echo [ERROR] frontend\node_modules not found. Run "npm install" in frontend.
    pause
    exit /b 1
)

set "PY=.venv\Scripts\python.exe -m uvicorn"
rem Portal API port. 8000 is used by another program on this PC.
rem If you change it, also change GOOGLE_REDIRECT_URI in .env and stop.bat.
set "API_PORT=8001"
set "API_PROXY_TARGET=http://localhost:%API_PORT%"
set "PORTAL_PUBLIC_URL=http://localhost:%API_PORT%"

call :run 8200 "A2X mock MCP 8200" "%PY% src.tools.mock_master.server:app --port 8200"
call :run 8100 "A2X MCP runtime 8100" "%PY% src.converter.server:app --port 8100"
call :run %API_PORT% "A2X portal API %API_PORT%" "%PY% src.main:app --reload --reload-dir src --port %API_PORT%"

cd frontend
call :run 5173 "A2X web 5173" "npm run dev"
cd ..

echo.
echo Home (proposal): http://localhost:5173
echo Portal: http://localhost:5173/portal/
echo Stop all services with stop.bat
if /i "%~1"=="nobrowser" exit /b 0

rem Give the servers a moment before opening the browser.
timeout /t 5 /nobreak >nul
start "" http://localhost:5173
exit /b 0

rem %1 = port, %2 = window title, %3 = command
:run
netstat -ano | findstr /r /c:":%1 .*LISTENING" >nul
if not errorlevel 1 (
    echo [SKIP] %~2 - port %1 is already in use
    exit /b 0
)
echo [START] %~2
rem A2X_SERVICE is the marker stop.bat uses to find these windows.
start "%~2" cmd /k "set A2X_SERVICE=1&& %~3"
exit /b 0
