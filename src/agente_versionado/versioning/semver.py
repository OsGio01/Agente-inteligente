"""Utilidades de versión semántica (SemVer 2.0.0, subconjunto del MVP).

El agente solo necesita versiones estables ``MAJOR.MINOR.PATCH`` con un prefijo
opcional (por ejemplo ``v1.2.3``). No se implementan pre-releases ni metadatos
de compilación.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from agente_versionado.analyzer.models import BumpLevel

_SEMVER_RE = re.compile(r"^(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)$")


class VersionError(ValueError):
    """La versión no tiene un formato SemVer válido."""


@dataclass(frozen=True, order=True)
class SemVer:
    """Versión semántica estable."""

    major: int
    minor: int
    patch: int

    def __post_init__(self) -> None:
        for name in ("major", "minor", "patch"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise VersionError(f"El componente {name} debe ser un entero >= 0: {value!r}")

    @classmethod
    def parse(cls, text: str, *, prefix: str = "v") -> SemVer:
        """Interpreta una versión con prefijo opcional."""
        raw = text.strip()
        if prefix and raw.startswith(prefix):
            raw = raw[len(prefix) :]
        match = _SEMVER_RE.fullmatch(raw)
        if match is None:
            raise VersionError(f"Versión SemVer inválida: {text!r}")
        return cls(
            major=int(match.group("major")),
            minor=int(match.group("minor")),
            patch=int(match.group("patch")),
        )

    def bump(self, level: BumpLevel) -> SemVer:
        """Calcula la siguiente versión según el nivel de impacto."""
        if level is BumpLevel.MAJOR:
            return SemVer(self.major + 1, 0, 0)
        if level is BumpLevel.MINOR:
            return SemVer(self.major, self.minor + 1, 0)
        if level is BumpLevel.PATCH:
            return SemVer(self.major, self.minor, self.patch + 1)
        if level is BumpLevel.SIN_INCREMENTO:
            return self
        raise VersionError(f"No se puede calcular una versión para el nivel {level.value!r}")

    def format(self, *, prefix: str = "v") -> str:
        return f"{prefix}{self.major}.{self.minor}.{self.patch}"

    def __str__(self) -> str:
        return self.format(prefix="")
