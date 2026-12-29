"""Matriz de compatibilidad Git (Sprint 5)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from agente_versionado.analyzer.service import AnalyzerService
from agente_versionado.events import EventSpool
from agente_versionado.git_repository import GitRepository
from agente_versionado.scanner import Scanner
from agente_versionado.storage import AgentStore


def _scan(repo: Path, store: AgentStore) -> None:
    Scanner(GitRepository(repo), store, EventSpool(repo / ".git")).scan(full=True)


def test_merge_commit_is_detected(
    repo: Path, git: Callable[..., str], commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "base.txt", "base\n", "chore: base")
    git(repo, "checkout", "-b", "feature")
    commit_file(repo, "feature.txt", "f\n", "feat: feature")
    git(repo, "checkout", "main")
    commit_file(repo, "main.txt", "m\n", "chore: main")
    git(repo, "merge", "--no-ff", "feature", "-m", "merge feature")
    _scan(repo, store)
    shas = {row[0] for row in store.connection.execute("SELECT sha FROM commits")}
    merge_sha = git(repo, "rev-parse", "HEAD").strip()
    assert merge_sha in shas


def test_fast_forward_integration_detected(
    repo: Path, git: Callable[..., str], commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "base.txt", "base\n", "chore: base")
    git(repo, "checkout", "-b", "feature")
    sha = commit_file(repo, "feature.txt", "f\n", "feat: feature")
    git(repo, "checkout", "main")
    git(repo, "merge", "--ff-only", "feature")
    _scan(repo, store)
    row = store.connection.execute(
        "SELECT integrated FROM integrations WHERE commit_sha = ? AND main_branch = 'main'", (sha,)
    ).fetchone()
    assert row is not None and row["integrated"] == 1


def test_non_integrated_branch_not_counted_as_pending(
    repo: Path, git: Callable[..., str], commit_file: Callable[..., str], store: AgentStore
) -> None:
    commit_file(repo, "base.txt", "base\n", "chore: base")
    git(repo, "checkout", "-b", "feature")
    commit_file(repo, "feat.py", "def f():\n    return 1\n", "feat: rama")
    _scan(repo, store)
    AnalyzerService(GitRepository(repo), store).analyze()
    repo_obj = GitRepository(repo)
    state = store.pending_analyzed_commits(repo_obj.main_branch)
    # commit de feature no est? integrado en main
    feature_shas = {
        row["sha"]
        for row in store.connection.execute(
            "SELECT sha,message FROM commits WHERE message LIKE 'feat: rama%'"
        ).fetchall()
    }
    assert not any(r.sha in feature_shas for r in state)


def test_missed_hook_reconciled_by_scan(
    repo: Path, commit_file: Callable[..., str], store: AgentStore
) -> None:
    sha = commit_file(repo, "a.txt", "hola\n", "feat: sin hook")
    # no hook event written; scan should reconcile
    summary = Scanner(GitRepository(repo), store, EventSpool(repo / ".git")).scan(full=True)
    assert summary.processed >= 1
    assert store.commit_exists(sha)
