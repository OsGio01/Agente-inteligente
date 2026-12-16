"""Pruebas de la lectura de mensajes de commit."""

import pytest

from agente_versionado.analyzer.messages import parse_message
from agente_versionado.analyzer.models import BumpLevel


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("feat: agrega exportación", BumpLevel.MINOR),
        ("feat(ui): nueva pestaña", BumpLevel.MINOR),
        ("fix: corrige división por cero", BumpLevel.PATCH),
        ("perf(core): acelera consulta", BumpLevel.PATCH),
        ("refactor: reorganiza módulo", BumpLevel.PATCH),
        ("docs: actualiza guía", BumpLevel.SIN_INCREMENTO),
        ("test: agrega casos límite", BumpLevel.SIN_INCREMENTO),
        ("style: aplica formato", BumpLevel.SIN_INCREMENTO),
        ("chore: limpia configuración", BumpLevel.SIN_INCREMENTO),
        ("ci: ajusta flujo de trabajo", BumpLevel.SIN_INCREMENTO),
    ],
)
def test_conventional_types(message: str, expected: BumpLevel) -> None:
    signal = parse_message(message)

    assert signal is not None
    assert signal.level is expected
    assert signal.conventional


def test_exclamation_marks_breaking() -> None:
    signal = parse_message("feat(api)!: elimina soporte de v1")

    assert signal is not None
    assert signal.level is BumpLevel.MAJOR


def test_breaking_change_footer() -> None:
    signal = parse_message("feat: nuevo motor\n\nBREAKING CHANGE: cambia el formato de salida")

    assert signal is not None
    assert signal.level is BumpLevel.MAJOR


def test_breaking_change_without_conventional_prefix() -> None:
    signal = parse_message("Reescribe el motor\n\nBREAKING-CHANGE: cambia la API")

    assert signal is not None
    assert signal.level is BumpLevel.MAJOR
    assert not signal.conventional


def test_non_conventional_message_has_no_signal() -> None:
    assert parse_message("actualicé cosas varias") is None
    assert parse_message("") is None


def test_unknown_type_has_no_signal() -> None:
    assert parse_message("script: genera reporte") is None
