@echo off
setlocal EnableDelayedExpansion
rem Start all A2X services, each in its own window.
rem Usage: start.bat                 start + public tunnels (cloudflared quick tunnels) + open browser
rem        start.bat local           start without tunnels (localhost only)
rem        start.bat nobrowser       do not open the browser (can be combined: start.bat local nobrowser)
cd /d "%~dp0"

set "TUNNEL=1"
set "BROWSER=1"
for %%a in (%*) do (
    if /i "%%~a"=="local" set "TUNNEL=0"
    if /i "%%~a"=="nobrowser" set "BROWSER=0"
)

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

rem The portal API reads the tunnel addresses only when it starts.
if "%TUNNEL%"=="1" (
    netstat -ano | findstr /r /c:":%API_PORT% .*LISTENING" >nul
    if not errorlevel 1 (
        echo [WARN] Portal API %API_PORT% is already running, so it will not see the new tunnel addresses.
        echo        Run stop.bat first, then start.bat again.
    )
)

call :run 8200 "A2X mock MCP 8200" "%PY% src.tools.mock_master.server:app --port 8200"
call :run 8100 "A2X MCP runtime 8100" "%PY% src.converter.server:app --port 8100"

if "%TUNNEL%"=="1" (
    call :find_cloudflared
    if not defined CF (
        echo [WARN] cloudflared not found. Starting without tunnels.
        set "TUNNEL=0"
    )
)
if "%TUNNEL%"=="1" (
    call :tunnel 8100 RUNTIME_URL
    call :tunnel 5173 WEB_URL
    if not defined RUNTIME_URL set "TUNNEL=0"
    if not defined WEB_URL set "TUNNEL=0"
    if "!TUNNEL!"=="0" echo [WARN] Could not read a tunnel address. Continuing with localhost only.
)
rem Fixed address: point the Cloudflare worker (a2x.madkeroro.workers.dev) at the new tunnels.
rem Needs CF_API_TOKEN and CF_ACCOUNT_ID in .env; without them the tunnel addresses are used directly.
set "PUBLIC_URL="
if "%TUNNEL%"=="1" (
    for /f "delims=" %%u in ('.venv\Scripts\python.exe scripts\cf_worker_origins.py --api "!WEB_URL!" --runtime "!RUNTIME_URL!"') do set "PUBLIC_URL=%%u"
)
if "%TUNNEL%"=="1" (
    rem Environment variables override .env for the processes started below.
    if defined PUBLIC_URL (
        set "CONVERTER_PUBLIC_URL=!PUBLIC_URL!"
        set "FRONTEND_URL=!PUBLIC_URL!/portal/"
        set "GOOGLE_REDIRECT_URI=!PUBLIC_URL!/api/v1/auth/google/callback"
    ) else (
        set "PUBLIC_URL=!WEB_URL!"
        set "CONVERTER_PUBLIC_URL=!RUNTIME_URL!"
        set "FRONTEND_URL=!WEB_URL!/portal/"
        set "GOOGLE_REDIRECT_URI=!WEB_URL!/api/v1/auth/google/callback"
    )
) else (
    set "CONVERTER_PUBLIC_URL=http://localhost:8100"
)

rem MCP endpoints are stored in the DB, so point them at the current runtime address.
.venv\Scripts\python.exe -m src.converter.endpoints

call :run %API_PORT% "A2X portal API %API_PORT%" "%PY% src.main:app --reload --reload-dir src --port %API_PORT%"

cd frontend
call :run 5173 "A2X web 5173" "npm run dev"
cd ..

echo.
echo Home (proposal): http://localhost:5173
echo Portal:          http://localhost:5173/portal/
if "%TUNNEL%"=="1" (
    echo.
    echo [PUBLIC] Home:        !PUBLIC_URL!
    echo [PUBLIC] Portal:      !PUBLIC_URL!/portal/
    echo [PUBLIC] MCP runtime: !CONVERTER_PUBLIC_URL!/mcp/^<asset id^>
    echo.
    echo [GOOGLE] Authorized redirect URI for Google login: !GOOGLE_REDIRECT_URI!
    if "!PUBLIC_URL!"=="!WEB_URL!" echo          This is a quick-tunnel address and changes every run. Set CF_API_TOKEN / CF_ACCOUNT_ID in .env for a fixed address.
)
echo Stop all services with stop.bat
if "%BROWSER%"=="0" exit /b 0

rem Give the servers a moment before opening the browser.
timeout /t 5 /nobreak >nul
if "%TUNNEL%"=="1" (start "" "!PUBLIC_URL!") else (start "" http://localhost:5173)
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

:find_cloudflared
set "CF="
for /f "delims=" %%p in ('where cloudflared 2^>nul') do if not defined CF set "CF=%%p"
if not defined CF if exist "%ProgramFiles(x86)%\cloudflared\cloudflared.exe" set "CF=%ProgramFiles(x86)%\cloudflared\cloudflared.exe"
if not defined CF if exist "%ProgramFiles%\cloudflared\cloudflared.exe" set "CF=%ProgramFiles%\cloudflared\cloudflared.exe"
exit /b 0

rem %1 = local port, %2 = variable that receives the public https address
:tunnel
set "%2="
rem A new log name each run, so an address from an older tunnel is never read.
set "TLOG=%TEMP%\a2x-tunnel-%1-%RANDOM%%RANDOM%.log"
echo [START] A2X tunnel %1
start "A2X tunnel %1" cmd /k "set A2X_SERVICE=1&& "%CF%" tunnel --no-autoupdate --url http://localhost:%1 --logfile "%TLOG%""
for /f "delims=" %%u in ('powershell -NoProfile -Command "$f=$env:TLOG; for($i=0;$i -lt 180;$i++){ if(Test-Path $f){ $m=Select-String -Path $f -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -List; if($m){ $m[0].Matches[0].Value; exit } }; Start-Sleep -Milliseconds 500 }"') do set "%2=%%u"
if defined %2 (echo         %1 -^> !%2!) else (echo [WARN] tunnel %1 did not report an address in 90 seconds. Quick tunnels are sometimes slow or rate limited - run stop.bat and try again. Log: %TLOG%)
exit /b 0
