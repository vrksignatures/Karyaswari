<#
.SYNOPSIS
    Launches Karya's Studio Companion UI Server (localhost:8765) AND the native
    Windows Resolve-Bound Always-on-Top Floating Desktop Widget.
.DESCRIPTION
    By default, the Floating Widget stays silently hidden until DaVinci Resolve Studio 21.1
    is opened. Once Resolve is running, the widget pops up pinned on top and STAYS VISIBLE
    on the desktop even when you minimize DaVinci Resolve (to browse Windows File Explorer).
    When DaVinci Resolve is closed, the widget automatically hides.
    Pass -Standalone to force it visible immediately without Resolve running.
.NOTES
    Offline-first. Does NOT modify global Python packages or user media files.
#>
param(
    [int]$Port = 8765,
    [switch]$Standalone,
    [switch]$ExitOnResolveClose
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPy = Join-Path $RepoRoot ".venv_core\Scripts\python.exe"
$Py = if (Test-Path $VenvPy) { $VenvPy } else { "python" }

Write-Host "Starting Karya's Studio Companion Server on http://127.0.0.1:$Port ..." -ForegroundColor Cyan
Start-Process -FilePath $Py -ArgumentList "-m", "karya_studio.server", "--host", "127.0.0.1", "--port", "$Port" -WorkingDirectory $RepoRoot -WindowStyle Minimized

Start-Sleep -Seconds 1
$DockArgs = @("-m", "karya_studio.floating_dock", "--server-url", "http://127.0.0.1:$Port")
if ($Standalone) { $DockArgs += "--standalone" }
if ($ExitOnResolveClose) { $DockArgs += "--exit-on-resolve-close" }

if ($Standalone) {
    Write-Host "Launching Karya Floating Desktop Widget (Standalone Preview Mode)..." -ForegroundColor Green
} else {
    Write-Host "Starting Karya Resolve-Bound Floating Widget (appears ONLY when DaVinci Resolve is open; stays visible if Resolve is minimized)..." -ForegroundColor Green
}
& $Py @DockArgs
