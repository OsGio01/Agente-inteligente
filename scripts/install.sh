#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FORCE=""

if [[ "${1:-}" == "--force" ]]; then
  FORCE="--force"
fi

echo "[agente-versionado] Instalando/actualizando Agente de versionado (Opción A, uso por --repo)"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 no está disponible en PATH." >&2
  exit 1
fi

echo "[agente-versionado] Asegurando pipx..."
python3 -m pip install --user pipx
python3 -m pipx ensurepath

echo "[agente-versionado] Instalando paquete desde $REPO_ROOT"
python3 -m pipx install $FORCE "$REPO_ROOT"

echo "[agente-versionado] Instalación completa. Cierra y abre la terminal si es la primera vez que usas pipx."
echo
echo "Uso recomendado (BD aislada por repositorio):"
echo "  agente-versionado-cli scan --repo /ruta/mi-proyecto --branch main"
echo "  agente-versionado-cli analyze --repo /ruta/mi-proyecto --branch main"
echo "  agente-versionado-cli propose --repo /ruta/mi-proyecto --branch main"
echo
echo "Para actualizar después de cambios en el agente:"
echo "  python3 -m pipx install --force \"$REPO_ROOT\""
