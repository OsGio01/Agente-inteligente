"""Pruebas de la interfaz de línea de comandos."""

from collections.abc import Callable
from pathlib import Path

from agente_versionado import cli
from agente_versionado.db import Database
from agente_versionado.storage import AgentStore


def _write_config(tmp_path: Path, database_path: Path) -> Path:
    config = tmp_path / "config.toml"
    config.write_text(f'[database]\npath = "{database_path.as_posix()}"\n', encoding="utf-8")
    return config


def test_cli_scan(
    repo: Path,
    commit_file: Callable[..., str],
    tmp_path: Path,
    capsys,
) -> None:
    commit_file(repo, "a.py", "print(1)\n", "feat: uno")
    database_path = tmp_path / "data" / "agente.db"
    config = _write_config(tmp_path, database_path)

    exit_code = cli.main(
        [
            "--config",
            str(config),
            "scan",
            "--repo",
            str(repo),
            "--branch",
            "main",
            "--no-progress",
        ]
    )

    assert exit_code == 0
    output = capsys.readouterr().out
    assert "Commits detectados: 1" in output

    database = Database(database_path)
    with AgentStore(database) as store:
        assert store.count_commits() == 1


def test_cli_analyze(
    repo: Path,
    commit_file: Callable[..., str],
    tmp_path: Path,
    capsys,
) -> None:
    sha = commit_file(repo, "a.py", "def a():\n    return 1\n", "feat: a")
    database_path = tmp_path / "data" / "agente.db"
    config = _write_config(tmp_path, database_path)

    assert (
        cli.main(
            [
                "--config",
                str(config),
                "scan",
                "--repo",
                str(repo),
                "--branch",
                "main",
                "--no-progress",
            ]
        )
        == 0
    )
    capsys.readouterr()

    exit_code = cli.main(
        [
            "--config",
            str(config),
            "analyze",
            "--repo",
            str(repo),
            "--branch",
            "main",
            "--no-progress",
        ]
    )

    assert exit_code == 0
    output = capsys.readouterr().out
    assert "Commits analizados: 1" in output
    assert "Grupos de cambios pendientes: 1" in output

    database = Database(database_path)
    with AgentStore(database) as store:
        analysis = store.analysis_for_sha(sha)
        assert analysis is not None
        assert analysis["classification"] == "MINOR"


def test_cli_install_hook(repo: Path) -> None:
    exit_code = cli.main(["install-hook", "--repo", str(repo)])

    assert exit_code == 0
    assert (repo / ".git" / "hooks" / "post-commit").exists()


def test_cli_scan_invalid_repository(tmp_path: Path, capsys) -> None:
    exit_code = cli.main(["scan", "--repo", str(tmp_path), "--no-progress"])

    assert exit_code == 1
    assert "Error:" in capsys.readouterr().err


def test_cli_invalid_config(tmp_path: Path, capsys) -> None:
    config = tmp_path / "config.toml"
    config.write_text("[app]\nmain_branch = 5\n", encoding="utf-8")

    exit_code = cli.main(["--config", str(config), "scan", "--no-progress"])

    assert exit_code == 2
    assert "Error de configuración" in capsys.readouterr().err


def test_cli_review_shows_pending_and_all(
    repo: Path,
    commit_file: Callable[..., str],
    tmp_path: Path,
    capsys,
) -> None:
    commit_file(repo, "a.py", "def a():\n    return 1\n", "feat: a")
    database_path = tmp_path / "data" / "agente.db"
    config = _write_config(tmp_path, database_path)

    assert (
        cli.main(
            [
                "--config",
                str(config),
                "scan",
                "--repo",
                str(repo),
                "--branch",
                "main",
                "--no-progress",
            ]
        )
        == 0
    )
    assert (
        cli.main(
            [
                "--config",
                str(config),
                "analyze",
                "--repo",
                str(repo),
                "--branch",
                "main",
                "--no-progress",
            ]
        )
        == 0
    )
    capsys.readouterr()

    exit_code = cli.main(
        [
            "--config",
            str(config),
            "review",
            "--repo",
            str(repo),
            "--branch",
            "main",
            "--no-progress",
        ]
    )

    assert exit_code == 0
    output = capsys.readouterr().out
    assert "Resumen del repositorio:" in output
    assert "Total de commits registrados: 1" in output
    assert "Commits pendientes de versión: 1" in output
    assert "MINOR/" in output

    exit_code = cli.main(
        [
            "--config",
            str(config),
            "review",
            "--all",
            "--files",
            "--repo",
            str(repo),
            "--branch",
            "main",
            "--no-progress",
        ]
    )
    assert exit_code == 0
    output = capsys.readouterr().out
    assert "Alcance: todos los commits registrados" in output
    assert "a.py" in output


