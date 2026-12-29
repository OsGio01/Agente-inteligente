"""Pruebas del flujo de propuestas y aplicación de versiones."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from agente_versionado.analyzer.service import AnalyzerService
from agente_versionado.config import VersioningSection
from agente_versionado.events import EventSpool
from agente_versionado.git_repository import GitRepository
from agente_versionado.scanner import Scanner
from agente_versionado.storage import AgentStore
from agente_versionado.versioning.applier import VersionApplier
from agente_versionado.versioning.service import VersioningError, VersioningService


def _scan_and_analyze(repo: Path, store: AgentStore) -> None:
    repository = GitRepository(repo)
    Scanner(repository, store, EventSpool(repo / ".git")).scan(full=True)
    AnalyzerService(repository, store).analyze()


def _service(
    repo: Path, store: AgentStore, config: VersioningSection | None = None
) -> VersioningService:
    return VersioningService(
        GitRepository(repo),
        store,
        config or VersioningSection(),
    )


def test_propose_release_from_pending_commits(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 'hola'\n", "feat: agrega hola")
    _scan_and_analyze(repo, store)

    proposal = _service(repo, store).create_release_proposal()

    assert proposal.kind == "release"
    assert proposal.previous_version == "0.1.0"
    assert proposal.proposed_version == "0.2.0"
    assert proposal.bump == "MINOR"
    assert proposal.status == "pendiente"
    assert len(proposal.commit_shas) == 2
    assert "pyproject.toml" in (proposal.version_file or "")


def test_no_proposal_without_pending_changes(
    repo: Path, git: Callable[..., str], commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    git(repo, "tag", "v0.1.0")
    _scan_and_analyze(repo, store)

    with pytest.raises(VersioningError, match="No hay cambios pendientes"):
        _service(repo, store).create_release_proposal()


def test_decision_flow(repo: Path, commit_file: Callable[..., str], store: AgentStore) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 'hola'\n", "feat: agrega hola")
    _scan_and_analyze(repo, store)
    service = _service(repo, store)
    proposal = service.create_release_proposal()

    postponed = service.decide(proposal.id, "postpone", note="luego")
    assert postponed.status == "pospuesta"

    rejected = service.decide(proposal.id, "reject", note="no")
    assert rejected.status == "rechazada"


def test_authorization_invalidated_when_repo_changes(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 'hola'\n", "feat: agrega hola")
    _scan_and_analyze(repo, store)
    service = _service(repo, store)
    proposal = service.create_release_proposal()

    commit_file(repo, "otra.py", "def otra():\n    return 1\n", "feat: otra")
    _scan_and_analyze(repo, store)

    with pytest.raises(VersioningError, match="ya no es válida"):
        service.decide(proposal.id, "approve")

    updated = store.get_proposal(proposal.id)
    assert updated is not None
    assert updated.status == "invalidada"


def test_apply_authorized_release_creates_commit_and_tag(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 'hola'\n", "feat: agrega hola")
    _scan_and_analyze(repo, store)
    service = _service(repo, store)
    proposal = service.create_release_proposal()
    service.decide(proposal.id, "approve")

    result = VersionApplier(GitRepository(repo), store, service).apply(proposal.id)

    assert result.tag == "v0.2.0"
    assert (
        (repo / "pyproject.toml").read_text(encoding="utf-8").strip().endswith('version = "0.2.0"')
    )
    tag_sha = git(repo, "rev-list", "-n", "1", "v0.2.0").strip()
    head = git(repo, "rev-parse", "HEAD").strip()
    assert tag_sha == head
    message = git(repo, "log", "-1", "--pretty=%s").strip()
    assert message == "chore(release): v0.2.0"

    applied = store.latest_applied_version()
    assert applied is not None
    assert applied["version"] == "0.2.0"
    stored = store.get_proposal(proposal.id)
    assert stored is not None
    assert stored.status == "aplicada"
    published = store.connection.execute(
        "SELECT state FROM commits WHERE message LIKE 'feat: agrega hola%'"
    ).fetchone()["state"]
    assert published == "publicado"


def test_apply_requires_authorization(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 'hola'\n", "feat: agrega hola")
    _scan_and_analyze(repo, store)
    service = _service(repo, store)
    proposal = service.create_release_proposal()

    with pytest.raises(VersioningError, match="debe estar autorizada"):
        VersionApplier(GitRepository(repo), store, service).apply(proposal.id)


def test_baseline_proposal(repo: Path, commit_file: Callable[..., str], store: AgentStore) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "1.4.0"\n', "chore: version inicial")
    commit_file(repo, "base.txt", "base\n", "chore: base")
    _scan_and_analyze(repo, store)

    proposal = _service(repo, store).create_baseline_proposal()

    assert proposal.kind == "baseline"
    assert proposal.previous_version == "1.4.0"
    assert proposal.proposed_version == "1.4.0"
    assert proposal.bump == "SIN_INCREMENTO"


def test_apply_baseline_records_version_without_rewriting_history(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "1.4.0"\n', "chore: version inicial")
    commit_file(repo, "base.txt", "base\n", "chore: base")
    _scan_and_analyze(repo, store)
    service = _service(repo, store)
    proposal = service.create_baseline_proposal()
    before = git(repo, "rev-parse", "HEAD").strip()
    service.decide(proposal.id, "approve")

    result = VersionApplier(GitRepository(repo), store, service).apply(proposal.id)

    after = git(repo, "rev-parse", "HEAD").strip()
    assert after == before
    assert result.tag == "v1.4.0"
    assert git(repo, "rev-list", "-n", "1", "v1.4.0").strip() == before
    assert store.latest_applied_version()["kind"] == "baseline"


def test_pending_excludes_commits_reachable_from_latest_tag(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 1\n", "feat: hola")
    git(repo, "tag", "v0.1.0")
    commit_file(repo, "app.py", "def hola():\n    return 2\n", "fix: hola")
    _scan_and_analyze(repo, store)

    state = _service(repo, store).pending_state()

    assert [c.classification for c in state.commits] == ["PATCH"]
    assert len(state.commits) == 1
