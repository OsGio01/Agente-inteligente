"""Configuración compartida de las pruebas."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

# Ejecuta Qt sin pantalla para que las pruebas funcionen en cualquier entorno.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from agente_versionado.db import Database  # noqa: E402
from agente_versionado.storage import AgentStore  # noqa: E402


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return result.stdout


@pytest.fixture
def git() -> Callable[..., str]:
    """Ejecuta un comando Git en un repositorio de prueba."""
    return _git


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Repositorio Git temporal con identidad configurada."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.name", "Pruebas")
    _git(path, "config", "user.email", "pruebas@example.com")
    _git(path, "config", "commit.gpgsign", "false")
    return path


@pytest.fixture
def commit_file() -> Callable[..., str]:
    """Crea o modifica un archivo y hace commit; devuelve el SHA."""

    def _commit(repo: Path, name: str, content: str, message: str) -> str:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", message)
        return _git(repo, "rev-parse", "HEAD").strip()

    return _commit


@pytest.fixture
def store(tmp_path: Path) -> Iterator[AgentStore]:
    """Acceso a una base de datos SQLite inicializada y temporal."""
    database = Database(tmp_path / "agente.db")
    database.initialize()
    with AgentStore(database) as agent_store:
        yield agent_store
