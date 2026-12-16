"""Interfaz de línea de comandos del agente.

Comandos disponibles:

- ``scan``: detecta y analiza cambios del repositorio (con barra de progreso).
- ``install-hook``: instala el hook ``post-commit``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TextIO

from agente_versionado.config import ConfigError, load_config
from agente_versionado.db import Database, DatabaseError
from agente_versionado.events import EventSpool
from agente_versionado.git_client import GitError
from agente_versionado.git_repository import GitRepository
from agente_versionado.hooks import install_hook
from agente_versionado.scanner import (
    ScanError,
    Scanner,
    ScanProgress,
    ScanSummary,
)
from agente_versionado.storage import AgentStore


class ProgressBar:
    """Barra de progreso de texto para la terminal."""

    def __init__(self, stream: TextIO | None = None, width: int = 30) -> None:
        self.stream = stream if stream is not None else sys.stderr
        self.width = width

    def update(self, progress: ScanProgress) -> None:
        fraction = progress.processed / progress.total if progress.total else 1.0
        filled = min(self.width, int(self.width * fraction))
        bar = "#" * filled + "-" * (self.width - filled)
        branch = progress.branch or "-"
        line = f"\r[{bar}] {progress.processed}/{progress.total} | {branch} | {progress.sha[:7]}"
        print(line, end="", file=self.stream, flush=True)

    def close(self) -> None:
        print(file=self.stream)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agente-versionado-cli",
        description="Herramientas de línea de comandos del agente de versionado",
    )
    parser.add_argument("--config", type=Path, help="Archivo de configuración TOML")
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan = subparsers.add_parser("scan", help="Detecta y analiza los cambios del repositorio")
    scan.add_argument(
        "--repo", type=Path, help="Ruta del repositorio (por defecto, la configuración)"
    )
    scan.add_argument("--branch", help="Rama principal (por defecto, la configuración)")
    scan.add_argument(
        "--full",
        action="store_true",
        help="Recorre todo el historial aunque haya avance guardado",
    )
    scan.add_argument(
        "--retry-errors",
        action="store_true",
        help="Vuelve a intentar los eventos que fallaron",
    )
    scan.add_argument("--no-progress", action="store_true", help="No muestra la barra de progreso")

    hook = subparsers.add_parser(
        "install-hook", help="Instala el hook post-commit en el repositorio"
    )
    hook.add_argument("--repo", type=Path, help="Ruta del repositorio")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Ejecuta la CLI y devuelve el código de salida."""
    args = build_parser().parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Error de configuración: {exc}", file=sys.stderr)
        return 2

    repo_path = args.repo or config.app.repo_path
    branch = getattr(args, "branch", None) or config.app.main_branch

    try:
        repository = GitRepository(repo_path, main_branch=branch)

        if args.command == "install-hook":
            installation = install_hook(repository)
            if not installation.changed:
                print(f"El hook ya estaba instalado en {installation.path}")
            elif installation.backup is not None:
                print(
                    f"Hook instalado en {installation.path} "
                    f"(respaldo del anterior: {installation.backup})"
                )
            else:
                print(f"Hook instalado en {installation.path}")
            return 0

        database = Database(config.database.path)
        database.initialize()
        with AgentStore(database) as store:
            if args.retry_errors:
                retried = store.reset_error_events()
                if retried:
                    print(f"Reintentando {retried} evento(s) con error.")

            spool = EventSpool(repository.git_dir)
            progress_bar = None if args.no_progress or not sys.stderr.isatty() else ProgressBar()
            scanner = Scanner(
                repository,
                store,
                spool,
                progress=progress_bar.update if progress_bar is not None else None,
            )
            try:
                summary = scanner.scan(full=args.full)
            finally:
                if progress_bar is not None:
                    progress_bar.close()

        _print_summary(summary)
        return 0
    except KeyboardInterrupt:
        print(
            "\nEscaneo interrumpido. El avance quedó guardado; "
            "ejecuta 'scan' de nuevo para continuar.",
            file=sys.stderr,
        )
        return 130
    except (GitError, ScanError, DatabaseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _print_summary(summary: ScanSummary) -> None:
    print(f"Ramas analizadas: {summary.branches}")
    print(f"Eventos del hook registrados: {summary.hook_events}")
    print(f"Commits encolados por reconciliación: {summary.reconciliation_events}")
    print(f"Commits analizados: {summary.processed}")
    print(f"Errores de análisis: {summary.errors}")
    print(f"Nuevas integraciones en la rama principal: {summary.new_integrations}")
    print(f"Total de commits registrados: {summary.total_commits}")


if __name__ == "__main__":
    raise SystemExit(main())
