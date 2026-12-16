"""Orquestación del escaneo de un repositorio.

El escaneo se compone de tres fases:

1. Ingesta de los eventos dejados por el hook ``post-commit``.
2. Reconciliación: se recorre el historial (completo la primera vez, o desde el
   marcador guardado por rama) y se encolan los commits que falten.
3. Procesamiento de los eventos pendientes, con progreso reanudable: si el
   proceso se interrumpe, lo ya guardado no se repite.

Al finalizar se actualizan los marcadores de rama y la pertenencia de cada
commit a la rama principal (integraciones).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from agente_versionado.events import EventSpool
from agente_versionado.git_client import GitCommandError
from agente_versionado.git_repository import GitRepository
from agente_versionado.storage import AgentStore


class ScanError(Exception):
    """No se pudo completar el escaneo del repositorio."""


@dataclass(frozen=True)
class ScanProgress:
    """Avance del procesamiento de commits."""

    processed: int
    total: int
    branch: str | None
    sha: str


ProgressCallback = Callable[[ScanProgress], None]


@dataclass(frozen=True)
class ScanSummary:
    """Resultado de un escaneo."""

    branches: int
    hook_events: int
    reconciliation_events: int
    processed: int
    errors: int
    new_integrations: int
    total_commits: int


class Scanner:
    """Coordina hook, reconciliación, análisis y marcadores."""

    def __init__(
        self,
        repository: GitRepository,
        store: AgentStore,
        spool: EventSpool,
        progress: ProgressCallback | None = None,
    ) -> None:
        self.repository = repository
        self.store = store
        self.spool = spool
        self.progress = progress

    def scan(self, *, full: bool = False) -> ScanSummary:
        """Ejecuta un escaneo completo o incremental.

        Args:
            full: Si es ``True`` ignora los marcadores guardados y recorre todo
                el historial. Los commits ya analizados se omiten igualmente.

        Raises:
            ScanError: Si la rama principal no existe o el repositorio no tiene
                ramas locales.
        """
        if self.repository.main_branch_sha() is None:
            raise ScanError(
                "La rama principal configurada no existe en el repositorio: "
                f"{self.repository.main_branch!r}"
            )

        hook_events = self.spool.ingest(self.store)
        branches = self.repository.branches()
        if not branches:
            raise ScanError("El repositorio no tiene ramas locales")

        repo_key = str(self.repository.path.resolve())
        reconciliation_events = 0
        for branch in branches:
            marker = None if full else self.store.get_marker(repo_key, branch.name)
            if marker is not None and not self.repository.commit_exists(marker):
                # La rama fue reescrita (rebase o force-push): se relee completa.
                marker = None
            revs = [branch.name] if marker is None else [f"{marker}..{branch.name}"]
            new_shas = [
                sha
                for sha in self.repository.commit_shas(revs)
                if not self.store.commit_exists(sha) and not self.store.has_event(sha)
            ]
            reconciliation_events += self.store.enqueue_events(
                new_shas, branch.name, "reconciliacion"
            )

        events = self.store.pending_events()
        total = len(events)
        processed = 0
        errors = 0
        for event in events:
            branch = event.branch or self.repository.current_branch()
            try:
                detail = self.repository.show_commit(event.sha)
            except GitCommandError as exc:
                self.store.mark_event_error(event.id, str(exc))
                errors += 1
            else:
                self.store.record_commit(
                    event.id, detail.commit, detail.files, branch or "desconocida"
                )
                processed += 1

            if self.progress is not None:
                self.progress(
                    ScanProgress(
                        processed=processed + errors,
                        total=total,
                        branch=branch,
                        sha=event.sha,
                    )
                )

        for branch in branches:
            self.store.set_marker(repo_key, branch.name, branch.sha)

        new_integrations = self._update_integrations()
        return ScanSummary(
            branches=len(branches),
            hook_events=hook_events,
            reconciliation_events=reconciliation_events,
            processed=processed,
            errors=errors,
            new_integrations=new_integrations,
            total_commits=self.store.count_commits(),
        )

    def _update_integrations(self) -> int:
        """Marca qué commits pertenecen ya a la rama principal.

        Returns:
            Cantidad de commits que pasaron a estar integrados en esta pasada.
        """
        main_branch = self.repository.main_branch
        main_shas = set(self.repository.commit_shas([main_branch]))
        previous = self.store.integration_status(main_branch)

        updates: list[tuple[str, int]] = []
        new_integrations = 0
        for sha in self.store.all_commit_shas():
            integrated = 1 if sha in main_shas else 0
            if previous.get(sha) == integrated:
                continue
            updates.append((sha, integrated))
            if integrated:
                new_integrations += 1

        self.store.upsert_integrations(main_branch, updates)
        return new_integrations
