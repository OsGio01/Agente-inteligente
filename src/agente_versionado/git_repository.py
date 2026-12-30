"""Lectura estructurada de un repositorio Git.

Expone ramas, commits y archivos afectados como objetos inmutables. Toda la
información se obtiene con comandos de solo lectura; este módulo nunca modifica
el repositorio.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from agente_versionado._core import parse_numstat
from agente_versionado.git_client import (
    DEFAULT_TIMEOUT,
    GitParseError,
    GitResult,
    discover_repository,
    resolve_git_dir,
    run_git,
)

_SHOW_FORMAT = "%H%x00%P%x00%an%x00%ae%x00%aI%x00%B%x1e"


class FileTooLargeError(Exception):
    """El archivo supera el límite configurado para su análisis."""


@dataclass(frozen=True)
class BranchInfo:
    """Rama local del repositorio."""

    name: str
    sha: str
    is_current: bool = False
    upstream: str | None = None


@dataclass(frozen=True)
class CommitInfo:
    """Metadatos de un commit."""

    sha: str
    parents: tuple[str, ...]
    author: str
    email: str
    committed_at: str
    message: str


@dataclass(frozen=True)
class FileChange:
    """Archivo afectado por un commit."""

    path: str
    status: str
    old_path: str | None = None
    additions: int = 0
    deletions: int = 0
    is_binary: bool = False


@dataclass(frozen=True)
class CommitDetail:
    """Commit con la lista de archivos que modificó."""

    commit: CommitInfo
    files: tuple[FileChange, ...]


class GitRepository:
    """Acceso de solo lectura a un repositorio Git existente."""

    def __init__(
        self,
        path: Path | str,
        main_branch: str = "main",
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.path = discover_repository(path)
        self.main_branch = main_branch
        self.timeout = timeout

    def _git(
        self, args: Sequence[str], *, check: bool = True, input_text: str | None = None
    ) -> GitResult:
        return run_git(
            args,
            cwd=self.path,
            timeout=self.timeout,
            check=check,
            input_text=input_text,
        )

    @property
    def git_dir(self) -> Path:
        """Directorio Git absoluto del repositorio."""
        return resolve_git_dir(self.path)

    def current_branch(self) -> str | None:
        """Rama actual, o ``None`` si HEAD está separado."""
        result = self._git(["symbolic-ref", "--quiet", "--short", "HEAD"], check=False)
        if not result.ok:
            return None
        return result.stdout.strip() or None

    def branches(self) -> list[BranchInfo]:
        """Ramas locales ordenadas por nombre."""
        result = self._git(
            [
                "for-each-ref",
                "--format=%(refname:short)%00%(objectname)%00%(upstream:short)",
                "refs/heads",
            ]
        )
        current = self.current_branch()
        branches: list[BranchInfo] = []
        for line in result.stdout.splitlines():
            parts = line.split("\x00")
            if len(parts) < 2 or not parts[0] or not parts[1]:
                continue
            upstream = parts[2] if len(parts) > 2 and parts[2] else None
            branches.append(
                BranchInfo(
                    name=parts[0],
                    sha=parts[1],
                    is_current=parts[0] == current,
                    upstream=upstream,
                )
            )
        return branches

    def main_branch_sha(self) -> str | None:
        """SHA de la rama principal configurada, o ``None`` si no existe."""
        for branch in self.branches():
            if branch.name == self.main_branch:
                return branch.sha
        return None

    def commit_exists(self, sha: str) -> bool:
        """Comprueba si ``sha`` es un commit presente en el repositorio."""
        result = self._git(["cat-file", "-e", f"{sha}^{{commit}}"], check=False)
        return result.ok

    def commit_shas(self, revs: Sequence[str]) -> list[str]:
        """Lista los SHA alcanzables desde ``revs``, del más antiguo al más nuevo."""
        if not revs:
            return []
        result = self._git(["rev-list", "--topo-order", "--reverse", *revs])
        return result.stdout.split()

    def latest_tag(self, prefix: str = "v") -> str | None:
        """Etiqueta SemVer más reciente alcanzable desde HEAD."""
        result = self._git(
            ["describe", "--tags", "--abbrev=0", f"--match={prefix}*"],
            check=False,
        )
        if not result.ok:
            # Compatibilidad: repos sin prefijo o tags no semánticas.
            result = self._git(["describe", "--tags", "--abbrev=0"], check=False)
            if not result.ok:
                return None
        tag = result.stdout.strip() or None
        if tag is None:
            return None
        if prefix and not tag.startswith(prefix):
            return None
        return tag

    def read_file(self, rev: str, path: str, max_bytes: int) -> str | None:
        """Contenido de ``path`` en la revisión ``rev``.

        Returns:
            El texto del archivo, o ``None`` si no existe en esa revisión.

        Raises:
            FileTooLargeError: Si el archivo supera ``max_bytes``.
        """
        size = self._git(["cat-file", "-s", f"{rev}:{path}"], check=False)
        if not size.ok:
            return None
        try:
            if int(size.stdout.strip() or 0) > max_bytes:
                raise FileTooLargeError(path)
        except ValueError:
            return None

        content = self._git(["show", f"{rev}:{path}"], check=False)
        if not content.ok:
            return None
        return content.stdout

    def patch_diff(self, sha: str, max_bytes: int) -> str | None:
        """Parche del commit (contra el primer padre en las fusiones).

        Returns:
            El parche, o ``None`` si está vacío o supera ``max_bytes``.
        """
        result = self._git(
            [
                "show",
                "--no-color",
                "--format=",
                "--patch",
                "-M",
                "--diff-merges=first-parent",
                sha,
            ]
        )
        diff = result.stdout
        if not diff.strip() or len(diff.encode("utf-8", errors="replace")) > max_bytes:
            return None
        return diff

    def patch_id(self, sha: str, max_bytes: int) -> str | None:
        """Identificador estable del parche, invariante ante rebase y cherry-pick."""
        diff = self.patch_diff(sha, max_bytes)
        if diff is None:
            return None
        result = self._git(["patch-id", "--stable"], input_text=diff, check=False)
        if not result.ok:
            return None
        fields = result.stdout.split()
        return fields[0] if fields else None

    def show_commit(self, sha: str) -> CommitDetail:
        """Obtiene metadatos y archivos afectados de un commit.

        En commits de fusión se compara contra el primer padre, de modo que se
        registra lo que la integración aportó a la rama principal.
        """
        result = self._git(
            [
                "show",
                "--no-color",
                f"--format={_SHOW_FORMAT}",
                "--raw",
                "--numstat",
                "-z",
                "-M",
                "--diff-merges=first-parent",
                sha,
            ]
        )
        return _parse_show(result.stdout)


def _commit_detail_from_dict(data: dict) -> CommitDetail:
    commit = CommitInfo(
        sha=str(data["sha"]),
        parents=tuple(str(data.get("parents_raw", "")).split()),
        author=str(data.get("author", "")),
        email=str(data.get("email", "")),
        committed_at=str(data.get("committed_at", "")),
        message=str(data.get("message", "")).strip(),
    )
    files = []
    for item in data.get("files", []):
        files.append(
            FileChange(
                path=str(item["path"]),
                status=str(item.get("status", "M"))[:1],
                old_path=item.get("old_path"),
                additions=int(item.get("additions", 0)),
                deletions=int(item.get("deletions", 0)),
                is_binary=bool(item.get("is_binary", False)),
            )
        )
    return CommitDetail(commit=commit, files=tuple(files))


def _parse_show(output: str) -> CommitDetail:
    try:
        from agente_versionado._core import rust_parse_show

        rust_result = rust_parse_show(output)
    except ValueError as exc:
        raise GitParseError(str(exc)) from exc
    except Exception:
        rust_result = None
    else:
        if rust_result is not None:
            return _commit_detail_from_dict(rust_result)

    metadata, separator, rest = output.partition("\x1e")
    if not separator:
        raise GitParseError("La salida de 'git show' no contiene metadatos del commit")

    fields = metadata.split("\x00")
    if len(fields) < 6:
        raise GitParseError("La salida de 'git show' est? incompleta")

    sha, parents_raw, author, email, committed_at, message = fields[:6]
    commit = CommitInfo(
        sha=sha,
        parents=tuple(parents_raw.split()),
        author=author,
        email=email,
        committed_at=committed_at,
        message=message.strip(),
    )

    files: list[FileChange] = []
    tokens = rest.lstrip("\x00\n").split("\x00")
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if not token:
            index += 1
            continue
        if not token.startswith(":"):
            index += 1
            continue

        status = token.rsplit(" ", 1)[-1]
        index += 1
        if status.startswith(("R", "C")):
            if index + 1 >= len(tokens):
                break
            old_path: str | None = tokens[index]
            path = tokens[index + 1]
            index += 2
        else:
            if index >= len(tokens):
                break
            old_path = None
            path = tokens[index]
            index += 1

        if index >= len(tokens):
            break
        additions, deletions, is_binary = _parse_numstat(tokens[index])
        numstat = tokens[index]
        index += 1
        if numstat.split("\t", 2)[2:] == [""]:
            # En renombrados y copias, numstat termina con una ruta vacía y las
            # rutas antiguas/nuevas vienen como tokens independientes.
            index += 2

        files.append(
            FileChange(
                path=path,
                status=status[:1],
                old_path=old_path,
                additions=additions,
                deletions=deletions,
                is_binary=is_binary,
            )
        )

    return CommitDetail(commit=commit, files=tuple(files))


def _parse_numstat(token: str) -> tuple[int, int, bool]:
    return parse_numstat(token)
