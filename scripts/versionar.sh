#!/usr/bin/env bash
set -euo pipefail

ACTION="${1:-auto}"
REPO="${REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
BRANCH="${BRANCH:-main}"

if [[ -x "$REPO/.venv/bin/agente-versionado-cli" ]]; then
  CLI="$REPO/.venv/bin/agente-versionado-cli"
elif command -v agente-versionado-cli >/dev/null 2>&1; then
  CLI="agente-versionado-cli"
else
  echo "[ERROR] No se encontró agente-versionado-cli." >&2
  exit 1
fi

run() { "$CLI" "$@"; }

case "$ACTION" in
  scan)
    echo "=== SCAN ==="; run scan --repo "$REPO" --branch "$BRANCH" ;;
  analyze)
    echo "=== ANALYZE ==="; run analyze --repo "$REPO" --branch "$BRANCH" ;;
  propose)
    echo "=== PROPOSE ==="; run propose --repo "$REPO" --branch "$BRANCH" ;;
  auto)
    echo "=== SCAN ==="; run scan --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== ANALYZE ==="; run analyze --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== PROPOSE ==="; run propose --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== PROPOSALS ==="; run proposals --repo "$REPO" --branch "$BRANCH" ;;
  review)
    echo "=== REVIEW (pendientes) ==="; run review --repo "$REPO" --branch "$BRANCH" ;;
  review-all)
    echo "=== REVIEW (todos los cambios) ==="; run review --all --files --repo "$REPO" --branch "$BRANCH" ;;
  full)
    echo "=== SCAN (completo) ==="; run scan --full --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== ANALYZE ==="; run analyze --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== PROPOSE ==="; run propose --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== REVIEW (todos los cambios) ==="; run review --all --files --repo "$REPO" --branch "$BRANCH" ;;
  release)
    echo "=== SCAN ==="; run scan --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== ANALYZE ==="; run analyze --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== PROPOSE ==="; run propose --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== REVIEW (todos los cambios) ==="; run review --all --repo "$REPO" --branch "$BRANCH"
    echo; echo "=== PROPOSALS ==="; run proposals --repo "$REPO" --branch "$BRANCH"
    echo; read -r -p "ID de propuesta (Enter para salir): " ID
    [[ -z "$ID" ]] && exit 0
    echo; echo "=== SHOW PROPOSAL ==="; run show-proposal "$ID" --repo "$REPO" --branch "$BRANCH"
    echo; read -r -p "Decision [approve/reject/postpone/cancelar]: " DECISION
    [[ -z "$DECISION" || "$DECISION" == "cancelar" ]] && exit 0
    run decide "$ID" "$DECISION" --repo "$REPO" --branch "$BRANCH"
    [[ "$DECISION" != "approve" ]] && exit 0
    echo; read -r -p "Escribe APLICAR para confirmar: " CONFIRM
    [[ "$CONFIRM" != "APLICAR" ]] && { echo "Aplicacion cancelada."; exit 0; }
    echo; echo "=== APPLY ==="; run apply "$ID" --repo "$REPO" --branch "$BRANCH"
    echo; echo "Version aplicada correctamente." ;;
  *)
    echo "Uso: $0 {auto|review|review-all|full|release|scan|analyze|propose}" >&2
    exit 2 ;;
esac
