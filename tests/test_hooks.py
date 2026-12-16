"""Pruebas de la instalación del hook post-commit."""

from collections.abc import Callable
from pathlib import Path

from agente_versionado.git_repository import GitRepository
from agente_versionado.hooks import HOOK_TEMPLATE, install_hook


def test_install_hook(repo: Path) -> None:
    installation = install_hook(GitRepository(repo))

    assert installation.path.exists()
    assert installation.path.read_text(encoding="utf-8") == HOOK_TEMPLATE
    assert installation.backup is None
    assert installation.changed


def test_install_hook_backs_up_existing(repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "post-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho viejo\n", encoding="utf-8")

    installation = install_hook(GitRepository(repo))

    assert installation.backup is not None
    assert "echo viejo" in installation.backup.read_text(encoding="utf-8")
    assert installation.path.read_text(encoding="utf-8") == HOOK_TEMPLATE


def test_install_hook_is_idempotent(repo: Path) -> None:
    install_hook(GitRepository(repo))

    second = install_hook(GitRepository(repo))

    assert not second.changed
    assert second.backup is None


def test_hook_records_event_on_commit(repo: Path, commit_file: Callable[..., str]) -> None:
    install_hook(GitRepository(repo))

    sha = commit_file(repo, "a.txt", "uno\n", "uno")

    event_file = repo / ".git" / "agente" / "events" / f"{sha}.event"
    assert event_file.exists()
    fields = event_file.read_text(encoding="utf-8").strip().split("\t")
    assert fields[0] == sha
    assert fields[1] == "main"
