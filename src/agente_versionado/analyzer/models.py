"""Modelos del análisis de cambios.

Define los niveles de impacto SemVer, la confianza, las evidencias y los
resultados que produce el clasificador. Son objetos inmutables y sin
dependencias de Git ni de SQLite, de modo que se pueden probar de forma aislada.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class BumpLevel(StrEnum):
    """Incremento de versión propuesto."""

    MAJOR = "MAJOR"
    MINOR = "MINOR"
    PATCH = "PATCH"
    SIN_INCREMENTO = "SIN_INCREMENTO"
    SIN_DETERMINAR = "SIN_DETERMINAR"


class Confidence(StrEnum):
    """Grado de confianza de una clasificación."""

    ALTA = "ALTA"
    MEDIA = "MEDIA"
    BAJA = "BAJA"


_LEVEL_ORDER = {
    BumpLevel.SIN_INCREMENTO: 0,
    BumpLevel.PATCH: 1,
    BumpLevel.MINOR: 2,
    BumpLevel.MAJOR: 3,
}

_CONFIDENCE_ORDER = {
    Confidence.BAJA: 0,
    Confidence.MEDIA: 1,
    Confidence.ALTA: 2,
}


def level_rank(level: BumpLevel) -> int:
    """Posición del impacto en la escala SemVer (-1 para SIN_DETERMINAR)."""
    return _LEVEL_ORDER.get(level, -1)


def highest(levels: list[BumpLevel] | tuple[BumpLevel, ...]) -> BumpLevel:
    """Devuelve el impacto mayor: MAJOR > MINOR > PATCH > SIN_INCREMENTO.

    Los valores SIN_DETERMINAR no participan de la comparación; si no hay
    ningún impacto conocido se devuelve SIN_INCREMENTO.
    """
    known = [level for level in levels if level in _LEVEL_ORDER]
    if not known:
        return BumpLevel.SIN_INCREMENTO
    return max(known, key=level_rank)


def weakest(confidences: list[Confidence] | tuple[Confidence, ...]) -> Confidence:
    """Devuelve la confianza más baja de un conjunto."""
    if not confidences:
        return Confidence.BAJA
    return min(confidences, key=lambda confidence: _CONFIDENCE_ORDER[confidence])


@dataclass(frozen=True)
class ApiChange:
    """Cambio detectado en la API pública de un módulo."""

    impact: BumpLevel
    kind: str
    symbol: str
    description: str


@dataclass(frozen=True)
class ApiDiff:
    """Resultado de comparar la API pública antes y después de un commit."""

    changes: tuple[ApiChange, ...] = ()
    analyzed_files: int = 0
    skipped_files: tuple[str, ...] = ()

    @property
    def level(self) -> BumpLevel:
        return highest(tuple(change.impact for change in self.changes))

    @property
    def has_skipped(self) -> bool:
        return bool(self.skipped_files)


@dataclass(frozen=True)
class MessageSignal:
    """Señal obtenida del mensaje del commit."""

    level: BumpLevel
    summary: str
    conventional: bool


@dataclass(frozen=True)
class Evidence:
    """Evidencia que respalda una clasificación."""

    source: str
    impact: BumpLevel
    description: str

    def to_dict(self) -> dict[str, str]:
        return {
            "source": self.source,
            "impact": self.impact.value,
            "description": self.description,
        }


@dataclass(frozen=True)
class AnalysisResult:
    """Resultado completo del análisis de un commit."""

    classification: BumpLevel
    proposed_classification: BumpLevel
    confidence: Confidence
    justification: str
    evidence: tuple[Evidence, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
    is_definitive: bool = True
