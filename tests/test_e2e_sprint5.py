"""Pruebas E2E de Sprint 5: integración y seguridad del flujo completo."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from agente_versionado.analyzer.service import AnalyzerService
from agente_versionado.cli import main as cli_main
from agente_versionado.config import VersioningSection
from agente_versionado.db import Database
from agente_versionado.events import EventSpool
from agente_versionado.git_client import run_git_mutation
from agente_versionado.git_repository import GitRepository
from agente_versionado.scanner import Scanner
from agente_versionado.storage import AgentStore
from agente_versionado.versioning.applier import VersionApplier
from agente_versionado.versioning.service import VersioningError, VersioningService


def _scan_and_analyze(repo: Path, store: AgentStore) -> None:
    repository = GitRepository(repo)
    Scanner(repository, store, EventSpool(repo / ".git")).scan(full=True)
    AnalyzerService(repository, store).analyze()


def _service(repo: Path, store: AgentStore) -> VersioningService:
    return VersioningService(GitRepository(repo), store, VersioningSection())


def test_full_flow_scan_analyze_propose_decide_apply(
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
    assert proposal.status == "pendiente"
    assert proposal.proposed_version == "0.2.0"

    approved = service.decide(proposal.id, "approve")
    assert approved.status == "autorizada"

    result = VersionApplier(GitRepository(repo), store, service).apply(proposal.id)

    assert result.tag == "v0.2.0"
    head = git(repo, "rev-parse", "HEAD").strip()
    assert git(repo, "rev-list", "-n", "1", "v0.2.0").strip() == head
    assert git(repo, "log", "-1", "--pretty=%s").strip() == "chore(release): v0.2.0"
    content = (repo / "pyproject.toml").read_text(encoding="utf-8")
    assert 'version = "0.2.0"' in content

    stored = store.get_proposal(proposal.id)
    assert stored is not None
    assert stored.status == "aplicada"
    applied = store.latest_applied_version()
    assert applied is not None
    assert applied["version"] == "0.2.0"
    assert applied["tag"] == "v0.2.0"

    published = store.connection.execute(
        "SELECT state FROM commits WHERE message LIKE 'feat: agrega hola%'"
    ).fetchone()["state"]
    assert published == "publicado"


def test_cannot_apply_without_authorization(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 1\n", "feat: hola")
    _scan_and_analyze(repo, store)
    service = _service(repo, store)
    proposal = service.create_release_proposal()

    with pytest.raises(VersioningError, match="debe estar autorizada"):
        VersionApplier(GitRepository(repo), store, service).apply(proposal.id)


def test_cannot_apply_invalidated_proposal(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 1\n", "feat: hola")
    _scan_and_analyze(repo, store)
    service = _service(repo, store)
    proposal = service.create_release_proposal()
    commit_file(repo, "b.py", "def b():\n    return 2\n", "feat: b")
    _scan_and_analyze(repo, store)

    with pytest.raises(VersioningError, match="ya no es válida"):
        service.decide(proposal.id, "approve")


def test_push_is_controlled_mutation(repo: Path) -> None:
    # push está permitido solo como mutación controlada (confirmada por el usuario).
    # Aquí no hay remoto, por lo que Git falla por remoto inexistente, no por política.
    result = run_git_mutation(["push", "origin", "main"], cwd=repo, check=False)
    assert not result.ok
    assert "no está permitido" not in (result.stderr or "").lower()
    assert "comando git no permitido" not in (result.stderr or "").lower()


def test_cli_end_to_end_flow(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    commit_file(repo, "app.py", "def hola():\n    return 'hola'\n", "feat: agrega hola")
    db_path = tmp_path / "state.db"
    config = tmp_path / "config.toml"
    config.write_text(
        f"""
[app]
repo_path = "{repo.as_posix()}"
main_branch = "main"

[database]
path = "{db_path.as_posix()}"

[versioning]
tag_prefix = "v"
version_file = "pyproject.toml"
initial_version = "0.0.0"
""".strip(),
        encoding="utf-8",
    )

    assert cli_main(["--config", str(config), "scan", "--no-progress"]) == 0
    assert cli_main(["--config", str(config), "analyze", "--no-progress"]) == 0
    capsys.readouterr()
    assert cli_main(["--config", str(config), "propose", "--no-progress"]) == 0
    out = capsys.readouterr().out
    # extract proposal id
    line = [line for line in out.splitlines() if line.startswith("Propuesta #")][0]
    proposal_id = line.split("#", 1)[1].split(" ", 1)[0]

    assert cli_main(["--config", str(config), "decide", proposal_id, "approve"]) == 0
    assert cli_main(["--config", str(config), "apply", proposal_id]) == 0

    head = git(repo, "rev-parse", "HEAD").strip()
    assert git(repo, "rev-list", "-n", "1", "v0.2.0").strip() == head
    db = Database(db_path)
    db.initialize()
    with AgentStore(db) as store:
        applied = store.latest_applied_version()
        assert applied is not None
        assert applied["version"] == "0.2.0"


def test_baseline_end_to_end(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    commit_file(repo, "pyproject.toml", '[project]\nversion = "1.0.0"\n', "chore: base")
    _scan_and_analyze(repo, store)
    service = _service(repo, store)
    proposal = service.create_baseline_proposal()
    before = git(repo, "rev-parse", "HEAD").strip()
    service.decide(proposal.id, "approve")
    result = VersionApplier(GitRepository(repo), store, service).apply(proposal.id)
    after = git(repo, "rev-parse", "HEAD").strip()
    assert before == after
    assert result.tag == "v1.0.0"
    assert store.latest_applied_version()["kind"] == "baseline"
