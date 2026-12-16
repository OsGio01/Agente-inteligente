"""Pruebas de la clasificación de archivos afectados."""

import pytest

from agente_versionado.analyzer.diff_analysis import (
    analyze_files,
    classify_path,
)
from agente_versionado.analyzer.models import BumpLevel
from agente_versionado.git_repository import FileChange


@pytest.mark.parametrize(
    ("path", "category"),
    [
        ("src/app.py", "python"),
        ("README.md", "docs"),
        ("docs/guia.txt", "docs"),
        ("tests/test_app.py", "tests"),
        ("src/test_utils.py", "tests"),
        ("conftest.py", "tests"),
        ("pyproject.toml", "config"),
        ("config/config.toml", "config"),
        ("src/agente_versionado/py.typed", "config"),
        ("setup.py", "config"),
        ("informe.docx", "docs"),
        ("manual.pdf", "docs"),
        ("requirements-dev.txt", "config"),
        (".github/workflows/ci.yml", "ci"),
        (".gitlab-ci.yml", "ci"),
        (".gitignore", "ignore"),
        ("frontend/app.ts", "other_code"),
        ("scripts/migrar.sh", "other_code"),
        ("assets/logo.png", "other"),
    ],
)
def test_classify_path(path: str, category: str) -> None:
    assert classify_path(path) == category


def _files(*paths: str) -> list[FileChange]:
    return [FileChange(path=path, status="M", additions=1) for path in paths]


def test_docs_only_is_no_increment() -> None:
    impact = analyze_files(_files("README.md", "docs/guia.md"))

    assert impact.level is BumpLevel.SIN_INCREMENTO
    assert not impact.has_unanalyzable


def test_python_change_is_patch_at_file_level() -> None:
    impact = analyze_files(_files("src/app.py"))

    assert impact.level is BumpLevel.PATCH
    assert not impact.has_unanalyzable


def test_other_language_is_patch_and_unanalyzable() -> None:
    impact = analyze_files(_files("frontend/app.ts"))

    assert impact.level is BumpLevel.PATCH
    assert impact.has_unanalyzable
    assert impact.unanalyzable == ("frontend/app.ts",)


def test_config_change_is_patch() -> None:
    impact = analyze_files(_files("pyproject.toml"))

    assert impact.level is BumpLevel.PATCH
    assert not impact.has_unanalyzable


def test_binary_code_file_is_unanalyzable() -> None:
    binary = FileChange(path="src/app.py", status="M", is_binary=True)

    impact = analyze_files([binary])

    assert impact.has_unanalyzable


def test_binary_docs_asset_is_not_unanalyzable() -> None:
    binary = FileChange(path="docs/logo.png", status="A", is_binary=True)

    impact = analyze_files([binary])

    assert impact.level is BumpLevel.SIN_INCREMENTO
    assert not impact.has_unanalyzable


def test_empty_commit_is_no_increment() -> None:
    impact = analyze_files([])

    assert impact.level is BumpLevel.SIN_INCREMENTO
    assert impact.total == 0
