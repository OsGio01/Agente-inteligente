"""Pruebas del ejecutor de comandos Git."""

import subprocess
from pathlib import Path

import pytest

from agente_versionado.git_client import (
    GitCommandError,
    GitNotFoundError,
    NotGitRepositoryError,
    discover_repository,
    resolve_git_dir,
    run_git,
)


def test_discover_repository(repo: Path) -> None:
    assert discover_repository(repo).resolve() == repo.resolve()


def test_discover_from_subdirectory(repo: Path) -> None:
    subdirectory = repo / "src" / "paquete"
    subdirectory.mkdir(parents=True)

    assert discover_repository(subdirectory).resolve() == repo.resolve()


def test_discover_rejects_non_repository(tmp_path: Path) -> None:
    with pytest.raises(NotGitRepositoryError):
        discover_repository(tmp_path)


def test_discover_rejects_missing_path(tmp_path: Path) -> None:
    with pytest.raises(NotGitRepositoryError):
        discover_repository(tmp_path / "no-existe")


def test_resolve_git_dir(repo: Path) -> None:
    assert resolve_git_dir(repo).resolve() == (repo / ".git").resolve()


def test_rejects_non_read_only_command(repo: Path) -> None:
    with pytest.raises(GitCommandError, match="no permitido"):
        run_git(["commit", "-m", "x"], cwd=repo)


def test_command_error_includes_git_message(repo: Path) -> None:
    with pytest.raises(GitCommandError):
        run_git(["rev-parse", "rama-inexistente"], cwd=repo)


def test_check_false_returns_failed_result(repo: Path) -> None:
    result = run_git(["rev-parse", "rama-inexistente"], cwd=repo, check=False)

    assert not result.ok
    assert result.returncode != 0


def test_git_not_installed(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(GitNotFoundError):
        run_git(["status"], cwd=repo)


def test_timeout_raises_command_error(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(GitCommandError, match="Tiempo de espera"):
        run_git(["status"], cwd=repo, timeout=1)
