#!/usr/bin/env bash
set -euo pipefail

ACTION="${1:-auto}"
REPO="${REPO:-$PWD}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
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
  comandos)
    run comandos ;;
  release|publish)
    echo "=== RELEASE (automatico) ==="
    run release --repo "$REPO" --branch "$BRANCH" --push ask ;;
  *)
    echo "Uso: $0 {auto|review|review-all|full|release|publish|comandos|scan|analyze|propose}" >&2
    exit 2 ;;
esac
