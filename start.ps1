# Starts FastAPI backend and Vite React frontend in separate PowerShell windows
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendDir = Join-Path $root "backend"
$frontendDir = Join-Path $root "frontend"

$venvUvicorn = Join-Path $backendDir ".venv\Scripts\uvicorn.exe"
if (Test-Path $venvUvicorn) {
    $backendCmd = "cd '$backendDir'; & '.\.venv\Scripts\uvicorn.exe' app.main:app --reload --host 127.0.0.1 --port 8000"
} else {
    $backendCmd = "cd '$backendDir'; uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"
}

Start-Process powershell -ArgumentList "-NoExit", "-Command", $backendCmd
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$frontendDir'; npm run dev"

Write-Host "Backend starting at  http://127.0.0.1:8000 (OpenAPI docs: /docs)" -ForegroundColor Cyan
Write-Host "Frontend starting at http://localhost:5173" -ForegroundColor Cyan
