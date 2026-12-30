"""Interfaz de línea de comandos del agente.

Comandos disponibles:

- ``scan``: detecta los commits del repositorio (con barra de progreso).
- ``analyze``: clasifica los commits detectados según Semantic Versioning.
- ``propose``: genera una propuesta de versión a partir de cambios pendientes.
- ``proposals``: lista propuestas de versión.
- ``show-proposal``: muestra el detalle de una propuesta.
- ``decide``: registra una decisión explícita sobre una propuesta.
- ``apply``: aplica una propuesta autorizada y vigente.
- ``baseline``: registra una línea base de versión para un proyecto existente.
- ``install-hook``: instala el hook ``post-commit``.
"""

from __future__ import annotations

import argparse
import json
import sys
from importlib import resources
from pathlib import Path
from typing import TextIO

from agente_versionado.analyzer.service import AnalysisSummary, AnalyzerService
from agente_versionado.config import ConfigError, load_config
from agente_versionado.db import (
    Database,
    DatabaseError,
    migrate_legacy_database,
    resolve_database_path,
)
from agente_versionado.events import EventSpool
from agente_versionado.git_client import GitError
from agente_versionado.git_repository import GitRepository
from agente_versionado.hooks import install_hook
from agente_versionado.scanner import ScanError, Scanner, ScanSummary
from agente_versionado.storage import AgentStore
from agente_versionado.versioning.applier import VersionApplier
from agente_versionado.versioning.service import VersioningError, VersioningService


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

    review = subparsers.add_parser(
        "review", help="Muestra un resumen de los cambios detectados en el repositorio"
    )
    _add_repository_arguments(review)
    review.add_argument(
        "--all",
        action="store_true",
        help="Incluye también commits ya publicados/versionados",
    )
    review.add_argument(
        "--files",
        action="store_true",
        help="Muestra los archivos afectados por cada commit",
    )

    propose = subparsers.add_parser(
        "propose", help="Genera una propuesta de versión para los cambios pendientes"
    )
    _add_repository_arguments(propose)

    proposals = subparsers.add_parser("proposals", help="Lista las propuestas de versión")
    _add_repository_arguments(proposals)

    show = subparsers.add_parser("show-proposal", help="Muestra una propuesta de versión")
    _add_repository_arguments(show)
    show.add_argument("id", type=int, help="ID de la propuesta")

    decide = subparsers.add_parser("decide", help="Registra una decisión sobre una propuesta")
    _add_repository_arguments(decide)
    decide.add_argument("id", type=int, help="ID de la propuesta")
    decide.add_argument(
        "decision",
        choices=["approve", "reject", "postpone"],
        help="Decisión explícita del desarrollador",
    )
    decide.add_argument("--note", help="Nota opcional de la decisión")

    apply_cmd = subparsers.add_parser("apply", help="Aplica una propuesta autorizada")
    _add_repository_arguments(apply_cmd)
    apply_cmd.add_argument("id", type=int, help="ID de la propuesta autorizada")

    baseline = subparsers.add_parser(
        "baseline", help="Crea una propuesta de línea base para un proyecto existente"
    )
    _add_repository_arguments(baseline)

    release = subparsers.add_parser(
        "release",
        help="Automatiza review/propuesta/autorización/aplicación y pregunta si hacer push",
    )
    _add_repository_arguments(release)
    release.add_argument(
        "--yes",
        action="store_true",
        help="Confirma automáticamente approve+apply (el push se pregunta salvo --push)",
    )
    release.add_argument(
        "--push",
        choices=["yes", "no", "ask"],
        default="ask",
        help="Publicar en remoto tras aplicar: yes, no o ask (por defecto: ask)",
    )
    release.add_argument(
        "--remote", default=None, help="Remoto Git para push (por defecto: origin)"
    )
    release.add_argument(
        "--no-push-tag",
        action="store_true",
        help="No publicar la etiqueta de versión",
    )
    release.add_argument(
        "--no-push-branch",
        action="store_true",
        help="No publicar la rama",
    )

    comandos = subparsers.add_parser("comandos", help="Muestra la lista de comandos disponibles")
    comandos.add_argument(
        "--print-path",
        action="store_true",
        help="Muestra la ruta del archivo de comandos",
    )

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