def test_cli_release_yes_push_yes(
    repo: Path,
    commit_file: Callable[..., str],
    tmp_path: Path,
    capsys,
) -> None:
    import subprocess

    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    remote = tmp_path / "remote.git"
    subprocess.check_call(["git", "init", "--bare", str(remote)], stdout=subprocess.DEVNULL)
    subprocess.check_call(
        ["git", "-C", str(repo), "remote", "add", "origin", str(remote)], stdout=subprocess.DEVNULL
    )
    subprocess.check_call(
        ["git", "-C", str(repo), "push", "-u", "origin", "main"], stdout=subprocess.DEVNULL
    )

    commit_file(repo, "app.py", "def hola():\n    return 'hola'\n", "feat: agrega hola")
    db_path = tmp_path / "state.db"
    config = _write_config(tmp_path, db_path)
    # add versioning config
    config.write_text(
        config.read_text(encoding="utf-8")
        + '\n[versioning]\ntag_prefix = "v"\n'
        + 'version_file = "pyproject.toml"\n'
        + 'initial_version = "0.0.0"\n',
        encoding="utf-8",
    )

    assert (
        cli.main(
            [
                "--config",
                str(config),
                "release",
                "--repo",
                str(repo),
                "--branch",
                "main",
                "--yes",
                "--push",
                "yes",
                "--no-progress",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Propuesta #" in out
    assert "aplicada" in out.lower()
    assert "Etiqueta publicada: v0.2.0" in out

    tags = subprocess.check_output(
        ["git", "--git-dir", str(remote), "tag", "--list"], text=True
    ).strip()
    assert "v0.2.0" in tags


def test_cli_release_yes_push_no(
    repo: Path,
    commit_file: Callable[..., str],
    tmp_path: Path,
    capsys,
) -> None:
    import subprocess

    commit_file(repo, "pyproject.toml", '[project]\nversion = "0.1.0"\n', "chore: version inicial")
    remote = tmp_path / "remote.git"
    subprocess.check_call(["git", "init", "--bare", str(remote)], stdout=subprocess.DEVNULL)
    subprocess.check_call(
        ["git", "-C", str(repo), "remote", "add", "origin", str(remote)], stdout=subprocess.DEVNULL
    )
    subprocess.check_call(
        ["git", "-C", str(repo), "push", "-u", "origin", "main"], stdout=subprocess.DEVNULL
    )

    commit_file(repo, "app.py", "def hola():\n    return 1\n", "feat: hola")
    db_path = tmp_path / "state.db"
    config = _write_config(tmp_path, db_path)
    config.write_text(
        config.read_text(encoding="utf-8")
        + '\n[versioning]\ntag_prefix = "v"\n'
        + 'version_file = "pyproject.toml"\n'
        + 'initial_version = "0.0.0"\n',
        encoding="utf-8",
    )

    assert (
        cli.main(
            [
                "--config",
                str(config),
                "release",
                "--repo",
                str(repo),
                "--branch",
                "main",
                "--yes",
                "--push",
                "no",
                "--no-progress",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Push omitido" in out

    tags = subprocess.check_output(
        ["git", "--git-dir", str(remote), "tag", "--list"], text=True
    ).strip()
    assert tags == ""
