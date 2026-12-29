"""Detección y actualización del archivo de versión de un proyecto.

El MVP soporta los formatos más comunes en proyectos Python:
- ``pyproject.toml`` (``[project].version`` o ``[tool.poetry].version``)
- archivos de texto plano como ``VERSION`` o ``version.txt``

La actualización preserva el formato original mediante reemplazo dirigido.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from agente_versionado.versioning.semver import SemVer, VersionError

_PYPROJECT = "pyproject.toml"
_PLAIN_FILES = ("VERSION", "version.txt")
_PYPROJECT_PATTERNS = (
    (r"(?m)(^\[project\][^\[]*?^version\s*=\s*)(['\"])([^'\"]+)(['\"])", "pyproject:project"),
    (
        r"(?m)(^\[tool\.poetry\][^\[]*?^version\s*=\s*)(['\"])([^'\"]+)(['\"])",
        "pyproject:poetry",
    ),
)


class VersionSourceError(Exception):
    """No se pudo leer o actualizar la fuente de versión."""


@dataclass(frozen=True)
class VersionSource:
    """Ubicación detectada de la versión del proyecto."""

    path: Path
    kind: str
    version: SemVer

    @property
    def relative(self) -> str:
        return self.path.as_posix()


def detect_version_source(repo_path: Path, configured: str = "") -> VersionSource | None:
    """Busca la versión en el archivo configurado o en ubicaciones comunes."""
    if configured:
        path = repo_path / configured
        return read_version_source(path)

    pyproject = repo_path / _PYPROJECT
    if pyproject.exists():
        source = read_version_source(pyproject)
        if source is not None:
            return source

    for name in _PLAIN_FILES:
        path = repo_path / name
        if path.exists():
            return read_version_source(path)
    return None


def read_version_source(path: Path) -> VersionSource | None:
    """Lee la versión desde un archivo soportado."""
    if not path.exists():
        raise VersionSourceError(f"El archivo de versión no existe: {path}")
    if path.name == _PYPROJECT:
        return _read_pyproject(path)
    if path.name in _PLAIN_FILES:
        return _read_plain(path)
    # intento genérico: archivo de texto plano
    return _read_plain(path)


def update_version_file(path: Path, new_version: SemVer) -> str:
    """Actualiza la versión en disco y devuelve el hash del contenido nuevo."""
    if path.name == _PYPROJECT:
        content = path.read_text(encoding="utf-8")
        updated = _replace_pyproject(content, new_version)
        if updated == content:
            raise VersionSourceError(f"No se encontró un campo de versión soportado en {path.name}")
        path.write_text(updated, encoding="utf-8", newline="\n")
        return hash_text(updated)

    content = path.read_text(encoding="utf-8")
    stripped = content.strip()
    if not stripped:
        raise VersionSourceError(f"El archivo {path.name} está vacío")
    # Conserva salto de línea final si existía.
    ending = "\n" if content.endswith(("\n", "\r\n")) else ""
    updated = f"{new_version.format(prefix='')}{ending}"
    path.write_text(updated, encoding="utf-8", newline="\n")
    return hash_text(updated)


def file_hash(path: Path) -> str:
    return hash_text(path.read_text(encoding="utf-8"))


def hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_pyproject(path: Path) -> VersionSource | None:
    content = path.read_text(encoding="utf-8")
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        raise VersionSourceError(f"{path.name} no es TOML válido: {exc}") from exc

    project_version = (
        data.get("project", {}).get("version") if isinstance(data.get("project"), dict) else None
    )
    if isinstance(project_version, str):
        return VersionSource(
            path=path, kind="pyproject:project", version=_parse(project_version, path)
        )

    poetry = data.get("tool", {}).get("poetry") if isinstance(data.get("tool"), dict) else None
    poetry_version = poetry.get("version") if isinstance(poetry, dict) else None
    if isinstance(poetry_version, str):
        return VersionSource(
            path=path, kind="pyproject:poetry", version=_parse(poetry_version, path)
        )
    return None


def _replace_pyproject(content: str, new_version: SemVer) -> str:
    for pattern, _kind in _PYPROJECT_PATTERNS:
        match = re.search(pattern, content)
        if match:
            return (
                content[: match.start(3)] + new_version.format(prefix="") + content[match.end(3) :]
            )
    return content


def _read_plain(path: Path) -> VersionSource:
    content = path.read_text(encoding="utf-8").strip()
    if not content:
        raise VersionSourceError(f"El archivo {path.name} está vacío")
    return VersionSource(path=path, kind="plain", version=_parse(content, path))


def _parse(value: str, path: Path) -> SemVer:
    try:
        return SemVer.parse(value, prefix="")
    except VersionError as exc:
        raise VersionSourceError(f"Versión inválida en {path.name}: {value!r}") from exc
