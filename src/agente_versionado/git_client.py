"""Ejecución segura de comandos Git de solo lectura.

Toda llamada a Git pasa por :func:`run_git`, que valida que el subcomando
pertenezca a la lista blanca de operaciones de consulta. Así el agente no puede
modificar el repositorio por accidente: las operaciones de escritura (aplicar
versiones, crear commits o etiquetas) se implementarán aparte, con autorización
explícita del desarrollador.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

DEFAULT_TIMEOUT = 60.0

READ_ONLY_COMMANDS = frozenset(
    {
        "branch",
        "cat-file",
        "describe",
        "diff",
        "diff-tree",
        "for-each-ref",
        "log",
        "merge-base",
        "patch-id",
        "rev-list",
        "rev-parse",
        "show",
        "status",
        "symbolic-ref",
    }
)

MUTATION_COMMANDS = frozenset({"add", "commit", "tag"})


class GitError(Exception):
    """Error base de la integración con Git."""


class GitNotFoundError(GitError):
    """Git no está instalado o no está disponible en el PATH."""


class NotGitRepositoryError(GitError):
    """La ruta indicada no pertenece a un repositorio Git con árbol de trabajo."""


class GitCommandError(GitError):
    """Un comando Git terminó con error o no está permitido."""

    def __init__(self, command: Sequence[str], returncode: int | None, stderr: str) -> None:
        self.command = tuple(command)
        self.returncode = returncode
        self.stderr = stderr
        detail = stderr or "sin detalle"
        super().__init__(f"Falló '{' '.join(self.command)}' ({returncode}): {detail}")


class GitParseError(GitError):
    """La salida de Git no tiene el formato esperado."""


@dataclass(frozen=True)
class GitResult:
    """Resultado de un comando Git."""

    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


def run_git(
    args: Sequence[str],
    cwd: Path | str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    check: bool = True,
    input_text: str | None = None,
) -> GitResult:
    """Ejecuta un comando Git de solo lectura."""
    return _run_git(
        args, cwd, timeout=timeout, check=check, input_text=input_text, allowed=READ_ONLY_COMMANDS
    )


def run_git_mutation(
    args: Sequence[str],
    cwd: Path | str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    check: bool = True,
) -> GitResult:
    """Ejecuta un comando Git mutante permitido por el flujo de versionado.

    Solo se usa tras autorizaci?n expl?cita y validada. Nunca permite ``push``.
    """
    return _run_git(args, cwd, timeout=timeout, check=check, allowed=MUTATION_COMMANDS)


def _run_git(
    args: Sequence[str],
    cwd: Path | str,
    *,
    timeout: float,
    check: bool,
    input_text: str | None = None,
    allowed: frozenset[str],
) -> GitResult:
    command = ("git", *args)
    if not args:
        raise GitCommandError(command, None, "Se requiere un subcomando Git")
    if args[0] not in allowed:
        raise GitCommandError(command, None, f"Comando Git no permitido: {args[0]}")

    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            input=input_text,
        )
    except FileNotFoundError as exc:
        raise GitNotFoundError("Git no est? instalado o no est? en el PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitCommandError(command, None, f"Tiempo de espera agotado ({timeout:g} s)") from exc

    result = GitResult(
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )
    if check and not result.ok:
        raise GitCommandError(command, result.returncode, result.stderr.strip())
    return result


def discover_repository(path: Path | str) -> Path:
    """Devuelve la raíz del repositorio Git que contiene ``path``.

    Raises:
        NotGitRepositoryError: Si la ruta no existe o no es un repositorio Git
            con árbol de trabajo.
    """
    candidate = Path(path)
    if not candidate.exists():
        raise NotGitRepositoryError(f"La ruta no existe: {candidate}")
    if not candidate.is_dir():
        raise NotGitRepositoryError(f"La ruta no es un directorio: {candidate}")

    inside = run_git(["rev-parse", "--is-inside-work-tree"], cwd=candidate, check=False)
    if not inside.ok or inside.stdout.strip() != "true":
        raise NotGitRepositoryError(f"{candidate} no es un repositorio Git con árbol de trabajo")

    top_level = run_git(["rev-parse", "--show-toplevel"], cwd=candidate)
    return Path(top_level.stdout.strip())


def resolve_git_dir(path: Path | str) -> Path:
    """Devuelve el directorio Git absoluto (soporta worktrees y submódulos)."""
    result = run_git(["rev-parse", "--absolute-git-dir"], cwd=path)
    return Path(result.stdout.strip())
