"""Instalación del hook ``post-commit`` en un repositorio.

El hook solo escribe un archivo de evento en el spool del agente y termina
siempre con código 0, de modo que un fallo del agente nunca bloquea el commit
del desarrollador.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agente_versionado.git_repository import GitRepository

HOOK_NAME = "post-commit"

HOOK_TEMPLATE = r"""#!/bin/sh
# Hook post-commit instalado por el agente de versionado.
# Solo registra el commit como evento; nunca bloquea la operación de Git.

spool_dir="$(git rev-parse --absolute-git-dir 2>/dev/null)/agente/events"
mkdir -p "$spool_dir" 2>/dev/null || exit 0

sha="$(git rev-parse HEAD 2>/dev/null)" || exit 0
branch="$(git symbolic-ref --quiet --short HEAD 2>/dev/null || echo detached)"
timestamp="$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo unknown)"

printf '%s\t%s\t%s\n' "$sha" "$branch" "$timestamp" > "$spool_dir/$sha.event" 2>/dev/null
exit 0
"""


@dataclass(frozen=True)
class HookInstallation:
    """Resultado de instalar el hook."""

    path: Path
    backup: Path | None = None
    changed: bool = True


def install_hook(repository: GitRepository) -> HookInstallation:
    """Instala (o actualiza) el hook en ``.git/hooks/post-commit``.

    Si ya existe un hook distinto, se conserva una copia de respaldo antes de
    reemplazarlo.
    """
    hooks_dir = repository.git_dir / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    target = hooks_dir / HOOK_NAME

    backup: Path | None = None
    if target.exists():
        current = target.read_text(encoding="utf-8", errors="replace")
        if current == HOOK_TEMPLATE:
            return HookInstallation(path=target, changed=False)
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        backup = target.with_name(f"{HOOK_NAME}.backup-{stamp}")
        target.replace(backup)

    target.write_text(HOOK_TEMPLATE, encoding="utf-8", newline="\n")
    try:
        target.chmod(0o755)
    except OSError:
        pass
    return HookInstallation(path=target, backup=backup)
