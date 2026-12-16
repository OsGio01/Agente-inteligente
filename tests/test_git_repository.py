"""Pruebas de la lectura estructurada del repositorio Git."""

from collections.abc import Callable
from pathlib import Path

from agente_versionado.git_repository import GitRepository


def test_branches_and_current_branch(
    repo: Path, git: Callable[..., str], commit_file: Callable[..., str]
) -> None:
    commit_file(repo, "a.txt", "uno\n", "uno")
    git(repo, "branch", "rama")

    repository = GitRepository(repo)
    branches = repository.branches()

    assert [branch.name for branch in branches] == ["main", "rama"]
    assert repository.current_branch() == "main"
    main = next(branch for branch in branches if branch.name == "main")
    assert main.is_current
    assert main.sha == git(repo, "rev-parse", "main").strip()
    assert repository.main_branch_sha() == main.sha


def test_missing_main_branch_returns_none(repo: Path, commit_file: Callable[..., str]) -> None:
    commit_file(repo, "a.txt", "uno\n", "uno")

    assert GitRepository(repo, main_branch="no-existe").main_branch_sha() is None


def test_commit_shas_are_oldest_first(repo: Path, commit_file: Callable[..., str]) -> None:
    first = commit_file(repo, "a.txt", "uno\n", "uno")
    second = commit_file(repo, "b.txt", "dos\n", "dos")
    third = commit_file(repo, "c.txt", "tres\n", "tres")

    assert GitRepository(repo).commit_shas(["main"]) == [first, second, third]


def test_commit_exists(repo: Path, commit_file: Callable[..., str]) -> None:
    sha = commit_file(repo, "a.txt", "uno\n", "uno")
    repository = GitRepository(repo)

    assert repository.commit_exists(sha)
    assert not repository.commit_exists("0" * 40)


def test_show_commit_metadata_and_files(repo: Path, commit_file: Callable[..., str]) -> None:
    sha = commit_file(repo, "src/app.py", "print('hola')\n", "feat: saludo")

    detail = GitRepository(repo).show_commit(sha)

    assert detail.commit.sha == sha
    assert detail.commit.message == "feat: saludo"
    assert detail.commit.author == "Pruebas"
    assert detail.commit.parents == ()
    assert len(detail.files) == 1
    change = detail.files[0]
    assert change.path == "src/app.py"
    assert change.status == "A"
    assert change.additions == 1
    assert change.deletions == 0
    assert not change.is_binary


def test_show_commit_detects_rename(
    repo: Path, git: Callable[..., str], commit_file: Callable[..., str]
) -> None:
    commit_file(repo, "viejo.py", "x = 1\n", "agrega")
    git(repo, "mv", "viejo.py", "nuevo.py")
    git(repo, "commit", "-q", "-m", "renombra")
    sha = git(repo, "rev-parse", "HEAD").strip()

    detail = GitRepository(repo).show_commit(sha)

    assert len(detail.files) == 1
    assert detail.files[0].status == "R"
    assert detail.files[0].old_path == "viejo.py"
    assert detail.files[0].path == "nuevo.py"


def test_show_commit_detects_binary(repo: Path, git: Callable[..., str]) -> None:
    (repo / "bin.dat").write_bytes(b"\x00\x01\x02")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "binario")
    sha = git(repo, "rev-parse", "HEAD").strip()

    detail = GitRepository(repo).show_commit(sha)

    assert detail.files[0].is_binary
    assert detail.files[0].additions == 0


def test_show_merge_uses_first_parent(
    repo: Path, git: Callable[..., str], commit_file: Callable[..., str]
) -> None:
    commit_file(repo, "base.txt", "base\n", "base")
    git(repo, "checkout", "-q", "-b", "rama")
    commit_file(repo, "rama.txt", "rama\n", "cambio en rama")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "rama", "-m", "merge")
    sha = git(repo, "rev-parse", "HEAD").strip()

    detail = GitRepository(repo).show_commit(sha)

    assert len(detail.commit.parents) == 2
    assert [change.path for change in detail.files] == ["rama.txt"]
