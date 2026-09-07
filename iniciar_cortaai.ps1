$ErrorActionPreference = "Stop"

$ProjectDir = "D:\CortaAI\projeto"
$WorkerDir = Join-Path $ProjectDir "worker"
$Python = Join-Path $WorkerDir ".venv\Scripts\python.exe"

if (-not (Test-Path $ProjectDir)) { throw "Projeto nÃ£o encontrado: $ProjectDir" }
if (-not (Test-Path $Python)) { throw "Python do worker nÃ£o encontrado: $Python" }
if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) { throw "FFmpeg nÃ£o estÃ¡ disponÃ­vel no PATH." }

Write-Host "==============================================" -ForegroundColor Magenta
Write-Host " CortaAI - iniciando serviÃ§os" -ForegroundColor Magenta
Write-Host "==============================================" -ForegroundColor Magenta

Write-Host "[1/3] API local + Timeline + Editor + Agendador..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-ExecutionPolicy", "Bypass",
    "-Command",
    "Set-Location '$WorkerDir'; & '$Python' -m uvicorn api:app --host 127.0.0.1 --port 8000"
)

Start-Sleep -Seconds 2

Write-Host "[2/3] CortaAI Engine + Watchdog..." -ForegroundColor Cyan

$WatchdogScript = Join-Path $WorkerDir "engine_watchdog.ps1"

$ExistingWatchdog = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match '^powershell\.exe$' -and
        $_.CommandLine -match '(?i)engine_watchdog\.ps1'
    } |
    Select-Object -First 1

if ($ExistingWatchdog) {
    Write-Host "[OK] Watchdog do Engine ja esta ativo - PID $($ExistingWatchdog.ProcessId)" -ForegroundColor Yellow
} else {
    Start-Process powershell -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy", "Bypass",
        "-File", $WatchdogScript
    )
    Write-Host "[OK] Watchdog do Engine iniciado." -ForegroundColor Green
}

Start-Sleep -Seconds 2

Write-Host "[3/3] CortaAI Web..." -ForegroundColor Cyan
$WebCommand = @"
`$env:VITE_CORTAAI_API_URL='/cortaai-api'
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
    Write-Host "A API ainda estÃ¡ iniciando. Veja a janela da API se houver erro." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "CortaAI iniciado." -ForegroundColor Green
Write-Host "Web + Timeline visual + IA de momentos + Editor + Agendador + Engine"
Write-Host "Local: http://localhost:5173/"
Write-Host "Se o Cloudflare Tunnel estiver aberto, atualize a URL pÃºblica." -ForegroundColor Cyan

