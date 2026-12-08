<#
.SYNOPSIS
    Unified Windows 11 development launcher for OmniAI Hub (Backend + Frontend).
.DESCRIPTION
    Starts FastAPI backend (127.0.0.1:18470, OMNIAI_MODE=dev) and Vite dev server (localhost:5173),
    waits for /api/v1/health + dev-session.json, and cleanly tears down both process trees on Ctrl+C.
#>
[CmdletBinding()]
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 18470,
    [string]$DataDir = "",
    [switch]$DisableMock,
    [switch]$AllowTunnel,
    [int]$TimeoutSec = 30
)

if ($AllowTunnel -and $BindHost -eq "127.0.0.1") {
    $BindHost = "0.0.0.0"
}

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
$FrontendNodeModules = Join-Path $FrontendDir "node_modules"
$ViteEntryJs = Join-Path $FrontendDir "node_modules\vite\bin\vite.js"

if (-not (Test-Path $PythonExe)) {
    Write-Error "Backend venv not found at '$PythonExe'. Run: uv venv backend\.venv --python 3.12 && uv pip install --python backend\.venv\Scripts\python.exe -e `"backend[dev]`""
    exit 1
}

if (-not (Test-Path $FrontendNodeModules)) {
    Write-Error "Frontend dependencies not found at '$FrontendNodeModules'. Run: npm.cmd --prefix frontend install"
    exit 1
}

if ([string]::IsNullOrWhiteSpace($DataDir)) {
    if (-not [string]::IsNullOrWhiteSpace($env:OMNIAI_DATA_DIR)) {
        $EffectiveDataDir = $env:OMNIAI_DATA_DIR
    } elseif (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $EffectiveDataDir = Join-Path $env:LOCALAPPDATA "OmniAIHub"
    } else {
        $EffectiveDataDir = Join-Path $HOME "AppData\Local\OmniAIHub"
    }
} else {
    $EffectiveDataDir = $DataDir
}

$EffectiveDataDir = [System.IO.Path]::GetFullPath($EffectiveDataDir)
$SessionFile = Join-Path $EffectiveDataDir "run\dev-session.json"

# Enforce Windows 11 UTF-8 and explicit dev runtime environment
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:OMNIAI_MODE = "dev"
$env:OMNIAI_HOST = $BindHost
$env:OMNIAI_PORT = "$Port"
$env:OMNIAI_DATA_DIR = $EffectiveDataDir
$env:OMNIAI_ENABLE_MOCK = if ($DisableMock) { "false" } else { "true" }

$backendProc = $null
$frontendProc = $null
$backendChildPid = $null

function Stop-PidAndChildren {
    param([int]$TargetPid)
    if ($TargetPid -le 0) {
        return
    }
    try {
        $children = Get-CimInstance -ClassName Win32_Process -Filter "ParentProcessId = $TargetPid" -ErrorAction SilentlyContinue
        foreach ($child in $children) {
            Stop-PidAndChildren -TargetPid ([int]$child.ProcessId)
        }
    } catch {
        # Fallback if CIM unavailable
    }
    try {
        Stop-Process -Id $TargetPid -Force -ErrorAction SilentlyContinue
    } catch {
        # Already exited
    }
}

function Stop-ManagedProcess {
    param(
        [System.Diagnostics.Process]$Process,
        [Nullable[int]]$KnownChildPid,
        [string]$Label,
        [int]$GracefulWaitMs = 2500
    )
    if ($null -eq $Process) {
        return
    }
    try {
        if (-not $Process.HasExited) {
            Write-Host "[dev.ps1] Waiting for $Label (PID $($Process.Id)) to exit gracefully..." -ForegroundColor Yellow
            $exited = $Process.WaitForExit($GracefulWaitMs)
            if (-not $exited) {
                Write-Host "[dev.ps1] Stopping $Label process tree (PID $($Process.Id))..." -ForegroundColor DarkYellow
                if ($null -ne $KnownChildPid -and $KnownChildPid -gt 0) {
                    Stop-PidAndChildren -TargetPid ([int]$KnownChildPid)
                }
                Stop-PidAndChildren -TargetPid $Process.Id
                $Process.WaitForExit(2000) | Out-Null
            }
        } elseif ($null -ne $KnownChildPid -and $KnownChildPid -gt 0) {
            Stop-PidAndChildren -TargetPid ([int]$KnownChildPid)
        }
    } catch {
        # Best-effort cleanup
    }
}

try {
    Write-Host "[dev.ps1] Repo root: $RepoRoot" -ForegroundColor Cyan
    Write-Host "[dev.ps1] Data dir : $EffectiveDataDir" -ForegroundColor Cyan
    Write-Host "[dev.ps1] Starting Backend on http://$BindHost`:$Port (OMNIAI_MODE=dev, mock=$($env:OMNIAI_ENABLE_MOCK))..." -ForegroundColor Cyan

    $backendArgs = @(
        "-m", "app.main",
        "--host", $BindHost,
        "--port", "$Port",
        "--mode", "dev",
        "--data-dir", $EffectiveDataDir
    )
    if ($AllowTunnel) {
        $backendArgs += "--allow-tunnel"
    }
    if ($DisableMock) {
        $backendArgs += "--disable-mock"
    } else {
        $backendArgs += "--enable-mock"
    }

    $ProbeHost = if ($BindHost -in @("0.0.0.0", "::", "[::]")) { "127.0.0.1" } else { $BindHost }
    $healthUrl = "http://$ProbeHost`:$Port/api/v1/health"
    $alreadyRunning = $false
    try {
        $existing = Invoke-WebRequest -Uri $healthUrl -Method Get -TimeoutSec 1 -UseBasicParsing
        if ($existing.StatusCode -eq 200) {
            $alreadyRunning = $true
        }
    } catch {
        $alreadyRunning = $false
    }
    if ($alreadyRunning) {
        throw "Another OmniAI Hub backend is already running on http://$BindHost`:$Port."
    }

    if (Test-Path $SessionFile) {
        Remove-Item -Path $SessionFile -Force -ErrorAction SilentlyContinue
    }

    $backendProc = Start-Process -FilePath $PythonExe -ArgumentList $backendArgs -WorkingDirectory $BackendDir -NoNewWindow -PassThru

    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $backendReady = $false

    while ((Get-Date) -lt $deadline) {
        if ($backendProc.HasExited) {
            throw "Backend process exited unexpectedly with code $($backendProc.ExitCode)."
        }

        $healthOk = $false
        try {
            $respRaw = Invoke-WebRequest -Uri $healthUrl -Method Get -TimeoutSec 2 -UseBasicParsing
            $resp = $respRaw.Content | ConvertFrom-Json
            if ($resp.status -eq "ok") {
                $healthOk = $true
            }
        } catch {
            $healthOk = $false
        }

        if ($healthOk -and (Test-Path $SessionFile)) {
            try {
                $sess = Get-Content -Path $SessionFile -Raw -Encoding UTF8 | ConvertFrom-Json
                # Note: on Windows uv venvs, python.exe is a launcher shim whose child PID runs uvicorn.
                if ([int]$sess.port -eq $Port -and -not [string]::IsNullOrWhiteSpace([string]$sess.token)) {
                    $backendChildPid = [int]$sess.pid
                    $backendReady = $true
                    break
                }
            } catch {
                # Wait until JSON flush completes
            }
        }
        Start-Sleep -Milliseconds 250
    }

    if (-not $backendReady) {
        throw "Timed out after $TimeoutSec seconds waiting for $healthUrl and $SessionFile."
    }

    Write-Host "[dev.ps1] Backend ready! Session file: $SessionFile" -ForegroundColor Green
    Write-Host "[dev.ps1] Starting Frontend Vite dev server on http://localhost:5173..." -ForegroundColor Cyan

    if (Test-Path $ViteEntryJs) {
        $viteArgs = if ($AllowTunnel) { @($ViteEntryJs, "--host", "0.0.0.0") } else { @($ViteEntryJs) }
        $frontendProc = Start-Process -FilePath "node.exe" -ArgumentList $viteArgs -WorkingDirectory $FrontendDir -NoNewWindow -PassThru
    } else {
        $feCmdArgs = if ($AllowTunnel) { @("/c", "npm.cmd", "--prefix", $FrontendDir, "run", "dev", "--", "--host", "0.0.0.0") } else { @("/c", "npm.cmd", "--prefix", $FrontendDir, "run", "dev") }
        $frontendProc = Start-Process -FilePath "cmd.exe" -ArgumentList $feCmdArgs -WorkingDirectory $RepoRoot -NoNewWindow -PassThru
    }

    $feDeadline = (Get-Date).AddSeconds($TimeoutSec)
    $frontendReady = $false
    while ((Get-Date) -lt $feDeadline) {
        if ($frontendProc.HasExited) {
            throw "Frontend process exited unexpectedly with code $($frontendProc.ExitCode)."
        }
        try {
            $feResp = Invoke-WebRequest -Uri "http://localhost:5173/__omniai_dev_session" -Method Get -TimeoutSec 2 -UseBasicParsing
            if ($feResp.StatusCode -eq 200) {
                $frontendReady = $true
                break
            }
        } catch {
            $frontendReady = $false
        }
        Start-Sleep -Milliseconds 300
    }

    if (-not $frontendReady) {
        throw "Timed out after $TimeoutSec seconds waiting for Vite dev server on http://localhost:5173."
    }

    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host " OmniAI Hub Dev Environment Running" -ForegroundColor Green
    Write-Host "   Frontend : http://localhost:5173" -ForegroundColor White
    Write-Host "   Backend  : http://$BindHost`:$Port/api/v1/health" -ForegroundColor White
    Write-Host "   Press Ctrl+C to stop both servers cleanly." -ForegroundColor Gray
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host ""

    while (-not $backendProc.HasExited -and -not $frontendProc.HasExited) {
        Start-Sleep -Milliseconds 500
    }

    if ($backendProc.HasExited) {
        Write-Warning "[dev.ps1] Backend exited with code $($backendProc.ExitCode)."
    }
    if ($frontendProc.HasExited) {
        Write-Warning "[dev.ps1] Frontend exited with code $($frontendProc.ExitCode)."
    }
}
finally {
    Write-Host ""
    Write-Host "[dev.ps1] Shutting down dev environment..." -ForegroundColor Cyan
    Stop-ManagedProcess -Process $frontendProc -KnownChildPid $null -Label "Frontend (Vite)" -GracefulWaitMs 1500
    Stop-ManagedProcess -Process $backendProc -KnownChildPid $backendChildPid -Label "Backend (FastAPI)" -GracefulWaitMs 2500

    if (Test-Path $SessionFile) {
        Write-Host "[dev.ps1] Removing residual dev-session.json..." -ForegroundColor Yellow
        Remove-Item -Path $SessionFile -Force -ErrorAction SilentlyContinue
    }

    if (-not (Test-Path $SessionFile)) {
        Write-Host "[dev.ps1] Clean shutdown verified (dev-session.json removed)." -ForegroundColor Green
    } else {
        Write-Warning "[dev.ps1] dev-session.json still present at '$SessionFile'."
    }
}
