"""Spool de eventos generados por el hook ``post-commit``.

El hook escribe un archivo por commit en ``.git/agente/events``. Este módulo los
lee, los encola en la base de datos y elimina el archivo una vez registrado. El
hook nunca abre SQLite: así no agrega latencia ni riesgos de bloqueo al commit.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agente_versionado.storage import AgentStore

EVENT_SUFFIX = ".event"


@dataclass(frozen=True)
class SpoolEvent:
    """Evento leído desde el spool del hook."""

    sha: str
    branch: str | None
    created_at: str | None
    path: Path


class EventSpool:
    """Directorio de eventos pendientes del hook."""

    def __init__(self, git_dir: Path | str) -> None:
        self.directory = Path(git_dir) / "agente" / "events"

    def pending_files(self) -> list[Path]:
        """Archivos de evento ordenados por nombre."""
        if not self.directory.is_dir():
            return []
        return sorted(self.directory.glob(f"*{EVENT_SUFFIX}"))

    @staticmethod
    def read(path: Path) -> SpoolEvent | None:
        """Lee un archivo de evento; devuelve ``None`` si está vacío o corrupto."""
        try:
            content = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None

        parts = content.split("\t")
        sha = parts[0].strip()
        if not sha:
            return None
        branch = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
        created_at = parts[2].strip() if len(parts) > 2 and parts[2].strip() else None
        return SpoolEvent(sha=sha, branch=branch, created_at=created_at, path=path)

    def ingest(self, store: AgentStore) -> int:
        """Encola los eventos del spool y elimina los archivos ya registrados.

        Returns:
            Cantidad de eventos nuevos encolados.
        """
        ingested = 0
        for path in self.pending_files():
            event = self.read(path)
            if event is None:
                continue
            if store.enqueue_event(event.sha, event.branch, "hook"):
                ingested += 1
            path.unlink(missing_ok=True)
        return ingested
