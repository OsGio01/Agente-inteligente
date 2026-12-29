param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot

function Write-Step($message) {
    Write-Host "[agente-versionado] $message" -ForegroundColor Cyan
}

Write-Step "Instalando/actualizando Agente de versionado (Opción A, uso por --repo)"

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python no está disponible en PATH."
}

Write-Step "Asegurando pipx..."
python -m pip install --user pipx | Out-Null
python -m pipx ensurepath | Out-Null

$forceArg = @()
if ($Force) { $forceArg = @("--force") }

Write-Step "Instalando paquete desde $repoRoot"
python -m pipx install @forceArg $repoRoot

Write-Step "Instalación completa. Cierra y abre la terminal si es la primera vez que usas pipx."
Write-Host ""
Write-Host "Uso recomendado (BD aislada por repositorio):"
Write-Host "  agente-versionado-cli scan --repo C:\ruta\mi-proyecto --branch main"
Write-Host "  agente-versionado-cli analyze --repo C:\ruta\mi-proyecto --branch main"
Write-Host "  agente-versionado-cli propose --repo C:\ruta\mi-proyecto --branch main"
Write-Host ""
Write-Host "Para actualizar después de cambios en el agente:"
Write-Host "  python -m pipx install --force `"$repoRoot`""