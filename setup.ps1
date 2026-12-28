# Windows PowerShell setup script for Agentic AI Personal Assistant
$ErrorActionPreference = "Stop"

Write-Host "=== Setting up Agentic AI Personal Assistant ===" -ForegroundColor Cyan

# 1. Copy .env if missing
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example (edit DATABASE_URL if needed)." -ForegroundColor Green
}

# 2. Backend virtual environment
$pythonCmd = $null
foreach ($candidate in @(
    "python",
    "py -3.12",
    "py -3.13",
    "C:\Users\ELCOT\AppData\Local\Python\pythoncore-3.15-64\python.exe"
)) {
    try {
        if ($candidate -eq "py -3.12") { & py -3.12 --version | Out-Null; $pythonCmd = @("py", "-3.12"); break }
        elseif ($candidate -eq "py -3.13") { & py -3.13 --version | Out-Null; $pythonCmd = @("py", "-3.13"); break }
        else { & $candidate --version | Out-Null; $pythonCmd = @($candidate); break }
    } catch { }
}

if (-not $pythonCmd) {
    Write-Error "Python not found. Install Python 3.11+ (3.12 recommended for PyTorch/sentence-transformers wheels)."
}

Push-Location backend
if (-not (Test-Path ".venv")) {
    Write-Host "Creating Python virtual environment in backend\.venv..."
    if ($pythonCmd.Length -eq 2) { & $pythonCmd[0] $pythonCmd[1] -m venv .venv }
    else { & $pythonCmd[0] -m venv .venv }
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
Pop-Location

# 3. Frontend packages
Push-Location frontend
npm install
Pop-Location

Write-Host "`nSetup complete!" -ForegroundColor Green
Write-Host "Next steps:"
Write-Host "  1. Start Ollama and ensure qwen3:0.6b is pulled:  ollama pull qwen3:0.6b"
Write-Host "  2. Start PostgreSQL with pgvector and create assistant_db"
Write-Host "  3. Run migrations:  cd backend; .\.venv\Scripts\alembic.exe upgrade head"
Write-Host "  4. Start the app:   .\start.ps1"