def _load_commands_text() -> str:
    try:
        return (
            resources.files("agente_versionado")
            .joinpath("data/comandos_terminal.txt")
            .read_text(encoding="utf-8")
        )
    except Exception:
        fallback = Path(__file__).resolve().parents[2] / "docs" / "comandos_terminal.txt"
        if fallback.exists():
            return fallback.read_text(encoding="utf-8")
        return "No se encontró la lista de comandos."


def main(argv: list[str] | None = None) -> int:
    """Ejecuta la CLI y devuelve el código de salida."""
    args = build_parser().parse_args(argv)

    if args.command == "comandos":
        text = _load_commands_text()
        if getattr(args, "print_path", False):
            try:
                path = resources.files("agente_versionado").joinpath("data/comandos_terminal.txt")
                print(path)
            except Exception:
                pass
        print(text)
        return 0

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

        database_path = resolve_database_path(config.database.path, git_dir=repository.git_dir)
        migrated_from = None
        cwd_repo = Path.cwd().resolve()
        if (
            database_path == repository.git_dir / "agente" / "agente.db"
            and repository.path.resolve() == cwd_repo
        ):
            migrated_from = migrate_legacy_database(database_path)
        if migrated_from is not None:
            print(f"Base de datos migrada desde {migrated_from} a {database_path}")
        database = Database(database_path)
        database.initialize()
        with AgentStore(database) as store:
            versioning = VersioningService(repository, store, config.versioning)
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

            if args.command == "scan":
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

            if args.command == "review":
                _print_review(
                    store,
                    repository,
                    main_branch=repository.main_branch,
                    show_all=args.all,
                    show_files=args.files,
                )
                return 0

            if args.command == "release":
                return _run_release(
                    args=args,
                    config=config,
                    repository=repository,
                    store=store,
                    versioning=versioning,
                    progress_bar=progress_bar,
                )

            if args.command == "propose":
                proposal = versioning.create_release_proposal()
                _print_proposal(proposal)
                return 0

            if args.command == "proposals":
                proposals = store.list_proposals()
                if not proposals:
                    print("No hay propuestas registradas.")
                    return 0
                for proposal in proposals:
                    print(
                        f"#{proposal.id} [{proposal.status}] {proposal.kind} "
                        f"{proposal.previous_version} -> {proposal.proposed_version} "
                        f"({proposal.bump}, {proposal.confidence})"
                    )
                return 0

            if args.command == "show-proposal":
                proposal = store.get_proposal(args.id)
                if proposal is None:
                    print(f"No existe la propuesta #{args.id}.", file=sys.stderr)
                    return 1
                _print_proposal(proposal, verbose=True)
                return 0

            if args.command == "decide":
                proposal = versioning.decide(args.id, args.decision, note=args.note)
                print(f"Propuesta #{proposal.id} actualizada: {proposal.status}.")
                return 0

            if args.command == "apply":
                applier = VersionApplier(repository, store, versioning)
                result = applier.apply(args.id)
                print(f"Propuesta #{result.proposal_id} aplicada.")
                print(f"Versión: {result.version}")
                print(f"Etiqueta: {result.tag}")
                print(f"Commit: {result.commit_sha}")
                return 0

            if args.command == "baseline":
                proposal = versioning.create_baseline_proposal()
                _print_proposal(proposal)
                return 0

        print(f"Comando no soportado: {args.command}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(
            "\nOperación interrumpida. El avance quedó guardado; "
            "ejecuta el comando de nuevo para continuar.",
            file=sys.stderr,
        )
        return 130
    except (GitError, ScanError, DatabaseError, VersioningError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _confirm(prompt: str, *, default_no: bool = True) -> bool:
    suffix = " [s/N]: " if default_no else " [S/n]: "
    try:
        answer = input(prompt + suffix)
    except EOFError:
        return False
    answer = answer.strip().lower()
    if not answer:
        return not default_no
    return answer in {"s", "si", "sí", "y", "yes"}


def _run_release(
    *,
    args: argparse.Namespace,
    config,
    repository: GitRepository,
    store: AgentStore,
    versioning: VersioningService,
    progress_bar: ProgressBar | None,
) -> int:
    # 1) Scan
    print("=== SCAN ===")
    spool = EventSpool(repository.git_dir)
    scanner = Scanner(
        repository,
        store,
        spool,
        progress=(
            (
                lambda progress: progress_bar.update(
                    progress.processed, progress.total, progress.branch or "-", progress.sha
                )
            )
            if progress_bar is not None
            else None
        ),
    )
    try:
        summary = scanner.scan(full=False)
    finally:
        if progress_bar is not None:
            progress_bar.close()
    _print_scan_summary(summary)

    # 2) Analyze
    print("\n=== ANALYZE ===")
    analyze_bar = None if args.no_progress or not sys.stderr.isatty() else ProgressBar()
    analyzer = AnalyzerService(
        repository,
        store,
        max_file_bytes=config.analysis.max_file_bytes,
        max_patch_bytes=config.analysis.max_patch_bytes,
        progress=(
            (
                lambda progress: analyze_bar.update(
                    progress.processed,
                    progress.total,
                    progress.classification.value,
                    progress.sha,
                )
            )
            if analyze_bar is not None
            else None
        ),
    )
    try:
        analysis_summary = analyzer.analyze()
    finally:
        if analyze_bar is not None:
            analyze_bar.close()
    _print_analysis_summary(analysis_summary)

    # 3) Review
    print("\n=== REVIEW (todos los cambios) ===")
    _print_review(
        store, repository, main_branch=repository.main_branch, show_all=True, show_files=False
    )

    # 4) Propose
    print("\n=== PROPOSE ===")
    proposal = versioning.create_release_proposal()
    _print_proposal(proposal)

    # 5) Approve + apply (automatizado, con confirmación)
    auto_confirm = bool(getattr(args, "yes", False)) or bool(
        getattr(config.release, "auto_approve", False)
        and getattr(config.release, "auto_apply", False)
    )
    if not auto_confirm:
        ok = _confirm(
            "\n?Autorizar y aplicar la propuesta "
            f"#{proposal.id} ({proposal.previous_version} -> {proposal.proposed_version})?",
            default_no=True,
        )
        if not ok:
            print("Operación cancelada. La propuesta queda pendiente.")
            return 0

    proposal = versioning.decide(proposal.id, "approve")
    print(f"\nPropuesta #{proposal.id} autorizada.")

    applier = VersionApplier(repository, store, versioning)
    result = applier.apply(proposal.id)
    print(f"Propuesta #{result.proposal_id} aplicada.")
    print(f"Versión: {result.version}")
    print(f"Etiqueta: {result.tag}")
    print(f"Commit: {result.commit_sha}")

    # 6) Push confirmation
    push_mode = getattr(args, "push", "ask")
    remote = getattr(args, "remote", None) or getattr(config.release, "remote", "origin")
    push_branch = not bool(getattr(args, "no_push_branch", False)) and bool(
        config.release.push_branch
    )
    push_tag = not bool(getattr(args, "no_push_tag", False)) and bool(config.release.push_tag)

    should_push = False
    if push_mode == "yes":
        should_push = True
    elif push_mode == "no":
        should_push = False
    elif config.release.auto_push:
        should_push = True
    else:
        should_push = _confirm(
            f"¿Hacer git push de la nueva versión ({result.tag}) al remoto '{remote}'?",
            default_no=True,
        )

    if should_push:
        print("\n=== PUSH ===")
        push_result = applier.push_release(
            remote=remote,
            branch=repository.main_branch,
            tag=result.tag,
            push_branch=push_branch,
            push_tag=push_tag,
        )
        if push_result.pushed_branch:
            print(f"Rama publicada: {push_result.branch} -> {push_result.remote}")
        if push_result.pushed_tag:
            print(f"Etiqueta publicada: {push_result.tag} -> {push_result.remote}")
    else:
        print("Push omitido. La versión quedó local.")

    return 0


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


def _print_proposal(proposal, verbose: bool = False) -> None:
    print(f"Propuesta #{proposal.id} [{proposal.status}] ({proposal.kind})")
    print(f"Versión actual: {proposal.previous_version}")
    print(f"Versión propuesta: {proposal.proposed_version}")
    print(f"Incremento: {proposal.bump}")
    print(f"Confianza: {proposal.confidence}")
    print(f"Justificación: {proposal.justification}")
    if proposal.version_file:
        print(f"Archivo de versión: {proposal.version_file}")
    if proposal.commit_shas:
        print("Commits incluidos:")
        for sha in proposal.commit_shas:
            print(f"  - {sha[:12]}")
    if proposal.files:
        print("Archivos afectados:")
        for path in proposal.files[:20]:
            print(f"  - {path}")
        if len(proposal.files) > 20:
            print(f"  ... y {len(proposal.files) - 20} más")
    if proposal.warnings:
        print("Advertencias:")
        for warning in proposal.warnings:
            print(f"  - {warning}")
    if verbose:
        print("Snapshot:")
        print(json.dumps(proposal.snapshot, ensure_ascii=False, indent=2))


def _print_review(
    store: AgentStore,
    repository: GitRepository,
    *,
    main_branch: str,
    show_all: bool,
    show_files: bool,
) -> None:
    latest_tag = repository.latest_tag()
    published_after_shas = (
        set(repository.commit_shas([latest_tag])) if latest_tag is not None else None
    )
    summary = store.review_summary(main_branch, published_after_shas=published_after_shas)
    scope = "todos los commits registrados" if show_all else "commits pendientes/no publicados"
    print(f"Resumen del repositorio: {repository.path}")
    print(f"Rama principal: {main_branch}")
    print(f"Alcance: {scope}")
    print(f"Total de commits registrados: {summary['total_commits']}")
    print(f"Commits analizados: {summary['analyzed']}")
    print(f"Commits pendientes de versión: {summary['pending_version']}")
    print(f"Commits publicados: {summary['published']}")
    print(f"Propuestas pendientes: {summary['proposals_pending']}")
    print(f"Propuestas autorizadas: {summary['proposals_authorized']}")

    commits = store.review_commits(pending_only=not show_all)
    if not commits:
        print("\nNo hay cambios para mostrar en este alcance.")
    else:
        print(f"\nCambios ({len(commits)}):")
        for item in commits:
            sha = str(item["sha"])[:12]
            classification = item.get("classification") or "SIN_ANALISIS"
            confidence = item.get("confidence") or "-"
            state = item.get("state") or "-"
            files_count = item.get("files_count") or 0
            message = str(item.get("message") or "").splitlines()[0]
            print(
                f"- {sha} [{state}] {classification}/{confidence} "
                f"({files_count} archivo(s)) {message}"
            )
            if show_files:
                files = store.commit_files(int(item["id"]))
                for change in files:
                    label = change.path
                    if change.old_path:
                        label = f"{change.old_path} -> {change.path}"
                    print(f"    * {change.status}: {label}")

    latest = store.latest_applied_version()
    if latest:
        print(
            "\nÚltima versión aplicada: "
            f"{latest['version']} (tag {latest['tag']}, commit {str(latest['commit_sha'])[:12]})"
        )
    else:
        print("\nÚltima versión aplicada: (ninguna)")

    proposals = store.list_proposals()
    if proposals:
        latest_proposal = proposals[0]
        print(
            "Última propuesta: "
            f"#{latest_proposal.id} [{latest_proposal.status}] "
            f"{latest_proposal.previous_version} -> {latest_proposal.proposed_version} "
            f"({latest_proposal.bump}, {latest_proposal.confidence})"
        )


if __name__ == "__main__":
    raise SystemExit(main())
