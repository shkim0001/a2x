@echo off
rem Stop all A2X services (windows opened by start.bat, manually started ones, and the cloudflared tunnels).
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$web = [regex]::Escape((Join-Path (Get-Location) 'frontend\node_modules'));" ^
  "$procs = Get-CimInstance Win32_Process | Where-Object {" ^
  "  ($_.Name -eq 'cmd.exe' -and $_.CommandLine -match 'set A2X_SERVICE=1') -or" ^
  "  ($_.Name -eq 'python.exe' -and $_.CommandLine -match 'src\.(main|converter\.server|tools\.mock_master\.server):app') -or" ^
  "  ($_.Name -eq 'python.exe' -and $_.CommandLine -match 'scripts\\tunnel\.py') -or" ^
  "  ($_.Name -eq 'node.exe' -and $_.CommandLine -match $web -and $_.CommandLine -match 'vite') -or" ^
  "  ($_.Name -eq 'cloudflared.exe' -and $_.CommandLine -match 'localhost:(5173|8100)') };" ^
  "foreach ($p in $procs) { taskkill /PID $p.ProcessId /T /F 2>$null | Out-Null };" ^
  "Start-Sleep -Seconds 1;" ^
  "foreach ($port in 5173, 8001, 8100, 8200) {" ^
  "  if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { Write-Host \"[WARN] port $port is still in use\" }" ^
  "  else { Write-Host \"[OK] port $port is free\" } }"
