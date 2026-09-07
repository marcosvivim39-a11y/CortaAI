$ErrorActionPreference = "Continue"

$WorkerDir = "D:\CortaAI\projeto\worker"
$Python = Join-Path $WorkerDir ".venv\Scripts\python.exe"
$Engine = Join-Path $WorkerDir "engine.py"

Set-Location $WorkerDir

Write-Host "==============================================" -ForegroundColor Cyan
Write-Host " CortaAI Engine Watchdog" -ForegroundColor Cyan
Write-Host " Fecha esta janela para parar o watchdog." -ForegroundColor DarkGray
Write-Host "==============================================" -ForegroundColor Cyan

while ($true) {
    $existing = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match '^python(w)?\.exe$' -and
            $_.CommandLine -match '(?i)[\\/]engine\.py'
        } |
        Select-Object -First 1

    if ($existing) {
        Write-Host "[watchdog] Engine ja ativo (PID $($existing.ProcessId)). Monitorando..." -ForegroundColor Yellow
        Start-Sleep -Seconds 5
        continue
    }

    Write-Host "[watchdog] Iniciando Engine..." -ForegroundColor Green
    & $Python $Engine
    $exitCode = $LASTEXITCODE

    Write-Host "[watchdog] Engine encerrou (codigo $exitCode)." -ForegroundColor Yellow
    Write-Host "[watchdog] Reinicio automatico em 4 segundos..." -ForegroundColor Yellow
    Start-Sleep -Seconds 4
}
