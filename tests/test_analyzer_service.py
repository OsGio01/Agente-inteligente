"""Pruebas de integración del servicio de análisis con repositorios reales."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from agente_versionado.analyzer.service import AnalysisProgress, AnalyzerService
from agente_versionado.events import EventSpool
from agente_versionado.git_client import GitCommandError
from agente_versionado.git_repository import GitRepository
from agente_versionado.scanner import Scanner
from agente_versionado.storage import AgentStore


def _scan(repo: Path, store: AgentStore) -> None:
    Scanner(GitRepository(repo), store, EventSpool(repo / ".git")).scan(full=True)


def _analyze(
    repo: Path,
    store: AgentStore,
    progress: Callable[[AnalysisProgress], None] | None = None,
):
    return AnalyzerService(GitRepository(repo), store, progress=progress).analyze()


def test_added_function_is_minor_with_high_confidence(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    sha = commit_file(
        repo,
        "calculadora.py",
        "def sumar(a, b):\n    return a + b\n",
        "feat: agrega función sumar",
    )
    _scan(repo, store)

    summary = _analyze(repo, store)

    assert summary.total == 1
    assert summary.analyzed == 1
    analysis = store.analysis_for_sha(sha)
    assert analysis is not None
    assert analysis["classification"] == "MINOR"
    assert analysis["confidence"] == "ALTA"
    assert analysis["is_definitive"] == 1
    assert {item["source"] for item in analysis["evidence"]} == {
        "archivos",
        "api",
        "mensaje",
    }
    state = store.connection.execute("SELECT state FROM commits WHERE sha = ?", (sha,)).fetchone()[
        "state"
    ]
    assert state == "analizado"


def test_body_change_is_patch(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(
        repo,
        "calc.py",
        "def sumar(a, b):\n    return a + b\n",
        "feat: sumar",
    )
    sha = commit_file(
        repo,
        "calc.py",
        "def sumar(a, b):\n    return a + b\n\ndef restar(a, b):\n    return a - b\n",
        "feat: agrega restar",
    )
    _scan(repo, store)
    _analyze(repo, store)

    assert store.analysis_for_sha(sha)["classification"] == "MINOR"

    sha2 = commit_file(
        repo,
        "calc.py",
        "def sumar(a, b):\n    return b + a\n\ndef restar(a, b):\n    return a - b\n",
        "fix: ordena operandos",
    )
    _scan(repo, store)
    summary = _analyze(repo, store)

    assert summary.total == 1
    analysis = store.analysis_for_sha(sha2)
    assert analysis["classification"] == "PATCH"
    assert analysis["confidence"] == "ALTA"


def test_removed_public_function_contradicts_fix_message(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(
        repo, "api.py", "def vieja():\n    return 1\n\ndef otra():\n    return 2\n", "feat: inicial"
    )
    sha = commit_file(repo, "api.py", "def otra():\n    return 2\n", "fix: limpia código")
    _scan(repo, store)

    summary = _analyze(repo, store)

    assert summary.analyzed == 2
    analysis = store.analysis_for_sha(sha)
    assert analysis["classification"] == "MAJOR"
    assert analysis["confidence"] == "BAJA"
    assert analysis["is_definitive"] == 0
    assert any("prevalece el diff" in warning for warning in analysis["warnings"])
    assert "Revision" not in analysis["justification"]


def test_docs_only_change_is_no_increment(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    sha = commit_file(repo, "README.md", "# Proyecto\n", "docs: agrega readme")
    _scan(repo, store)

    _analyze(repo, store)

    analysis = store.analysis_for_sha(sha)
    assert analysis["classification"] == "SIN_INCREMENTO"
    assert analysis["confidence"] == "ALTA"


def test_other_language_is_low_confidence_patch(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    sha = commit_file(repo, "web/app.js", "console.log('hola');\n", "fix: corrige saludo")
    _scan(repo, store)

    _analyze(repo, store)

    analysis = store.analysis_for_sha(sha)
    assert analysis["classification"] == "PATCH"
    assert analysis["confidence"] == "BAJA"
    assert analysis["is_definitive"] == 0


def test_rename_file_api_is_detected(
    repo: Path, git: Callable[..., str], commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(
        repo,
        "modulo.py",
        "def calcular_total(items):\n    return sum(item.precio for item in items)\n",
        "feat: calcula total",
    )
    git(repo, "mv", "modulo.py", "modulo_nuevo.py")
    git(repo, "commit", "-q", "-m", "refactor: renombra módulo")
    sha = git(repo, "rev-parse", "HEAD").strip()
    _scan(repo, store)

    _analyze(repo, store)

    analysis = store.analysis_for_sha(sha)
    assert analysis["classification"] == "MAJOR"
    assert analysis["confidence"] == "BAJA"
    assert any("modulo_nuevo.py" in item["description"] for item in analysis["evidence"])


def test_analysis_is_incremental(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "a.py", "def a():\n    return 1\n", "feat: a")
    _scan(repo, store)
    first = _analyze(repo, store)

    second = _analyze(repo, store)

    assert first.analyzed == 1
    assert second.total == 0
    assert second.analyzed == 0
    assert store.analysis_count() == 1


def test_cherry_pick_is_detected_as_duplicate(
    repo: Path, git: Callable[..., str], commit_file: Callable[..., str], store: AgentStore
) -> None:
    base = commit_file(repo, "base.txt", "base\n", "chore: base")
    git(repo, "checkout", "-q", "-b", "experimento")
    original = commit_file(repo, "nuevo.py", "def nueva():\n    return 42\n", "feat: nueva función")
    git(repo, "checkout", "-q", "main")
    commit_file(repo, "main.txt", "principal\n", "chore: avance en main")
    git(repo, "cherry-pick", original)
    duplicate = git(repo, "rev-parse", "HEAD").strip()
    assert base != original
    assert duplicate != original
    _scan(repo, store)

    summary = _analyze(repo, store)

    assert summary.duplicates == 1
    pairs = store.duplicate_pairs()
    assert pairs == [(original, duplicate, "patch_id")]


def test_pending_group_prevails_and_excludes_tagged_history(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    commit_file(repo, "a.py", "def a():\n    return 1\n", "feat: a")
    git(repo, "tag", "v1.0.0")
    commit_file(repo, "b.py", "def b():\n    return 2\n", "feat: b")
    commit_file(repo, "docs.md", "# docs\n", "docs: guía")
    _scan(repo, store)

    summary = _analyze(repo, store)

    assert summary.groups == 1
    assert summary.pending == 2
    groups = store.change_groups()
    assert len(groups) == 1
    classification, confidence, rationale, member_ids = groups[0]
    assert classification == "MINOR"
    assert confidence == "ALTA"
    assert "2 cambio(s) pendiente(s)" in rationale
    assert len(member_ids) == 2

    first_commit = store.connection.execute(
        "SELECT id FROM commits WHERE message LIKE 'feat: a'"
    ).fetchone()["id"]
    assert first_commit not in member_ids


def test_failed_analysis_is_stored_as_undetermined(
    repo: Path,
    commit_file: Callable[..., str],
    store: AgentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sha = commit_file(repo, "a.py", "def a():\n    return 1\n", "feat: a")
    _scan(repo, store)

    def failing(self: GitRepository, commit_sha: str):
        raise GitCommandError(("git", "show", commit_sha), 1, "fallo simulado")

    monkeypatch.setattr(GitRepository, "show_commit", failing)

    summary = _analyze(repo, store)

    assert summary.errors == 1
    analysis = store.analysis_for_sha(sha)
    assert analysis["classification"] == "SIN_DETERMINAR"
    assert analysis["confidence"] == "BAJA"
    assert analysis["is_definitive"] == 0
    assert "fallo simulado" in analysis["justification"]


def test_progress_reports_each_commit(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "a.py", "def a():\n    return 1\n", "feat: a")
    commit_file(repo, "b.py", "def b():\n    return 2\n", "feat: b")
    _scan(repo, store)
    updates: list[AnalysisProgress] = []

    _analyze(repo, store, progress=updates.append)

    assert [update.processed for update in updates] == [1, 2]
    assert updates[-1].total == 2
    assert updates[-1].classification.value == "MINOR"
