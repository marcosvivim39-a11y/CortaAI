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

if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) { throw "FFmpeg não está disponível no PATH." }

Write-Host "==============================================" -ForegroundColor Magenta
Write-Host " CortaAI - iniciando serviços" -ForegroundColor Magenta
Write-Host " Projeto: $ProjectDir" -ForegroundColor DarkGray
Write-Host "==============================================" -ForegroundColor Magenta

Write-Host "[1/4] API local + Timeline + Editor + Agendador..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-ExecutionPolicy", "Bypass",
    "-Command",
    "Set-Location '$WorkerDir'; & '$Python' -m uvicorn api:app --host 127.0.0.1 --port 8000"
)

Start-Sleep -Seconds 2

Write-Host "[2/4] Radar Viral automático..." -ForegroundColor Cyan
$ExistingRadar = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match '^(python|pythonw)\.exe$' -and
        $_.CommandLine -match '(?i)radar_api:app' -and
        $_.CommandLine -match [regex]::Escape($WorkerDir)
    } |
    Select-Object -First 1

if ($ExistingRadar) {
    Write-Host "[OK] Radar Viral já está ativo - PID $($ExistingRadar.ProcessId)" -ForegroundColor Yellow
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

$ExistingWatchdog = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match '^powershell\.exe$' -and
        $_.CommandLine -match '(?i)engine_watchdog\.ps1' -and
        $_.CommandLine -match [regex]::Escape($WorkerDir)
    } |
    Select-Object -First 1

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

Start-Sleep -Seconds 2

try {
    $health = Invoke-RestMethod "http://127.0.0.1:8000/health" -TimeoutSec 5
    if ($health.ok) {
        Write-Host "API local: OK" -ForegroundColor Green
    }
} catch {
    Write-Host "A API ainda está iniciando. Veja a janela da API se houver erro." -ForegroundColor Yellow
}

try {
    $radarHealth = Invoke-RestMethod "http://127.0.0.1:8001/health" -TimeoutSec 5
    if ($radarHealth.ok) {
        Write-Host "Radar Viral: OK" -ForegroundColor Green
    }
} catch {
    Write-Host "O Radar Viral ainda está iniciando. Veja a janela do Radar se houver erro." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "CortaAI iniciado." -ForegroundColor Green
Write-Host "Web + Radar Viral + Timeline + IA de momentos + Editor + Agendador + Engine"
Write-Host "Local: http://localhost:5173/"
Write-Host "Radar: http://127.0.0.1:8001/health" -ForegroundColor Cyan
Write-Host "Se o Cloudflare Tunnel estiver aberto, atualize a URL pública." -ForegroundColor Cyan
