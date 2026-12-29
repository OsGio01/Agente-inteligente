"""Pruebas de detección y actualización de archivos de versión."""

from pathlib import Path

import pytest

from agente_versionado.versioning.semver import SemVer
from agente_versionado.versioning.version_source import (
    VersionSourceError,
    detect_version_source,
    file_hash,
    read_version_source,
    update_version_file,
)


def test_detect_pyproject_project_version(tmp_path: Path) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_text(
        """
[project]
name = "demo"
version = "1.2.3"
""".strip(),
        encoding="utf-8",
    )

    source = detect_version_source(tmp_path)

    assert source is not None
    assert source.kind == "pyproject:project"
    assert source.version == SemVer(1, 2, 3)


def test_detect_pyproject_poetry_version(tmp_path: Path) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_text(
        """
[tool.poetry]
name = "demo"
version = "0.4.0"
""".strip(),
        encoding="utf-8",
    )

    source = detect_version_source(tmp_path)

    assert source is not None
    assert source.kind == "pyproject:poetry"
    assert source.version == SemVer(0, 4, 0)


def test_detect_plain_version_file(tmp_path: Path) -> None:
    (tmp_path / "VERSION").write_text("2.0.0\n", encoding="utf-8")

    source = detect_version_source(tmp_path)

    assert source is not None
    assert source.kind == "plain"
    assert source.version == SemVer(2, 0, 0)


def test_configured_file_is_used(tmp_path: Path) -> None:
    (tmp_path / "VERSION").write_text("2.0.0\n", encoding="utf-8")
    custom = tmp_path / "custom.ver"
    custom.write_text("3.1.4\n", encoding="utf-8")

    source = detect_version_source(tmp_path, configured="custom.ver")

    assert source is not None
    assert source.path == custom
    assert source.version == SemVer(3, 1, 4)


def test_read_missing_configured_file_raises(tmp_path: Path) -> None:
    with pytest.raises(VersionSourceError, match="no existe"):
        read_version_source(tmp_path / "nope.txt")


def test_update_pyproject_preserves_content(tmp_path: Path) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_text(
        """
[project]
name = "demo"
version = "1.2.3"
description = "hola"

[tool.ruff]
line-length = 100
""".strip()
        + "\n",
        encoding="utf-8",
    )

    before_hash = file_hash(path)
    new_hash = update_version_file(path, SemVer(1, 3, 0))
    updated = path.read_text(encoding="utf-8")

    assert new_hash != before_hash
    assert 'version = "1.3.0"' in updated
    assert 'description = "hola"' in updated
    assert "[tool.ruff]" in updated


def test_update_plain_file(tmp_path: Path) -> None:
    path = tmp_path / "VERSION"
    path.write_text("1.2.3\n", encoding="utf-8")

    update_version_file(path, SemVer(2, 0, 0))

    assert path.read_text(encoding="utf-8") == "2.0.0\n"


def test_invalid_version_raises(tmp_path: Path) -> None:
    path = tmp_path / "VERSION"
    path.write_text("nope\n", encoding="utf-8")

    with pytest.raises(VersionSourceError, match="Versión inválida"):
        read_version_source(path)
