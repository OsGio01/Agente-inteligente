param(
    [ValidateSet("auto", "review", "review-all", "full", "release", "scan", "analyze", "propose")]
    [string]$Action = "auto",
    [string]$Repo = "",
    [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($Repo)) {
    $Repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
} else {
    $Repo = (Resolve-Path $Repo).Path
}

$localCli = Join-Path $Repo ".venv\Scripts\agente-versionado-cli.exe"
if (Test-Path $localCli) {
    $cli = $localCli
} elseif (Get-Command agente-versionado-cli -ErrorAction SilentlyContinue) {
    $cli = "agente-versionado-cli"
} else {
    throw "No se encontró agente-versionado-cli. Instala el proyecto o usa el .venv del repositorio."
}

function Invoke-Cli {
    param([string[]]$Arguments)
    & $cli @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "El comando falló: $cli $($Arguments -join ' ')"
    }
}

switch ($Action) {
    "scan" {
        Write-Host "=== SCAN ===" -ForegroundColor Cyan
        Invoke-Cli @("scan", "--repo", $Repo, "--branch", $Branch)
    }
    "analyze" {
        Write-Host "=== ANALYZE ===" -ForegroundColor Cyan
        Invoke-Cli @("analyze", "--repo", $Repo, "--branch", $Branch)
    }
    "propose" {
        Write-Host "=== PROPOSE ===" -ForegroundColor Cyan
        Invoke-Cli @("propose", "--repo", $Repo, "--branch", $Branch)
    }
    "auto" {
        Write-Host "=== SCAN ===" -ForegroundColor Cyan
        Invoke-Cli @("scan", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== ANALYZE ===" -ForegroundColor Cyan
        Invoke-Cli @("analyze", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== PROPOSE ===" -ForegroundColor Cyan
        Invoke-Cli @("propose", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== PROPOSALS ===" -ForegroundColor Cyan
        Invoke-Cli @("proposals", "--repo", $Repo, "--branch", $Branch)
    }
    "review" {
        Write-Host "=== REVIEW (pendientes) ===" -ForegroundColor Cyan
        Invoke-Cli @("review", "--repo", $Repo, "--branch", $Branch)
    }
    "review-all" {
        Write-Host "=== REVIEW (todos los cambios) ===" -ForegroundColor Cyan
        Invoke-Cli @("review", "--all", "--files", "--repo", $Repo, "--branch", $Branch)
    }
    "full" {
        Write-Host "=== SCAN (completo) ===" -ForegroundColor Cyan
        Invoke-Cli @("scan", "--full", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== ANALYZE ===" -ForegroundColor Cyan
        Invoke-Cli @("analyze", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== PROPOSE ===" -ForegroundColor Cyan
        Invoke-Cli @("propose", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== REVIEW (todos los cambios) ===" -ForegroundColor Cyan
        Invoke-Cli @("review", "--all", "--files", "--repo", $Repo, "--branch", $Branch)
    }
    "release" {
        Write-Host "=== SCAN ===" -ForegroundColor Cyan
        Invoke-Cli @("scan", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== ANALYZE ===" -ForegroundColor Cyan
        Invoke-Cli @("analyze", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== PROPOSE ===" -ForegroundColor Cyan
        Invoke-Cli @("propose", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== REVIEW (todos los cambios) ===" -ForegroundColor Cyan
        Invoke-Cli @("review", "--all", "--repo", $Repo, "--branch", $Branch)
        Write-Host "`n=== PROPOSALS ===" -ForegroundColor Cyan
        Invoke-Cli @("proposals", "--repo", $Repo, "--branch", $Branch)

        $id = Read-Host "`nID de propuesta (Enter para salir)"
        if ([string]::IsNullOrWhiteSpace($id)) { return }

        Write-Host "`n=== SHOW PROPOSAL ===" -ForegroundColor Cyan
        Invoke-Cli @("show-proposal", $id, "--repo", $Repo, "--branch", $Branch)

        $decision = Read-Host "`nDecision [approve/reject/postpone/cancelar]"
        if ([string]::IsNullOrWhiteSpace($decision) -or $decision -eq "cancelar") { return }

        Invoke-Cli @("decide", $id, $decision, "--repo", $Repo, "--branch", $Branch)
        if ($decision -ne "approve") { return }

        Write-Host "`nADVERTENCIA: apply actualizara version, creara commit y etiqueta. No hace push." -ForegroundColor Yellow
        $confirm = Read-Host "Escribe APLICAR para confirmar"
        if ($confirm -ne "APLICAR") {
            Write-Host "Aplicacion cancelada."
            return
        }

        Write-Host "`n=== APPLY ===" -ForegroundColor Cyan
        Invoke-Cli @("apply", $id, "--repo", $Repo, "--branch", $Branch)
        Write-Host "`nVersion aplicada correctamente." -ForegroundColor Green
    }
}
