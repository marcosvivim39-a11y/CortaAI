$ErrorActionPreference = "Continue"

$WorkerDir = $PSScriptRoot
$PrimaryPython = Join-Path $WorkerDir ".venv\Scripts\python.exe"
$FallbackPython = "D:\CortaAI\projeto\worker\.venv\Scripts\python.exe"
$Engine = Join-Path $WorkerDir "engine.py"

if (Test-Path $PrimaryPython) {
    $Python = $PrimaryPython
} elseif (Test-Path $FallbackPython) {
    $Python = $FallbackPython
    Write-Host "[watchdog] Usando ambiente Python do CortaAI principal." -ForegroundColor Yellow
} else {
    Write-Host "[watchdog] Python do worker não encontrado." -ForegroundColor Red
    exit 1
}

Set-Location $WorkerDir

Write-Host "==============================================" -ForegroundColor Cyan
Write-Host " CortaAI Engine Watchdog" -ForegroundColor Cyan
Write-Host " Worker: $WorkerDir" -ForegroundColor DarkGray
Write-Host " Fecha esta janela para parar o watchdog." -ForegroundColor DarkGray
Write-Host "==============================================" -ForegroundColor Cyan

while ($true) {
    $existing = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match '^python(w)?\.exe$' -and
            $_.CommandLine -match '(?i)[\\/]engine\.py' -and
            $_.CommandLine -match [regex]::Escape($WorkerDir)
        } |
        Select-Object -First 1

    if ($existing) {
        Write-Host "[watchdog] Engine já ativo (PID $($existing.ProcessId)). Monitorando..." -ForegroundColor Yellow
        Start-Sleep -Seconds 5
        continue
    }

    Write-Host "[watchdog] Iniciando Engine..." -ForegroundColor Green
    & $Python $Engine
    $exitCode = $LASTEXITCODE

    Write-Host "[watchdog] Engine encerrou (código $exitCode)." -ForegroundColor Yellow
    Write-Host "[watchdog] Reinício automático em 4 segundos..." -ForegroundColor Yellow
    Start-Sleep -Seconds 4
}
