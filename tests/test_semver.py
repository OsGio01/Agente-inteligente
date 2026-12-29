"""Pruebas del manejo de versiones semánticas."""

import pytest

from agente_versionado.analyzer.models import BumpLevel
from agente_versionado.versioning.semver import SemVer, VersionError


def test_parse_with_and_without_prefix() -> None:
    assert SemVer.parse("v1.2.3") == SemVer(1, 2, 3)
    assert SemVer.parse("1.2.3", prefix="") == SemVer(1, 2, 3)
    assert SemVer.parse("ver-0.10.0", prefix="ver-") == SemVer(0, 10, 0)


@pytest.mark.parametrize("value", ["1", "v1.2", "01.2.3", "v1.2.3-beta", "foo"])
def test_parse_invalid(value: str) -> None:
    with pytest.raises(VersionError):
        SemVer.parse(value)


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (BumpLevel.MAJOR, "2.0.0"),
        (BumpLevel.MINOR, "1.3.0"),
        (BumpLevel.PATCH, "1.2.4"),
        (BumpLevel.SIN_INCREMENTO, "1.2.3"),
    ],
)
def test_bump(level: BumpLevel, expected: str) -> None:
    assert SemVer.parse("1.2.3", prefix="").bump(level) == SemVer.parse(expected, prefix="")


def test_bump_unknown_level_raises() -> None:
    with pytest.raises(VersionError):
        SemVer.parse("1.2.3", prefix="").bump(BumpLevel.SIN_DETERMINAR)


def test_format() -> None:
    assert SemVer(1, 2, 3).format() == "v1.2.3"
    assert SemVer(1, 2, 3).format(prefix="") == "1.2.3"
