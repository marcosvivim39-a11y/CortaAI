$ErrorActionPreference = "Stop"

$ProjectDir = $PSScriptRoot
$WorkerDir = Join-Path $ProjectDir "worker"
$PrimaryPython = Join-Path $WorkerDir ".venv\Scripts\python.exe"
$FallbackPython = "D:\CortaAI\projeto\worker\.venv\Scripts\python.exe"

if (-not (Test-Path $ProjectDir)) { throw "Projeto não encontrado: $ProjectDir" }

if (Test-Path $PrimaryPython) {
    $Python = $PrimaryPython
} elseif (Test-Path $FallbackPython) {
    $Python = $FallbackPython
    Write-Host "[INFO] Usando ambiente Python existente do CortaAI principal." -ForegroundColor Yellow
} else {
    throw "Python do worker não encontrado. Esperado em $PrimaryPython ou $FallbackPython"
}

if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
    throw "FFmpeg não está disponível no PATH."
}

function Get-ScopedProcess {
    param(
        [Parameter(Mandatory = $true)][string]$Pattern,
        [Parameter(Mandatory = $true)][string]$Scope
    )

    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -and
            $_.CommandLine -match $Pattern -and
            $_.CommandLine -match [regex]::Escape($Scope)
        } |
        Select-Object -First 1
}

function Get-ListeningConnection {
    param([Parameter(Mandatory = $true)][int]$Port)

    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

function Test-ProcessTreeScope {
    param(
        [Parameter(Mandatory = $true)][int]$ProcessId,
        [Parameter(Mandatory = $true)][string]$Scope
    )

    $currentId = $ProcessId
    $seen = @{}

    for ($depth = 0; $depth -lt 8; $depth++) {
        if (-not $currentId -or $seen.ContainsKey($currentId)) {
            break
        }

        $seen[$currentId] = $true
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $currentId" -ErrorAction SilentlyContinue

        if (-not $process) {
            break
        }

        $text = "$($process.ExecutablePath) $($process.CommandLine)"
        if ($text -match [regex]::Escape($Scope)) {
            return $true
        }

        if (-not $process.ParentProcessId -or $process.ParentProcessId -eq 0) {
            break
        }

        $currentId = [int]$process.ParentProcessId
    }

    return $false
}

function Test-CortaAIHealth {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$ExpectedService
    )

    try {
        $result = Invoke-RestMethod $Url -TimeoutSec 2
        return [bool]($result.ok -and $result.service -eq $ExpectedService)
    } catch {
        return $false
    }
}

Write-Host "==============================================" -ForegroundColor Magenta
Write-Host " CortaAI - iniciando serviços" -ForegroundColor Magenta
Write-Host " Projeto: $ProjectDir" -ForegroundColor DarkGray
Write-Host "==============================================" -ForegroundColor Magenta

Write-Host "[1/4] API local + Timeline + Editor + Agendador..." -ForegroundColor Cyan

$ApiPort = Get-ListeningConnection -Port 8000

if ($ApiPort -and (Test-ProcessTreeScope -ProcessId $ApiPort.OwningProcess -Scope $WorkerDir)) {
    Write-Host "[OK] API local já está ativa - PID $($ApiPort.OwningProcess)" -ForegroundColor Yellow
} elseif ($ApiPort) {
    $foreignPid = $ApiPort.OwningProcess
    $foreign = Get-CimInstance Win32_Process -Filter "ProcessId = $foreignPid" -ErrorAction SilentlyContinue
    $foreignCmd = if ($foreign) { $foreign.CommandLine } else { "comando indisponível" }
    throw "A porta 8000 já está ocupada pelo PID $foreignPid fora deste projeto. Processo: $foreignCmd"
} else {
    Start-Process powershell -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy", "Bypass",
        "-Command",
        "Set-Location '$WorkerDir'; & '$Python' -m uvicorn api:app --host 127.0.0.1 --port 8000"
    )
    Write-Host "[OK] API local iniciada na porta 8000." -ForegroundColor Green
}

Start-Sleep -Seconds 2

Write-Host "[2/4] Radar Viral automático..." -ForegroundColor Cyan

