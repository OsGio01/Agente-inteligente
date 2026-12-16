"""Agrupación de cambios que no se pueden separar con seguridad.

En el MVP no se intenta dividir un conjunto de cambios pendientes: si no hay
evidencia suficiente para tratarlos por separado, se agrupan y prevalece el
impacto mayor, tal como establece la regla del proyecto.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from agente_versionado.analyzer.models import (
    BumpLevel,
    Confidence,
    highest,
    weakest,
)


@dataclass(frozen=True)
class PendingChange:
    """Cambio analizado que aún no pertenece a una versión publicada."""

    commit_id: int
    classification: BumpLevel
    confidence: Confidence


@dataclass(frozen=True)
class ChangeGroup:
    """Grupo de cambios con su impacto prevaleciente."""

    classification: BumpLevel
    confidence: Confidence
    rationale: str
    commit_ids: tuple[int, ...]


def build_pending_group(changes: Sequence[PendingChange]) -> ChangeGroup | None:
    """Construye un grupo único con los cambios pendientes, si existen."""
    if not changes:
        return None
    classification = highest([change.classification for change in changes])
    confidence = weakest([change.confidence for change in changes])
    rationale = (
        f"No es posible separar con seguridad {len(changes)} cambio(s) pendiente(s); "
        f"prevalece el impacto mayor ({classification.value})."
    )
    return ChangeGroup(
        classification=classification,
        confidence=confidence,
        rationale=rationale,
        commit_ids=tuple(change.commit_id for change in changes),
    )
