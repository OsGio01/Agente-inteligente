"""Clasificador SemVer a partir de las señales del commit.

Combina tres evidencias independientes: los cambios en la API pública, la
naturaleza de los archivos afectados y el mensaje del commit. Si el mensaje y el
diff discrepan, prevalece el diff (evidencia objetiva) y el resultado queda como
no definitivo con confianza BAJA.
"""

from __future__ import annotations

from agente_versionado.analyzer.diff_analysis import FileImpact
from agente_versionado.analyzer.models import (
    AnalysisResult,
    ApiDiff,
    BumpLevel,
    Confidence,
    Evidence,
    MessageSignal,
    highest,
    level_rank,
)

_MAX_LISTED_CHANGES = 5


def classify(
    message: MessageSignal | None,
    api: ApiDiff | None,
    files: FileImpact,
) -> AnalysisResult:
    """Produce la clasificación, confianza, evidencias y justificación."""
    evidence: list[Evidence] = [Evidence("archivos", files.level, files.describe())]
    warnings: list[str] = []

    if api is not None and api.analyzed_files > 0:
        evidence.append(Evidence("api", api.level, _describe_api(api)))
        if api.has_skipped:
            warnings.append("No se pudieron analizar por completo: " + ", ".join(api.skipped_files))
    if message is not None:
        evidence.append(
            Evidence(
                "mensaje",
                message.level,
                f"El mensaje '{message.summary}' sugiere {message.level.value}.",
            )
        )

    objective = highest([files.level, api.level if api is not None else BumpLevel.SIN_INCREMENTO])
    unanalyzable = files.has_unanalyzable or (api is not None and api.has_skipped)
    if files.has_unanalyzable:
        warnings.append("Hay archivos sin análisis estructurado: " + ", ".join(files.unanalyzable))

    if message is None:
        classification = objective
        confidence = Confidence.BAJA if unanalyzable else Confidence.MEDIA
    elif message.level == objective:
        classification = objective
        confidence = Confidence.BAJA if unanalyzable else Confidence.ALTA
    elif unanalyzable and level_rank(message.level) > level_rank(objective):
        classification = message.level
        confidence = Confidence.BAJA
        warnings.append(
            "El código no es analizable por completo; se toma la estimación del "
            "mensaje para no subestimar el impacto."
        )
    else:
        classification = objective
        confidence = Confidence.BAJA
        warnings.append(
            f"El mensaje sugiere {message.level.value} pero el diff indica "
            f"{objective.value}; prevalece el diff."
        )

    is_definitive = confidence is not Confidence.BAJA
    if not is_definitive:
        warnings.append("El resultado no es definitivo y requiere revisión manual.")

    justification = " ".join(
        [f"Clasificación {classification.value} con confianza {confidence.value}."]
        + [item.description for item in evidence]
        + warnings
    )

    return AnalysisResult(
        classification=classification,
        proposed_classification=objective,
        confidence=confidence,
        justification=justification,
        evidence=tuple(evidence),
        warnings=tuple(warnings),
        is_definitive=is_definitive,
    )


def _describe_api(api: ApiDiff) -> str:
    if not api.changes:
        return f"La API pública no cambia en {api.analyzed_files} archivo(s) analizado(s)."
    descriptions = [change.description for change in api.changes[:_MAX_LISTED_CHANGES]]
    text = "API pública: " + "; ".join(descriptions)
    remaining = len(api.changes) - _MAX_LISTED_CHANGES
    if remaining > 0:
        text += f"; y {remaining} cambio(s) más"
    return text + "."
