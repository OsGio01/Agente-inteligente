"""Pruebas del clasificador SemVer y del cálculo de confianza."""

from agente_versionado.analyzer.classifier import classify
from agente_versionado.analyzer.diff_analysis import FileImpact
from agente_versionado.analyzer.messages import parse_message
from agente_versionado.analyzer.models import (
    ApiChange,
    ApiDiff,
    BumpLevel,
    Confidence,
    MessageSignal,
)

_DOCS = FileImpact(categories={"docs": ("README.md",)})
_PYTHON = FileImpact(categories={"python": ("app.py",)})
_OTHER_CODE = FileImpact(categories={"other_code": ("app.ts",)}, unanalyzable=("app.ts",))


def _api(*changes: ApiChange, analyzed: int = 1, skipped: tuple[str, ...] = ()) -> ApiDiff:
    return ApiDiff(changes=changes, analyzed_files=analyzed, skipped_files=skipped)


def test_api_removal_agrees_with_breaking_message() -> None:
    api = _api(
        ApiChange(BumpLevel.MAJOR, "funcion_eliminada", "app.py:vieja", "se elimina 'vieja'")
    )

    result = classify(parse_message("feat!: elimina función vieja"), api, _PYTHON)

    assert result.classification is BumpLevel.MAJOR
    assert result.confidence is Confidence.ALTA
    assert result.is_definitive
    assert not result.warnings


def test_body_change_agrees_with_fix_message() -> None:
    api = _api(ApiChange(BumpLevel.PATCH, "cuerpo", "app.py:f", "cambia el cuerpo de 'f'"))

    result = classify(parse_message("fix: corrige cálculo"), api, _PYTHON)

    assert result.classification is BumpLevel.PATCH
    assert result.confidence is Confidence.ALTA
    assert result.is_definitive


def test_without_message_confidence_is_medium() -> None:
    api = _api(ApiChange(BumpLevel.MINOR, "funcion_agregada", "app.py:nueva", "se agrega 'nueva'"))

    result = classify(None, api, _PYTHON)

    assert result.classification is BumpLevel.MINOR
    assert result.confidence is Confidence.MEDIA
    assert result.is_definitive


def test_diff_prevails_over_contradicting_message() -> None:
    api = _api(ApiChange(BumpLevel.MINOR, "funcion_agregada", "app.py:nueva", "se agrega 'nueva'"))

    result = classify(parse_message("fix: agrega función nueva"), api, _PYTHON)

    assert result.classification is BumpLevel.MINOR
    assert result.proposed_classification is BumpLevel.MINOR
    assert result.confidence is Confidence.BAJA
    assert not result.is_definitive
    assert any("prevalece el diff" in warning for warning in result.warnings)


def test_breaking_message_against_minor_diff_prevails_diff() -> None:
    api = _api(ApiChange(BumpLevel.MINOR, "funcion_agregada", "app.py:nueva", "se agrega 'nueva'"))

    result = classify(parse_message("feat!.: algo"), api, _PYTHON)

    # El mensaje no es una señal reconocible: se usa solo la evidencia del diff.
    assert result.classification is BumpLevel.MINOR


def test_docs_only_agrees_with_docs_message() -> None:
    result = classify(parse_message("docs: actualiza readme"), None, _DOCS)

    assert result.classification is BumpLevel.SIN_INCREMENTO
    assert result.confidence is Confidence.ALTA
    assert result.is_definitive


def test_docs_only_without_message_is_medium() -> None:
    result = classify(None, None, _DOCS)

    assert result.classification is BumpLevel.SIN_INCREMENTO
    assert result.confidence is Confidence.MEDIA


def test_unanalyzable_code_takes_higher_message_estimate() -> None:
    result = classify(parse_message("feat: nueva pantalla"), None, _OTHER_CODE)

    assert result.classification is BumpLevel.MINOR
    assert result.confidence is Confidence.BAJA
    assert not result.is_definitive
    assert any("no es analizable" in warning for warning in result.warnings)


def test_unanalyzable_code_without_message_is_low_confidence_patch() -> None:
    result = classify(None, None, _OTHER_CODE)

    assert result.classification is BumpLevel.PATCH
    assert result.confidence is Confidence.BAJA
    assert not result.is_definitive


def test_skipped_python_file_lowers_confidence() -> None:
    api = _api(
        ApiChange(BumpLevel.PATCH, "cuerpo", "app.py:f", "cambia el cuerpo de 'f'"),
        skipped=("enorme.py",),
    )

    result = classify(parse_message("fix: corrige"), api, _PYTHON)

    assert result.confidence is Confidence.BAJA
    assert not result.is_definitive
    assert any("enorme.py" in warning for warning in result.warnings)


def test_python_body_change_without_message_is_medium() -> None:
    result = classify(None, _api(analyzed=1), _PYTHON)

    assert result.classification is BumpLevel.PATCH
    assert result.confidence is Confidence.MEDIA


def test_evidence_lists_all_sources_and_justification_includes_them() -> None:
    api = _api(ApiChange(BumpLevel.MINOR, "funcion_agregada", "app.py:nueva", "se agrega 'nueva'"))
    message = MessageSignal(BumpLevel.MINOR, "feat: nueva", True)

    result = classify(message, api, _PYTHON)

    sources = [item.source for item in result.evidence]
    assert sources == ["archivos", "api", "mensaje"]
    assert "Clasificación MINOR con confianza ALTA" in result.justification
    assert "se agrega 'nueva'" in result.justification
