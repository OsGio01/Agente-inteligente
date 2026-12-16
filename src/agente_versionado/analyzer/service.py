"""Servicio de análisis de commits.

Orquesta la lectura del diff, la comparación de la API pública, la
clasificación, el almacenamiento de resultados, la detección de duplicados y la
agrupación de cambios pendientes. El análisis es incremental: los commits que ya
tienen resultado no se vuelven a procesar.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from agente_versionado.analyzer.classifier import classify
from agente_versionado.analyzer.diff_analysis import analyze_files, classify_path
from agente_versionado.analyzer.duplicates import find_duplicate_pairs
from agente_versionado.analyzer.grouping import PendingChange, build_pending_group
from agente_versionado.analyzer.messages import parse_message
from agente_versionado.analyzer.models import (
    AnalysisResult,
    ApiChange,
    ApiDiff,
    BumpLevel,
    Confidence,
)
from agente_versionado.analyzer.python_api import (
    ApiParseError,
    compare_modules,
    parse_module_api,
)
from agente_versionado.git_client import GitError
from agente_versionado.git_repository import (
    FileChange,
    FileTooLargeError,
    GitRepository,
)
from agente_versionado.storage import AgentStore, CommitRecord


@dataclass(frozen=True)
class AnalysisProgress:
    """Avance del análisis de commits."""

    processed: int
    total: int
    sha: str
    classification: BumpLevel


@dataclass(frozen=True)
class AnalysisSummary:
    """Resultado de una pasada de análisis."""

    total: int
    analyzed: int
    errors: int
    duplicates: int
    groups: int
    pending: int


ProgressCallback = Callable[[AnalysisProgress], None]


class AnalyzerService:
    """Analiza y clasifica los commits registrados."""

    def __init__(
        self,
        repository: GitRepository,
        store: AgentStore,
        *,
        max_file_bytes: int = 512_000,
        max_patch_bytes: int = 1_000_000,
        progress: ProgressCallback | None = None,
    ) -> None:
        self.repository = repository
        self.store = store
        self.max_file_bytes = max_file_bytes
        self.max_patch_bytes = max_patch_bytes
        self.progress = progress

    def analyze(self) -> AnalysisSummary:
        """Analiza los commits que aún no tienen resultado."""
        commits = self.store.commits_without_analysis()
        total = len(commits)
        analyzed = 0
        errors = 0

        for commit in commits:
            try:
                result = self._analyze_commit(commit)
            except (GitError, OSError) as exc:
                result = _failure_result(exc)
                errors += 1
            else:
                analyzed += 1

            self.store.save_analysis(commit.id, result)
            if self.progress is not None:
                self.progress(
                    AnalysisProgress(
                        processed=analyzed + errors,
                        total=total,
                        sha=commit.sha,
                        classification=result.classification,
                    )
                )

        duplicates = self._update_duplicates()
        groups, pending = self._rebuild_groups()
        return AnalysisSummary(
            total=total,
            analyzed=analyzed,
            errors=errors,
            duplicates=duplicates,
            groups=groups,
            pending=pending,
        )

    def _analyze_commit(self, commit: CommitRecord) -> AnalysisResult:
        detail = self.repository.show_commit(commit.sha)
        files = self.store.commit_files(commit.id) or list(detail.files)

        patch_id = commit.patch_id or self.repository.patch_id(commit.sha, self.max_patch_bytes)
        if patch_id is not None and commit.patch_id is None:
            self.store.set_patch_id(commit.id, patch_id)

        impact = analyze_files(files)
        api = self._api_diff(detail.commit.parents, commit.sha, files)
        message = parse_message(detail.commit.message)
        return classify(message, api, impact)

    def _api_diff(
        self, parents: tuple[str, ...], sha: str, files: Sequence[FileChange]
    ) -> ApiDiff | None:
        parent = parents[0] if parents else None
        changes = []
        analyzed_files = 0
        skipped: list[str] = []

        for change in files:
            if classify_path(change.path) != "python":
                continue
            if not _is_public_module(change.path):
                continue

            before_path = change.old_path or change.path
            try:
                if (
                    change.status == "R"
                    and change.old_path
                    and change.old_path != change.path
                    and _is_public_module(change.old_path)
                ):
                    changes.append(
                        ApiChange(
                            BumpLevel.MAJOR,
                            "modulo_renombrado",
                            change.path,
                            f"se renombra el módulo público '{change.old_path}' a '{change.path}'",
                        )
                    )

                before_source = (
                    self.repository.read_file(parent, before_path, self.max_file_bytes)
                    if parent is not None
                    else None
                )
                after_source = (
                    None
                    if change.status == "D"
                    else self.repository.read_file(sha, change.path, self.max_file_bytes)
                )
            except FileTooLargeError:
                skipped.append(change.path)
                continue

            try:
                before_api = parse_module_api(before_source) if before_source is not None else None
                after_api = parse_module_api(after_source) if after_source is not None else None
            except ApiParseError:
                skipped.append(change.path)
                continue

            changes.extend(compare_modules(before_api, after_api, change.path))
            analyzed_files += 1

        if analyzed_files == 0 and not skipped:
            return None
        return ApiDiff(
            changes=tuple(changes),
            analyzed_files=analyzed_files,
            skipped_files=tuple(skipped),
        )

    def _update_duplicates(self) -> int:
        pairs = find_duplicate_pairs(self.store.commits_with_patch_id())
        self.store.replace_duplicate_pairs(pairs)
        return len(pairs)

    def _rebuild_groups(self) -> tuple[int, int]:
        tag = self.repository.latest_tag()
        published = set(self.repository.commit_shas([tag])) if tag else set()
        records = self.store.pending_analyzed_commits(self.repository.main_branch)
        pending = [
            PendingChange(
                commit_id=record.id,
                classification=BumpLevel(record.classification),
                confidence=Confidence(record.confidence),
            )
            for record in records
            if record.sha not in published
        ]
        group = build_pending_group(pending)
        self.store.replace_change_groups(
            [
                (
                    group.classification.value,
                    group.confidence.value,
                    group.rationale,
                    group.commit_ids,
                )
            ]
            if group is not None
            else []
        )
        return (1 if group is not None else 0, len(pending))


def _is_public_module(path: str) -> bool:
    name = PurePosixPath(path).name
    return name == "__init__.py" or not name.startswith("_")


def _failure_result(exc: Exception) -> AnalysisResult:
    return AnalysisResult(
        classification=BumpLevel.SIN_DETERMINAR,
        proposed_classification=BumpLevel.SIN_DETERMINAR,
        confidence=Confidence.BAJA,
        justification=f"No se pudo analizar el commit: {exc}",
        evidence=(),
        warnings=("El análisis falló y requiere revisión manual.",),
        is_definitive=False,
    )