$RadarPort = Get-ListeningConnection -Port 8001

if ($RadarPort -and (Test-ProcessTreeScope -ProcessId $RadarPort.OwningProcess -Scope $WorkerDir)) {
    Write-Host "[OK] Radar Viral já está ativo - PID $($RadarPort.OwningProcess)" -ForegroundColor Yellow
} elseif ($RadarPort) {
    $foreignPid = $RadarPort.OwningProcess
    $foreign = Get-CimInstance Win32_Process -Filter "ProcessId = $foreignPid" -ErrorAction SilentlyContinue
    $foreignCmd = if ($foreign) { $foreign.CommandLine } else { "comando indisponível" }
    throw "A porta 8001 já está ocupada pelo PID $foreignPid fora deste projeto. Processo: $foreignCmd"
} else {
    Start-Process powershell -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy", "Bypass",
        "-Command",
        "Set-Location '$WorkerDir'; & '$Python' -m uvicorn radar_api:app --host 127.0.0.1 --port 8001"
    )
    Write-Host "[OK] Radar Viral iniciado na porta 8001." -ForegroundColor Green
}

Start-Sleep -Seconds 2

Write-Host "[3/4] CortaAI Engine + Watchdog..." -ForegroundColor Cyan

$WatchdogScript = Join-Path $WorkerDir "engine_watchdog.ps1"
$ExistingWatchdog = Get-ScopedProcess -Pattern '(?i)engine_watchdog\.ps1' -Scope $WorkerDir

if ($ExistingWatchdog) {
    Write-Host "[OK] Watchdog do Engine já está ativo - PID $($ExistingWatchdog.ProcessId)" -ForegroundColor Yellow
} else {
    Start-Process powershell -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy", "Bypass",
        "-File", $WatchdogScript
    )
    Write-Host "[OK] Watchdog do Engine iniciado." -ForegroundColor Green
}

Start-Sleep -Seconds 2

Write-Host "[4/4] CortaAI Web..." -ForegroundColor Cyan

$ExistingVite = Get-ScopedProcess -Pattern '(?i)vite(\.js)?|npm\.cmd run dev' -Scope $ProjectDir
$WebPort = Get-ListeningConnection -Port 5173

if ($ExistingVite) {
    Write-Host "[OK] CortaAI Web já está ativo - PID $($ExistingVite.ProcessId)" -ForegroundColor Yellow
} elseif ($WebPort) {
    throw "A porta 5173 já está ocupada pelo PID $($WebPort.OwningProcess). Nada foi finalizado."
} else {
    $WebCommand = @"
`$env:VITE_CORTAAI_API_URL='/cortaai-api'
`$env:VITE_CORTAAI_RADAR_API_URL='/cortaai-radar'
Set-Location '$ProjectDir'
npm.cmd run dev -- --host 0.0.0.0
"@

    Start-Process powershell -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy", "Bypass",
        "-Command", $WebCommand
    )
    Write-Host "[OK] CortaAI Web iniciado na porta 5173." -ForegroundColor Green
}

Start-Sleep -Seconds 2

if (Test-CortaAIHealth -Url "http://127.0.0.1:8000/health" -ExpectedService "cortaai-local-api") {
    Write-Host "API local: OK" -ForegroundColor Green
} else {
    Write-Host "A API ainda está iniciando. Veja a janela da API se houver erro." -ForegroundColor Yellow
}

if (Test-CortaAIHealth -Url "http://127.0.0.1:8001/health" -ExpectedService "cortaai-radar") {
    Write-Host "Radar Viral: OK" -ForegroundColor Green
} else {
    Write-Host "O Radar Viral ainda está iniciando. Veja a janela do Radar se houver erro." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "CortaAI iniciado." -ForegroundColor Green
Write-Host "Web + Radar Viral + Timeline + IA de momentos + Editor + Agendador + Engine"
Write-Host "Local: http://localhost:5173/"
Write-Host "Radar: http://127.0.0.1:8001/health" -ForegroundColor Cyan
Write-Host "Se o Cloudflare Tunnel estiver aberto, atualize a URL pública." -ForegroundColor Cyan
