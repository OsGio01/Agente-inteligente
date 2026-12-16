"""Interfaz de línea de comandos del agente.

Comandos disponibles:

- ``scan``: detecta los commits del repositorio (con barra de progreso).
- ``analyze``: clasifica los commits detectados según Semantic Versioning.
- ``install-hook``: instala el hook ``post-commit``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TextIO

from agente_versionado.analyzer.service import AnalysisSummary, AnalyzerService
from agente_versionado.config import ConfigError, load_config
from agente_versionado.db import Database, DatabaseError
from agente_versionado.events import EventSpool
from agente_versionado.git_client import GitError
from agente_versionado.git_repository import GitRepository
from agente_versionado.hooks import install_hook
from agente_versionado.scanner import ScanError, Scanner, ScanSummary
from agente_versionado.storage import AgentStore


class ProgressBar:
    """Barra de progreso de texto para la terminal."""

    def __init__(self, stream: TextIO | None = None, width: int = 30) -> None:
        self.stream = stream if stream is not None else sys.stderr
        self.width = width

    def update(self, processed: int, total: int, detail: str, sha: str) -> None:
        fraction = processed / total if total else 1.0
        filled = min(self.width, int(self.width * fraction))
        bar = "#" * filled + "-" * (self.width - filled)
        line = f"\r[{bar}] {processed}/{total} | {detail} | {sha[:7]}"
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

    scan = subparsers.add_parser("scan", help="Detecta los cambios del repositorio")
    _add_repository_arguments(scan)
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

    analyze = subparsers.add_parser(
        "analyze", help="Clasifica los commits detectados según Semantic Versioning"
    )
    _add_repository_arguments(analyze)

    hook = subparsers.add_parser(
        "install-hook", help="Instala el hook post-commit en el repositorio"
    )
    hook.add_argument("--repo", type=Path, help="Ruta del repositorio")
    return parser


def _add_repository_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--repo", type=Path, help="Ruta del repositorio (por defecto, la configuración)"
    )
    parser.add_argument("--branch", help="Rama principal (por defecto, la configuración)")
    parser.add_argument(
        "--no-progress", action="store_true", help="No muestra la barra de progreso"
    )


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
            progress_bar = None if args.no_progress or not sys.stderr.isatty() else ProgressBar()

            if args.command == "analyze":
                service = AnalyzerService(
                    repository,
                    store,
                    max_file_bytes=config.analysis.max_file_bytes,
                    max_patch_bytes=config.analysis.max_patch_bytes,
                    progress=(
                        (
                            lambda progress: progress_bar.update(
                                progress.processed,
                                progress.total,
                                progress.classification.value,
                                progress.sha,
                            )
                        )
                        if progress_bar is not None
                        else None
                    ),
                )
                try:
                    analysis_summary = service.analyze()
                finally:
                    if progress_bar is not None:
                        progress_bar.close()
                _print_analysis_summary(analysis_summary)
                return 0

            if args.retry_errors:
                retried = store.reset_error_events()
                if retried:
                    print(f"Reintentando {retried} evento(s) con error.")

            spool = EventSpool(repository.git_dir)
            scanner = Scanner(
                repository,
                store,
                spool,
                progress=(
                    (
                        lambda progress: progress_bar.update(
                            progress.processed,
                            progress.total,
                            progress.branch or "-",
                            progress.sha,
                        )
                    )
                    if progress_bar is not None
                    else None
                ),
            )
            try:
                summary = scanner.scan(full=args.full)
            finally:
                if progress_bar is not None:
                    progress_bar.close()

        _print_scan_summary(summary)
        return 0
    except KeyboardInterrupt:
        print(
            "\nOperación interrumpida. El avance quedó guardado; "
            "ejecuta el comando de nuevo para continuar.",
            file=sys.stderr,
        )
        return 130
    except (GitError, ScanError, DatabaseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _print_scan_summary(summary: ScanSummary) -> None:
    print(f"Ramas analizadas: {summary.branches}")
    print(f"Eventos del hook registrados: {summary.hook_events}")
    print(f"Commits encolados por reconciliación: {summary.reconciliation_events}")
    print(f"Commits detectados: {summary.processed}")
    print(f"Errores de detección: {summary.errors}")
    print(f"Nuevas integraciones en la rama principal: {summary.new_integrations}")
    print(f"Total de commits registrados: {summary.total_commits}")


def _print_analysis_summary(summary: AnalysisSummary) -> None:
    print(f"Commits revisados en esta pasada: {summary.total}")
    print(f"Commits analizados: {summary.analyzed}")
    print(f"Errores de análisis: {summary.errors}")
    print(f"Duplicados detectados: {summary.duplicates}")
    print(f"Grupos de cambios pendientes: {summary.groups}")
    print(f"Cambios pendientes de versión: {summary.pending}")


if __name__ == "__main__":
    raise SystemExit(main())
