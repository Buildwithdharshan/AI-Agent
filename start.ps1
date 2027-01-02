# Starts FastAPI backend and Vite React frontend in separate PowerShell windows
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendDir = Join-Path $root "backend"
$frontendDir = Join-Path $root "frontend"

$venvUvicorn = Join-Path $backendDir ".venv\Scripts\uvicorn.exe"
if (Test-Path $venvUvicorn) {
    $backendCmd = "cd '$backendDir'; & '.\.venv\Scripts\uvicorn.exe' app.main:app --reload --host 0.0.0.0 --port 8000"
} else {
    $backendCmd = "cd '$backendDir'; python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000"
}

Start-Process powershell -ArgumentList "-NoExit", "-Command", $backendCmd
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$frontendDir'; npm run dev"

$lanIp = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.InterfaceAlias -like '*Wi-Fi*' -and $_.IPAddress -notlike '169.254.*' } |
    Select-Object -First 1 -ExpandProperty IPAddress)

Write-Host "Backend starting at  http://0.0.0.0:8000 (local: http://127.0.0.1:8000/docs)" -ForegroundColor Cyan
Write-Host "Frontend starting at http://localhost:5173" -ForegroundColor Cyan
if ($lanIp) {
    Write-Host "Mobile Wi-Fi URL:    http://${lanIp}:5173" -ForegroundColor Green
}
