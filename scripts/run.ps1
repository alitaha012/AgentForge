# Windows launcher. From the project folder:  .\run.ps1
$ErrorActionPreference = "Stop"
# This script lives in scripts/, so the project is one level up.
Set-Location (Split-Path $PSScriptRoot -Parent)

function Must($what) {
  if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)." }
}

if (-not (Test-Path .venv\Scripts\python.exe)) {
  Write-Host "Creating the Python environment..." -ForegroundColor Cyan
  python -m venv .venv
  Must "python -m venv"
  if (-not (Test-Path .venv\Scripts\python.exe)) {
    throw "The environment was not created. If this folder is inside OneDrive, " +
          "try the project on a plain disk such as C:\dev."
  }
}

.\.venv\Scripts\python.exe -m pip install -q -r requirements.txt
Must "pip install"

# Load .env if present.
if (Test-Path .env) {
  Get-Content .env | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
      $v = $matches[2].Trim('"')
      if ($v -ne "") { [Environment]::SetEnvironmentVariable($matches[1], $v, "Process") }
    }
  }
}

Write-Host "AgentForge on http://127.0.0.1:8000" -ForegroundColor Cyan
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --reload
