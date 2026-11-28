<#
.SYNOPSIS
    Launches Karya's Studio Companion UI Server (localhost:8765) AND the native
    Windows Always-on-Top Floating Desktop Widget side-by-side with File Explorer.
.NOTES
    Offline-first. Does NOT modify global Python packages or user media files.
#>
param(
    [int]$Port = 8765
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPy = Join-Path $RepoRoot ".venv_core\Scripts\python.exe"
$Py = if (Test-Path $VenvPy) { $VenvPy } else { "python" }

Write-Host "Starting Karya's Studio Companion Server on http://127.0.0.1:$Port ..." -ForegroundColor Cyan
Start-Process -FilePath $Py -ArgumentList "-m", "karya_studio.server", "--host", "127.0.0.1", "--port", "$Port" -WorkingDirectory $RepoRoot -WindowStyle Minimized

Start-Sleep -Seconds 1
Write-Host "Launching Karya Always-on-Top Floating Desktop Widget..." -ForegroundColor Green
& $Py -m karya_studio.floating_dock --server-url "http://127.0.0.1:$Port"
