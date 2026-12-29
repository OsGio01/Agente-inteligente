"""Servicios de acumulación, propuestas y decisiones de versionado."""

from __future__ import annotations

from dataclasses import dataclass

from agente_versionado.analyzer.models import BumpLevel, Confidence, highest, weakest
from agente_versionado.config import VersioningSection
from agente_versionado.git_repository import GitRepository
from agente_versionado.storage import AgentStore, PendingCommitRecord, ProposalRecord
from agente_versionado.versioning.semver import SemVer, VersionError
from agente_versionado.versioning.version_source import (
    VersionSource,
    detect_version_source,
    file_hash,
)


class VersioningError(Exception):
    """Error de negocio durante la administración de versiones."""


@dataclass(frozen=True)
class PendingVersionState:
    """Estado actual de cambios pendientes y versión base."""

    current_version: SemVer
    current_version_source: str
    latest_tag: str | None
    version_file: VersionSource | None
    commits: list[PendingCommitRecord]

    @property
    def has_pending(self) -> bool:
        return bool(self.commits)


@dataclass(frozen=True)
class ProposalPreview:
    """Resultado de calcular una propuesta sin efectos secundarios externos."""

    kind: str
    previous_version: str
    proposed_version: str
    bump: str
    confidence: str
    justification: str
    warnings: list[str]
    files: list[str]
    commit_ids: list[int]
    commit_shas: list[str]
    version_file: str | None
    snapshot: dict[str, object]


