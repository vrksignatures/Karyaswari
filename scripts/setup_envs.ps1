<#
.SYNOPSIS
    Creates isolated Python virtual environments for Karya Creative Suite on Windows 11.
    NEVER modifies global Python packages.

.DESCRIPTION
    Creates separate per-role virtual environments under the repository root:
      - .venv_core           (Karya core, FastAPI, OTIO, PySceneDetect, OpenCV, librosa, ReportLab)
      - .venv_whisper        (faster-whisper offline transcription worker)
      - .venv_demucs         (Demucs music stem separation worker)
      - .venv_deepfilternet  (DeepFilterNet speech denoiser pinned to numpy<2 to avoid NumPy 2.4.6 conflict)

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts/setup_envs.ps1 -CoreOnly
    powershell -ExecutionPolicy Bypass -File scripts/setup_envs.ps1 -All
#>

param(
    [string]$PythonExe = "python",
    [switch]$CoreOnly,
    [switch]$All,
    [switch]$IncludeWhisper,
    [switch]$IncludeDemucs,
    [switch]$IncludeDeepFilterNet,
    [string]$OfflineWheelDir = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Karya Creative Suite — Isolated Environment Setup (Gate 0)" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "Repository root : $RepoRoot"
Write-Host "Base Python     : $PythonExe"
Write-Host "Global Python   : UNTOUCHED (all installs go into local .venv_* folders)" -ForegroundColor Green

$pyVersion = & $PythonExe -c "import sys, platform; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} ({platform.architecture()[0]})')"
Write-Host "Detected Python : $pyVersion"

function New-IsolatedVenv {
    param(
        [string]$VenvName,
        [string]$ReqFile
    )
    $venvPath = Join-Path $RepoRoot $VenvName
    $reqPath = Join-Path $RepoRoot $ReqFile

    if (-not (Test-Path $reqPath)) {
        throw "Requirements file missing: $reqPath"
    }

    Write-Host "`n--- Setting up $VenvName from $ReqFile ---" -ForegroundColor Yellow
    if (-not (Test-Path $venvPath)) {
        & $PythonExe -m venv $venvPath
    } else {
        Write-Host "Reusing existing venv: $venvPath"
    }

    $venvPy = Join-Path $venvPath "Scripts\python.exe"
    if (-not (Test-Path $venvPy)) {
        throw "Failed to locate venv python: $venvPy"
    }

    $pipArgs = @("-m", "pip", "install", "-r", $reqPath)
    if ($OfflineWheelDir -and (Test-Path $OfflineWheelDir)) {
        $pipArgs = @("-m", "pip", "install", "--no-index", "--find-links", $OfflineWheelDir, "-r", $reqPath)
        Write-Host "Using offline wheel cache: $OfflineWheelDir"
    } else {
        & $venvPy -m pip install --upgrade pip wheel
    }

    & $venvPy @pipArgs
    Write-Host "Ready: $venvPath" -ForegroundColor Green
}

# Default to CoreOnly if no flags specified
if (-not ($CoreOnly -or $All -or $IncludeWhisper -or $IncludeDemucs -or $IncludeDeepFilterNet)) {
    $CoreOnly = $true
}

New-IsolatedVenv -VenvName ".venv_core" -ReqFile "env\requirements-core.txt"

if ($All -or $IncludeWhisper) {
    New-IsolatedVenv -VenvName ".venv_whisper" -ReqFile "env\requirements-whisper.txt"
}

if ($All -or $IncludeDemucs) {
    New-IsolatedVenv -VenvName ".venv_demucs" -ReqFile "env\requirements-demucs.txt"
}

if ($All -or $IncludeDeepFilterNet) {
    New-IsolatedVenv -VenvName ".venv_deepfilternet" -ReqFile "env\requirements-deepfilternet.txt"
}

Write-Host "`nDone! Global Python packages were NOT modified." -ForegroundColor Green
Write-Host "Next step: run read-only verification:" -ForegroundColor Cyan
Write-Host "  .venv_core\Scripts\python.exe scripts\verify_environment.py --test-nvenc --out gate1_output\env_report.json"
