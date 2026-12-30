"""Clasificación de los archivos afectados por un commit.

Determina qué parte del cambio corresponde a código analizable, documentación,
pruebas, configuración, integración continua u otros archivos. Esa categoría
alimenta la señal de impacto a nivel de archivo cuando no hay cambios de API.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from agente_versionado.analyzer.models import BumpLevel
from agente_versionado.git_repository import FileChange

DOCS_SUFFIXES = frozenset({".adoc", ".docx", ".md", ".odt", ".pdf", ".rdoc", ".rst", ".txt"})
CONFIG_SUFFIXES = frozenset({".cfg", ".ini", ".toml"})
OTHER_CODE_SUFFIXES = frozenset(
    {
        ".c",
        ".cc",
        ".cpp",
        ".cs",
        ".go",
        ".h",
        ".hpp",
        ".java",
        ".js",
        ".jsx",
        ".kt",
        ".php",
        ".ps1",
        ".rb",
        ".rs",
        ".sh",
        ".sql",
        ".swift",
        ".ts",
        ".tsx",
    }
)
CI_PREFIXES = (".github/", ".gitlab/", ".circleci/", ".azure-pipelines/")
CI_FILES = frozenset(
    {
        ".gitlab-ci.yml",
        ".travis.yml",
        "azure-pipelines.yml",
        "Jenkinsfile",
        "noxfile.py",
        "tox.ini",
    }
)
CONFIG_FILES = frozenset(
    {
        "Dockerfile",
        "Pipfile",
        "Pipfile.lock",
        "environment.yml",
        "poetry.lock",
        "py.typed",
        "pyproject.toml",
        "requirements.txt",
        "setup.cfg",
        "setup.py",
        "uv.lock",
    }
)
IGNORE_FILES = frozenset({".dockerignore", ".gitattributes", ".gitignore"})
NON_INCREMENT_CATEGORIES = frozenset({"docs", "tests", "ci", "ignore"})
CODE_CATEGORIES = frozenset({"python", "other_code"})

_CATEGORY_LABELS = {
    "python": "código Python",
    "other_code": "código de otros lenguajes",
    "config": "configuración o dependencias",
    "docs": "documentación",
    "tests": "pruebas",
    "ci": "integración continua",
    "ignore": "archivos ignorados por Git",
    "other": "otros archivos",
}


def classify_path(path: str) -> str:
    """Categoría de un archivo según su ruta."""

    try:
        from agente_versionado._core import rust_categorize_path

        result = rust_categorize_path(path)
    except Exception:
        result = None
    if result is not None:
        return result
    posix = PurePosixPath(path)
    name = posix.name
    suffix = posix.suffix.lower()

    if name in IGNORE_FILES:
        return "ignore"
    if name in CI_FILES or path.startswith(CI_PREFIXES):
        return "ci"
    if (
        name in CONFIG_FILES
        or suffix in CONFIG_SUFFIXES
        or (name.startswith("requirements") and suffix == ".txt")
    ):
        return "config"
    if (
        path.startswith(("tests/", "test/"))
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    ):
        return "tests"
    if path.startswith(("docs/", "doc/")) or suffix in DOCS_SUFFIXES:
        return "docs"
    if suffix == ".py":
        return "python"
    if suffix in OTHER_CODE_SUFFIXES:
        return "other_code"
    return "other"


@dataclass(frozen=True)
class FileImpact:
    """Resumen del impacto de los archivos de un commit."""

    categories: dict[str, tuple[str, ...]]
    unanalyzable: tuple[str, ...] = ()

    @property
    def level(self) -> BumpLevel:
        categories = self.categories
        if any(categories.get(name) for name in (*CODE_CATEGORIES, "config", "other")):
            return BumpLevel.PATCH
        return BumpLevel.SIN_INCREMENTO

    @property
    def has_unanalyzable(self) -> bool:
        return bool(self.unanalyzable)

    @property
    def total(self) -> int:
        return sum(len(paths) for paths in self.categories.values())

    def describe(self) -> str:
        if not self.categories:
            return "El commit no modifica archivos."
        parts = [
            f"{len(paths)} de {_CATEGORY_LABELS.get(category, category)}"
            for category, paths in sorted(self.categories.items())
        ]
        return "Archivos afectados: " + ", ".join(parts) + "."


def analyze_files(files: Sequence[FileChange]) -> FileImpact:
    """Agrupa los archivos del commit por categoría y detecta los no analizables."""
    grouped: dict[str, list[str]] = {}
    unanalyzable: list[str] = []
    for change in files:
        category = classify_path(change.path)
        grouped.setdefault(category, []).append(change.path)
        if category in {"other_code", "other"} or (
            change.is_binary and category not in NON_INCREMENT_CATEGORIES
        ):
            unanalyzable.append(change.path)

    categories = {category: tuple(paths) for category, paths in sorted(grouped.items())}
    return FileImpact(categories=categories, unanalyzable=tuple(sorted(unanalyzable)))
