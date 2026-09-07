param(
    [ValidateSet("status","backup","test","write")]
    [string]$Action = "status",

    [string]$Path,
    [string]$Content
)

$ErrorActionPreference = "Stop"

$Project = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path.TrimEnd("\")
$BackupDir = Join-Path $PSScriptRoot "backups"

function Get-SafePath {
    param([string]$RelativePath)

    if ([string]::IsNullOrWhiteSpace($RelativePath)) {
        throw "Informe um caminho relativo dentro do projeto."
    }

    if ([IO.Path]::IsPathRooted($RelativePath)) {
        throw "Caminhos absolutos nao sao permitidos."
    }

    $Full = [IO.Path]::GetFullPath((Join-Path $Project $RelativePath))
    $Prefix = $Project + "\"

    if (-not $Full.StartsWith(
        $Prefix,
        [System.StringComparison]::OrdinalIgnoreCase
    )) {
        throw "BLOQUEADO: tentativa de acessar fora do projeto."
    }

    return $Full
}

switch ($Action) {

    "status" {
        Write-Host "Projeto: $Project"

        if (Get-Command git.exe -ErrorAction SilentlyContinue) {
            Set-Location $Project
            git status --short
        }
        else {
            Write-Host "Git nao encontrado."
        }
    }

    "backup" {
        New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

        $Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
        $Zip = Join-Path $BackupDir "cortaai_$Stamp.zip"

        $Tar = Get-Command tar.exe -ErrorAction SilentlyContinue

        if ($Tar) {
            & $Tar.Source `
                -a -c `
                -f $Zip `
                --exclude=.git `
                --exclude=.venv `
                --exclude=node_modules `
                --exclude=.cortaai-automation `
                -C $Project .
        }
        else {
            $Items = Get-ChildItem $Project -Force |
                Where-Object {
                    $_.Name -notin @(
                        ".git",
                        ".venv",
                        "node_modules",
                        ".cortaai-automation"
                    )
                }

            Compress-Archive `
                -Path $Items.FullName `
                -DestinationPath $Zip `
                -CompressionLevel Fastest
        }

        Write-Host "Backup criado: $Zip"
    }

    "test" {
        Write-Host "`n=== TESTE PYTHON ==="

        $Python = Join-Path $Project ".venv\Scripts\python.exe"

        if (-not (Test-Path $Python)) {
            $P = Get-Command python.exe -ErrorAction SilentlyContinue
            if ($P) {
                $Python = $P.Source
            }
            else {
                Write-Host "Python nao encontrado."
                $Python = $null
            }
        }

        if ($Python) {
            $Files = Get-ChildItem $Project -Recurse -Filter *.py -File |
                Where-Object {
                    $_.FullName -notmatch '\\\.venv\\|\\node_modules\\|\\\.git\\'
                }

            $Errors = 0

            foreach ($File in $Files) {
                & $Python -m py_compile $File.FullName

                if ($LASTEXITCODE -ne 0) {
                    $Errors++
                }
            }

            if ($Errors -eq 0) {
                Write-Host "Python: OK ($($Files.Count) arquivos verificados)"
            }
            else {
                Write-Host "Python: $Errors erro(s) encontrado(s)"
            }
        }

        Write-Host "`n=== TESTE NODE ==="

        if (Test-Path (Join-Path $Project "package.json")) {
            $Npm = Get-Command npm.cmd -ErrorAction SilentlyContinue

            if ($Npm) {
                Set-Location $Project
                & $Npm.Source test --if-present
            }
            else {
                Write-Host "npm nao encontrado."
            }
        }
        else {
            Write-Host "package.json nao encontrado; teste Node ignorado."
        }

        Write-Host "`n=== GIT ==="

        if (Get-Command git.exe -ErrorAction SilentlyContinue) {
            Set-Location $Project
            git status --short
        }

        Write-Host "`nTestes finalizados."
    }

    "write" {
        $Target = Get-SafePath $Path

        # Backup individual antes de alterar
        if (Test-Path $Target) {
            $Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
            $SafeName = ($Path -replace '[\\/:*?"<>|]', "_")
            $Copy = Join-Path $BackupDir "${Stamp}_$SafeName"

            New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
            Copy-Item $Target $Copy -Force

            Write-Host "Backup do arquivo: $Copy"
        }

        $Parent = Split-Path $Target -Parent
        New-Item -ItemType Directory -Force -Path $Parent | Out-Null

        Set-Content `
            -LiteralPath $Target `
            -Value $Content `
            -Encoding UTF8

        Write-Host "Arquivo atualizado: $Target"
    }
}