class VersioningService:
    """Orquesta la generación y gestión de propuestas de versión."""

    def __init__(
        self,
        repository: GitRepository,
        store: AgentStore,
        config: VersioningSection,
    ) -> None:
        self.repository = repository
        self.store = store
        self.config = config

    def pending_state(self) -> PendingVersionState:
        latest_tag = self.repository.latest_tag(self.config.tag_prefix)
        current_version, source = self._current_version(latest_tag)
        published_shas = (
            set(self.repository.commit_shas([latest_tag])) if latest_tag is not None else set()
        )
        commits = self.store.pending_version_commits(self.repository.main_branch, published_shas)
        version_file = self._detect_version_file()
        return PendingVersionState(
            current_version=current_version,
            current_version_source=source,
            latest_tag=latest_tag,
            version_file=version_file,
            commits=commits,
        )

    def create_release_proposal(self) -> ProposalRecord:
        state = self.pending_state()
        if not state.has_pending:
            raise VersioningError("No hay cambios pendientes integrados en la rama principal.")

        preview = self._build_release_preview(state)
        proposal_id = self.store.create_proposal(
            kind=preview.kind,
            previous_version=preview.previous_version,
            proposed_version=preview.proposed_version,
            bump=preview.bump,
            confidence=preview.confidence,
            justification=preview.justification,
            version_file=preview.version_file,
            snapshot=preview.snapshot,
            warnings=preview.warnings,
            files=preview.files,
            commit_ids=preview.commit_ids,
        )
        proposal = self.store.get_proposal(proposal_id)
        if proposal is None:  # pragma: no cover - defensive
            raise VersioningError("No se pudo cargar la propuesta recién creada.")
        return proposal

    def create_baseline_proposal(self) -> ProposalRecord:
        state = self.pending_state()
        version = state.current_version
        version_file = state.version_file
        reason = "Línea base detectada a partir del estado actual del repositorio."
        justification = (
            f"Se propone registrar {version.format(prefix='')} como línea base oficial. "
            "No se reescribe historial ni se inventan versiones anteriores."
        )
        snapshot = self._snapshot(
            kind="baseline",
            state=state,
            proposed_version=version,
            bump="SIN_INCREMENTO",
            commit_ids=[],
        )
        proposal_id = self.store.create_proposal(
            kind="baseline",
            previous_version=version.format(prefix=""),
            proposed_version=version.format(prefix=""),
            bump="SIN_INCREMENTO",
            confidence="ALTA",
            justification=justification,
            version_file=str(version_file.path.relative_to(self.repository.path))
            if version_file
            else None,
            snapshot=snapshot,
            warnings=[reason] if state.latest_tag is None else [],
            files=[],
            commit_ids=[],
        )
        proposal = self.store.get_proposal(proposal_id)
        if proposal is None:  # pragma: no cover - defensive
            raise VersioningError("No se pudo cargar la propuesta de línea base.")
        return proposal

    def decide(self, proposal_id: int, decision: str, note: str | None = None) -> ProposalRecord:
        proposal = self._require_proposal(proposal_id)
        if proposal.status in {"aplicada", "invalidada"}:
            raise VersioningError(
                f"La propuesta #{proposal_id} no puede cambiarse porque está {proposal.status}."
            )
        mapping = {
            "approve": "autorizada",
            "reject": "rechazada",
            "postpone": "pospuesta",
        }
        if decision not in mapping:
            raise VersioningError("Decisión inválida. Usa approve, reject o postpone.")
        status = mapping[decision]
        if status == "autorizada":
            self.validate_snapshot(proposal)
        self.store.set_proposal_status(proposal_id, status, decision_note=note)
        return self._require_proposal(proposal_id)

    def validate_snapshot(self, proposal: ProposalRecord) -> None:
        current = self._snapshot(
            kind=proposal.kind,
            state=self.pending_state(),
            proposed_version=SemVer.parse(proposal.proposed_version, prefix=""),
            bump=proposal.bump,
            commit_ids=self.store.proposal_commit_ids(proposal.id),
        )
        expected = proposal.snapshot
        comparable_keys = [
            "main_sha",
            "current_version",
            "proposed_version",
            "bump",
            "commit_shas",
            "version_file",
            "version_file_hash",
            "latest_tag",
        ]
        for key in comparable_keys:
            if expected.get(key) != current.get(key):
                reason = (
                    f"La propuesta ya no es válida porque cambió '{key}' "
                    f"(esperado={expected.get(key)!r}, actual={current.get(key)!r})."
                )
                self.store.set_proposal_status(proposal.id, "invalidada", invalidated_reason=reason)
                raise VersioningError(reason)

    def _build_release_preview(self, state: PendingVersionState) -> ProposalPreview:
        bump = highest([BumpLevel(commit.classification) for commit in state.commits])
        confidence = weakest([Confidence(commit.confidence) for commit in state.commits])
        if bump is BumpLevel.SIN_INCREMENTO:
            proposed = state.current_version
        else:
            proposed = state.current_version.bump(bump)

        warnings: list[str] = []
        for commit in state.commits:
            for warning in commit.warnings:
                if warning not in warnings:
                    warnings.append(warning)
            if not commit.is_definitive:
                msg = f"El commit {commit.sha[:7]} no tiene clasificación definitiva."
                if msg not in warnings:
                    warnings.append(msg)

        files = self._files_for_commits(state.commits)
        commit_ids = [commit.id for commit in state.commits]
        commit_shas = [commit.sha for commit in state.commits]
        justification = self._justification(
            state.current_version, proposed, bump, confidence, state.commits, warnings
        )
        snapshot = self._snapshot(
            kind="release",
            state=state,
            proposed_version=proposed,
            bump=bump.value,
            commit_ids=commit_ids,
        )
        version_file = None
        if state.version_file is not None:
            version_file = str(state.version_file.path.relative_to(self.repository.path))
        return ProposalPreview(
            kind="release",
            previous_version=state.current_version.format(prefix=""),
            proposed_version=proposed.format(prefix=""),
            bump=bump.value,
            confidence=confidence.value,
            justification=justification,
            warnings=warnings,
            files=files,
            commit_ids=commit_ids,
            commit_shas=commit_shas,
            version_file=version_file,
            snapshot=snapshot,
        )

    def _justification(
        self,
        current: SemVer,
        proposed: SemVer,
        bump: BumpLevel,
        confidence: Confidence,
        commits: list[PendingCommitRecord],
        warnings: list[str],
    ) -> str:
        base = (
            f"Se propone {proposed.format(prefix='')} (antes {current.format(prefix='')}) "
            f"por un impacto global {bump.value} con confianza {confidence.value}, "
            f"calculado a partir de {len(commits)} cambio(s) pendiente(s) integrado(s) en "
            f"{self.repository.main_branch}."
        )
        details = [f"{c.sha[:7]}: {c.classification}/{c.confidence}" for c in commits[:10]]
        if len(commits) > 10:
            details.append(f"... y {len(commits) - 10} cambio(s) más")
        text = base + " Cambios: " + "; ".join(details) + "."
        if warnings:
            text += " Advertencias: " + " | ".join(warnings[:5])
            if len(warnings) > 5:
                text += f" | ... y {len(warnings) - 5} advertencia(s) más"
        return text

    def _files_for_commits(self, commits: list[PendingCommitRecord]) -> list[str]:
        seen: set[str] = set()
        files: list[str] = []
        for commit in commits:
            for change in self.store.commit_files(commit.id):
                if change.path not in seen:
                    seen.add(change.path)
                    files.append(change.path)
        return files

    def _snapshot(
        self,
        *,
        kind: str,
        state: PendingVersionState,
        proposed_version: SemVer,
        bump: str,
        commit_ids: list[int],
    ) -> dict[str, object]:
        version_file = state.version_file
        version_file_hash = file_hash(version_file.path) if version_file is not None else None
        version_file_path = (
            str(version_file.path.relative_to(self.repository.path))
            if version_file is not None
            else None
        )
        main_sha = self.repository.main_branch_sha()
        commits = [c for c in state.commits if c.id in set(commit_ids)]
        commit_shas = [c.sha for c in commits] if commit_ids else []
        return {
            "kind": kind,
            "repo_path": str(self.repository.path),
            "main_branch": self.repository.main_branch,
            "main_sha": main_sha,
            "latest_tag": state.latest_tag,
            "current_version": state.current_version.format(prefix=""),
            "current_version_source": state.current_version_source,
            "proposed_version": proposed_version.format(prefix=""),
            "bump": bump,
            "tag_prefix": self.config.tag_prefix,
            "version_file": version_file_path,
            "version_file_hash": version_file_hash,
            "commit_ids": commit_ids,
            "commit_shas": commit_shas,
        }

    def _current_version(self, latest_tag: str | None) -> tuple[SemVer, str]:
        if latest_tag is not None:
            try:
                return SemVer.parse(latest_tag, prefix=self.config.tag_prefix), f"tag:{latest_tag}"
            except VersionError:
                pass
        applied = self.store.latest_applied_version()
        if applied is not None:
            try:
                return SemVer.parse(str(applied["version"]), prefix=""), "applied_versions"
            except VersionError:
                pass
        version_file = self._detect_version_file()
        if version_file is not None:
            return version_file.version, f"file:{version_file.path.name}"
        try:
            return SemVer.parse(self.config.initial_version, prefix=""), "config.initial_version"
        except VersionError as exc:
            raise VersioningError(f"La versión inicial configurada es inválida: {exc}") from exc

    def detect_version_file(self) -> VersionSource | None:
        return detect_version_source(self.repository.path, self.config.version_file)

    def _detect_version_file(self) -> VersionSource | None:
        return self.detect_version_file()

    def _require_proposal(self, proposal_id: int) -> ProposalRecord:
        proposal = self.store.get_proposal(proposal_id)
        if proposal is None:
            raise VersioningError(f"No existe la propuesta #{proposal_id}.")
        return proposal
