"""Pruebas del escaneo, la reconciliación y el progreso."""

from collections.abc import Callable
from pathlib import Path

import pytest

from agente_versionado.events import EventSpool
from agente_versionado.git_client import GitCommandError
from agente_versionado.git_repository import GitRepository
from agente_versionado.scanner import ScanError, Scanner, ScanProgress
from agente_versionado.storage import AgentStore


def _scanner(
    repo: Path,
    store: AgentStore,
    progress: Callable[[ScanProgress], None] | None = None,
) -> Scanner:
    return Scanner(
        GitRepository(repo),
        store,
        EventSpool(repo / ".git"),
        progress=progress,
    )


def test_full_scan_records_history(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    first = commit_file(repo, "a.txt", "uno\n", "uno")
    second = commit_file(repo, "b.txt", "dos\n", "dos")

    summary = _scanner(repo, store).scan(full=True)

    assert summary.processed == 2
    assert summary.errors == 0
    assert summary.total_commits == 2
    assert store.commit_exists(first)
    assert store.commit_exists(second)
    assert summary.new_integrations == 2


def test_scan_is_incremental(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "a.txt", "uno\n", "uno")
    scanner = _scanner(repo, store)
    scanner.scan()

    commit_file(repo, "b.txt", "dos\n", "dos")
    summary = scanner.scan()

    assert summary.processed == 1
    assert summary.total_commits == 2


def test_scan_without_changes_processes_nothing(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "a.txt", "uno\n", "uno")
    scanner = _scanner(repo, store)
    scanner.scan()

    summary = scanner.scan()

    assert summary.processed == 0
    assert summary.reconciliation_events == 0


def test_integration_detected_after_merge(
    repo: Path,
    git: Callable[..., str],
    commit_file: Callable[..., str],
    store: AgentStore,
) -> None:
    commit_file(repo, "base.txt", "base\n", "base")
    git(repo, "checkout", "-q", "-b", "rama")
    branch_sha = commit_file(repo, "rama.txt", "rama\n", "rama")
    git(repo, "checkout", "-q", "main")
    scanner = _scanner(repo, store)
    scanner.scan()

    assert store.integration_status("main")[branch_sha] == 0

    git(repo, "merge", "-q", "--no-ff", "rama", "-m", "merge")
    summary = scanner.scan()

    assert store.integration_status("main")[branch_sha] == 1
    assert summary.new_integrations == 2  # el merge y el commit de la rama


def test_scan_resumes_after_interruption(
    repo: Path,
    commit_file: Callable[..., str],
    store: AgentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for index in range(3):
        commit_file(repo, f"f{index}.txt", f"{index}\n", f"commit {index}")

    original = GitRepository.show_commit
    calls = {"count": 0}

    def flaky(self: GitRepository, sha: str):
        calls["count"] += 1
        if calls["count"] == 2:
            raise KeyboardInterrupt
        return original(self, sha)

    monkeypatch.setattr(GitRepository, "show_commit", flaky)
    with pytest.raises(KeyboardInterrupt):
        _scanner(repo, store).scan(full=True)

    assert store.count_commits() == 1
    assert store.pending_event_count() == 2

    monkeypatch.setattr(GitRepository, "show_commit", original)
    summary = _scanner(repo, store).scan(full=True)

    assert summary.processed == 2
    assert store.count_commits() == 3


def test_hook_events_are_processed(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    sha = commit_file(repo, "a.txt", "uno\n", "uno")
    spool_dir = repo / ".git" / "agente" / "events"
    spool_dir.mkdir(parents=True)
    (spool_dir / f"{sha}.event").write_text(f"{sha}\tmain\t2026-01-01\n", encoding="utf-8")

    summary = _scanner(repo, store).scan()

    assert summary.hook_events == 1
    assert store.commit_exists(sha)


def test_error_events_can_be_retried(
    repo: Path,
    commit_file: Callable[..., str],
    store: AgentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commit_file(repo, "a.txt", "uno\n", "uno")

    original = GitRepository.show_commit

    def failing(self: GitRepository, sha: str):
        raise GitCommandError(("git", "show", sha), 1, "fallo simulado")

    monkeypatch.setattr(GitRepository, "show_commit", failing)
    summary = _scanner(repo, store).scan(full=True)

    assert summary.errors == 1
    assert store.pending_event_count() == 0
    assert store.reset_error_events() == 1

    monkeypatch.setattr(GitRepository, "show_commit", original)
    summary = _scanner(repo, store).scan(full=True)

    assert summary.processed == 1
    assert store.count_commits() == 1


def test_scan_requires_existing_main_branch(repo: Path, store: AgentStore) -> None:
    scanner = Scanner(
        GitRepository(repo, main_branch="otra"),
        store,
        EventSpool(repo / ".git"),
    )

    with pytest.raises(ScanError, match="no existe"):
        scanner.scan()


def test_progress_reports_each_commit(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    for index in range(3):
        commit_file(repo, f"f{index}.txt", f"{index}\n", f"commit {index}")

    updates: list[ScanProgress] = []
    _scanner(repo, store, progress=updates.append).scan(full=True)

    assert [update.processed for update in updates] == [1, 2, 3]
    assert updates[-1].total == 3
