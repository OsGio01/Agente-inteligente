"""Lectura de mensajes de commit según Conventional Commits.

El mensaje es una señal complementaria: nunca sustituye al diff, pero ayuda a
confirmar o contradecir el impacto detectado en el código.
"""

from __future__ import annotations

import re

from agente_versionado.analyzer.models import BumpLevel, MessageSignal

_CONVENTIONAL = re.compile(
    r"^(?P<type>[A-Za-z]+)(?:\((?P<scope>[^)]*)\))?(?P<breaking>!)?:\s*(?P<subject>.+)$"
)

_TYPE_LEVELS = {
    "feat": BumpLevel.MINOR,
    "fix": BumpLevel.PATCH,
    "perf": BumpLevel.PATCH,
    "refactor": BumpLevel.PATCH,
    "docs": BumpLevel.SIN_INCREMENTO,
    "doc": BumpLevel.SIN_INCREMENTO,
    "test": BumpLevel.SIN_INCREMENTO,
    "tests": BumpLevel.SIN_INCREMENTO,
    "style": BumpLevel.SIN_INCREMENTO,
    "chore": BumpLevel.SIN_INCREMENTO,
    "ci": BumpLevel.SIN_INCREMENTO,
    "build": BumpLevel.SIN_INCREMENTO,
}

_BREAKING_MARKERS = ("BREAKING CHANGE:", "BREAKING-CHANGE:")


def parse_message(message: str) -> MessageSignal | None:
    """Interpreta un mensaje de commit.

    Returns:
        La señal SemVer del mensaje, o ``None`` si no sigue una convención
        reconocible y no declara un cambio incompatible.
    """
    text = message.strip()
    if not text:
        return None

    first_line = text.splitlines()[0].strip()
    breaking = any(marker in text for marker in _BREAKING_MARKERS)
    match = _CONVENTIONAL.match(first_line)
    if match is None:
        if breaking:
            return MessageSignal(BumpLevel.MAJOR, first_line, conventional=False)
        return None

    type_ = match.group("type").lower()
    level = _TYPE_LEVELS.get(type_)
    if level is None:
        if breaking:
            return MessageSignal(BumpLevel.MAJOR, first_line, conventional=False)
        return None

    if match.group("breaking") or breaking:
        level = BumpLevel.MAJOR
    return MessageSignal(level, first_line, conventional=True)
