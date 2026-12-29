"""Pruebas de recuperación ante interrupciones (Sprint 5)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from agente_versionado.analyzer.service import AnalyzerService
from agente_versionado.config import VersioningSection
from agente_versionado.events import EventSpool
from agente_versionado.git_repository import GitRepository
from agente_versionado.scanner import Scanner
from agente_versionado.storage import AgentStore
from agente_versionado.versioning.applier import VersionApplier
from agente_versionado.versioning.service import VersioningService


def _scan_and_analyze(repo: Path, store: AgentStore) -> None:
    repository = GitRepository(repo)
    Scanner(repository, store, EventSpool(repo / ".git")).scan(full=True)
    AnalyzerService(repository, store).analyze()


def _prepare_release(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> tuple[VersioningService, int]:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 'hola'\n", "feat: agrega hola")
    _scan_and_analyze(repo, store)
    service = VersioningService(GitRepository(repo), store, VersioningSection())
    proposal = service.create_release_proposal()
    service.decide(proposal.id, "approve")
    return service, proposal.id


def test_recovery_when_file_updated_but_no_commit(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    service, proposal_id = _prepare_release(repo, commit_file, store)
    # Simula interrupción: archivo ya actualizado, sin commit/tag.
    (repo / "pyproject.toml").write_text('[project]\nversion = "0.2.0"\n', encoding="utf-8")

    result = VersionApplier(GitRepository(repo), store, service).apply(proposal_id)

    assert result.tag == "v0.2.0"
    assert git(repo, "log", "-1", "--pretty=%s").strip() == "chore(release): v0.2.0"
    assert (
        git(repo, "rev-list", "-n", "1", "v0.2.0").strip() == git(repo, "rev-parse", "HEAD").strip()
    )


def test_recovery_when_commit_exists_but_tag_missing(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    service, proposal_id = _prepare_release(repo, commit_file, store)
    # Simula interrupción: commit de release creado, pero sin tag.
    (repo / "pyproject.toml").write_text('[project]\nversion = "0.2.0"\n', encoding="utf-8")
    git(repo, "add", "--", "pyproject.toml")
    git(repo, "commit", "-m", "chore(release): v0.2.0")
    release_sha = git(repo, "rev-parse", "HEAD").strip()

    result = VersionApplier(GitRepository(repo), store, service).apply(proposal_id)

    assert result.commit_sha == release_sha
    assert git(repo, "rev-list", "-n", "1", "v0.2.0").strip() == release_sha
    # no debe crear otro commit
    subject_count = git(repo, "log", "--pretty=%s").splitlines().count("chore(release): v0.2.0")
    assert subject_count == 1


def test_recovery_when_tag_exists_but_db_not_finalized(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    service, proposal_id = _prepare_release(repo, commit_file, store)
    # Simula interrupción: todo en Git hecho, falta cerrar en BD.
    (repo / "pyproject.toml").write_text('[project]\nversion = "0.2.0"\n', encoding="utf-8")
    git(repo, "add", "--", "pyproject.toml")
    git(repo, "commit", "-m", "chore(release): v0.2.0")
    release_sha = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "tag", "v0.2.0", release_sha)

    result = VersionApplier(GitRepository(repo), store, service).apply(proposal_id)

    assert result.tag == "v0.2.0"
    assert store.latest_applied_version() is not None
    assert store.get_proposal(proposal_id).status == "aplicada"
