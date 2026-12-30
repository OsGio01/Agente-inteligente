"""Aplicación controlada de propuestas de versión.

La aplicación solo ocurre tras una autorización explícita y una validación
vigente. Los comandos Git mutantes de release se limitan a `add`, `commit` y
`tag` sobre el archivo de versión. El `push` remoto solo se ejecuta cuando el
usuario lo confirma explícitamente.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from agente_versionado.analyzer.models import BumpLevel
from agente_versionado.git_client import run_git_mutation
from agente_versionado.git_repository import GitRepository
from agente_versionado.storage import AgentStore, ProposalRecord
from agente_versionado.versioning.semver import SemVer
from agente_versionado.versioning.service import VersioningError, VersioningService
from agente_versionado.versioning.version_source import update_version_file


@dataclass(frozen=True)
class ApplyResult:
    proposal_id: int
    operation_id: int
    version: str
    tag: str
    commit_sha: str
    status: str


@dataclass(frozen=True)
class PushResult:
    remote: str
    branch: str | None
    tag: str | None
    pushed_branch: bool
    pushed_tag: bool


class VersionApplier:
    """Ejecuta el flujo de aplicación con checkpoints y recuperación."""

    def __init__(
        self,
        repository: GitRepository,
        store: AgentStore,
        versioning: VersioningService,
    ) -> None:
        self.repository = repository
        self.store = store
        self.versioning = versioning

    def apply(self, proposal_id: int) -> ApplyResult:
        proposal = self._require_applicable(proposal_id)
        if not self._is_recoverable(proposal):
            self.versioning.validate_snapshot(proposal)
            proposal = self.store.get_proposal(proposal_id)
            assert proposal is not None

        snapshot = proposal.snapshot
        version = SemVer.parse(str(snapshot["proposed_version"]), prefix="")
        tag_prefix = str(snapshot.get("tag_prefix", "v"))
        tag = version.format(prefix=tag_prefix)
        version_file_rel = snapshot.get("version_file")
        commit_ids = self.store.proposal_commit_ids(proposal_id)

        operation_id = self.store.create_operation(
            "apply_version",
            proposal_id,
            {
                "proposal_id": proposal_id,
                "tag": tag,
                "version": version.format(prefix=""),
                "version_file": version_file_rel,
            },
        )

        try:
            self.store.upsert_checkpoint(operation_id, "validated", "completado")

            target_file = self._resolve_version_file(version_file_rel)
            if proposal.kind == "release" and proposal.bump != BumpLevel.SIN_INCREMENTO.value:
                self._ensure_clean_worktree_for(target_file)
                if target_file is None:
                    raise VersioningError(
                        "No hay archivo de versión configurado/detectado para aplicar el release."
                    )
                self._ensure_version_file(target_file, version)
                self.store.upsert_checkpoint(operation_id, "version_file_updated", "completado")

                self._ensure_staged(target_file)
                self.store.upsert_checkpoint(operation_id, "version_file_staged", "completado")

                commit_sha = self._ensure_release_commit(target_file, tag)
                self.store.upsert_checkpoint(operation_id, "release_commit_created", "completado")
            else:
                # baseline / sin incremento: no se reescribe historial ni archivos.
                commit_sha = str(
                    snapshot.get("main_sha") or self.repository.main_branch_sha() or ""
                )
                if not commit_sha:
                    raise VersioningError("No se pudo determinar el commit para la línea base.")
                self.store.upsert_checkpoint(operation_id, "version_file_updated", "completado")
                self.store.upsert_checkpoint(operation_id, "version_file_staged", "completado")
                self.store.upsert_checkpoint(operation_id, "release_commit_created", "completado")

            self._ensure_tag(tag, commit_sha)
            self.store.upsert_checkpoint(operation_id, "tag_created", "completado")

            self._verify(tag, commit_sha, target_file, version, proposal)
            self.store.upsert_checkpoint(operation_id, "verified", "completado")

            self._finalize(proposal, operation_id, version, tag, commit_sha, commit_ids)
            self.store.upsert_checkpoint(operation_id, "finalized", "completado")
            self.store.finish_operation(
                operation_id,
                "completada",
                {"proposal_id": proposal_id, "tag": tag, "commit_sha": commit_sha},
            )
            return ApplyResult(
                proposal_id=proposal_id,
                operation_id=operation_id,
                version=version.format(prefix=""),
                tag=tag,
                commit_sha=commit_sha,
                status="completada",
            )
        except Exception as exc:
            self.store.finish_operation(
                operation_id,
                "fallida",
                {"proposal_id": proposal_id, "error": str(exc)},
            )
            raise

    def _is_recoverable(self, proposal: ProposalRecord) -> bool:
        """Permite continuar una aplicaci?n interrumpida de la misma propuesta."""
        snapshot = proposal.snapshot
        proposed = str(snapshot.get("proposed_version", ""))
        tag_prefix = str(snapshot.get("tag_prefix", "v"))
        tag = f"{tag_prefix}{proposed}" if proposed else ""
        if not tag:
            return False
        message = f"chore(release): {tag}"

        # Tag ya existe para esta versi?n.
        tag_ref = self.repository._git(
            ["rev-parse", "-q", "--verify", f"refs/tags/{tag}"], check=False
        )
        if tag_ref.ok:
            return True

        # Commit de release ya creado.
        head_msg = self.repository._git(["log", "-1", "--pretty=%s"], check=False)
        if head_msg.ok and head_msg.stdout.strip() == message:
            return True
        found = self.repository._git(
            ["log", "--format=%H", "-n", "20", "--grep", message], check=False
        )
        if found.ok and found.stdout.strip():
            return True

        # Archivo de versi?n ya actualizado (interrupci?n antes de commit).
        rel = snapshot.get("version_file")
        if isinstance(rel, str) and rel:
            path = self.repository.path / rel
            if path.exists():
                try:
                    from agente_versionado.versioning.version_source import read_version_source

                    source = read_version_source(path)
                    if source.version.format(prefix="") == proposed:
                        status = self.repository._git(["status", "--porcelain"], check=False)
                        if status.ok:
                            changed = [
                                line[3:].strip()
                                for line in status.stdout.splitlines()
                                if line.strip()
                            ]
                            allowed = {rel}
                            if changed and all(c in allowed for c in changed):
                                return True
                except Exception:
                    return False
        return False

    def _require_applicable(self, proposal_id: int) -> ProposalRecord:
        proposal = self.store.get_proposal(proposal_id)
        if proposal is None:
            raise VersioningError(f"No existe la propuesta #{proposal_id}.")
        if proposal.status != "autorizada":
            raise VersioningError(
                f"La propuesta #{proposal_id} debe estar autorizada antes de aplicarse "
                f"(estado actual: {proposal.status})."
            )
        if proposal.bump not in {level.value for level in BumpLevel}:
            raise VersioningError("La propuesta tiene un bump inv?lido.")
        if proposal.kind == "release" and proposal.bump == BumpLevel.SIN_DETERMINAR.value:
            raise VersioningError("No se puede aplicar una propuesta con bump SIN_DETERMINAR.")
        return proposal

    def _resolve_version_file(self, relative: object) -> Path | None:
        if not isinstance(relative, str) or not relative:
            detected = self.versioning.detect_version_file()
            return detected.path if detected else None
        return self.repository.path / relative

    def _ensure_clean_worktree_for(self, path: Path | None) -> None:
        status = self.repository._git(["status", "--porcelain"], check=False)
        if not status.ok:
            raise VersioningError("No se pudo verificar el estado del repositorio.")
        allowed = set()
        if path is not None:
            try:
                allowed.add(path.relative_to(self.repository.path).as_posix())
            except ValueError:
                allowed.add(str(path))
        for line in status.stdout.splitlines():
            if not line.strip():
                continue
            entry = line[3:] if len(line) > 3 else line.strip()
            # renames: "old -> new"
            candidates = [part.strip() for part in entry.split(" -> ")]
            if not any(candidate in allowed for candidate in candidates):
                raise VersioningError(
                    "El repositorio tiene cambios locales no relacionados con la versión. "
                    "Limpia o confirma el estado antes de aplicar la propuesta."
                )

    def _ensure_version_file(self, path: Path, version: SemVer) -> None:
        if not path.exists():
            raise VersioningError(f"El archivo de versión no existe: {path}")
        content = path.read_text(encoding="utf-8")
        if version.format(prefix="") in content:
            # Puede estar ya actualizado por una ejecución interrumpida.
            # Solo lo aceptamos si el contenido ya refleja exactamente la versión objetivo
            # en formatos soportados.
            try:
                from agente_versionado.versioning.version_source import read_version_source

                source = read_version_source(path)
            except Exception:
                source = None
            if source is not None and source.version == version:
                return
        update_version_file(path, version)

    def _ensure_staged(self, path: Path) -> None:
        rel = path.relative_to(self.repository.path).as_posix()
        # Si ya no hay cambios, puede ser una recuperación después de commit.
        status = self.repository._git(["status", "--porcelain", "--", rel], check=False)
        if not status.ok:
            raise VersioningError(f"No se pudo verificar el estado de {rel}.")
        if not status.stdout.strip():
            return
        result = run_git_mutation(["add", "--", rel], cwd=self.repository.path, check=False)
        if not result.ok:
            raise VersioningError(f"No se pudo preparar el archivo de versión: {result.stderr}")

    def _ensure_release_commit(self, path: Path, tag: str) -> str:
        rel = path.relative_to(self.repository.path).as_posix()
        # Recuperación: si ya existe commit dedicado para este tag/versión.
        head = self.repository._git(["rev-parse", "HEAD"], check=False)
        head_sha = head.stdout.strip() if head.ok else ""
        message = f"chore(release): {tag}"
        if head_sha:
            head_msg = self.repository._git(["log", "-1", "--pretty=%s", head_sha], check=False)
            if head_msg.ok and head_msg.stdout.strip() == message:
                return head_sha

        # Si no hay nada staged para el archivo, pero el archivo ya tiene la versión,
        # puede que el commit ya exista y HEAD avanzó; no adivinamos.
        staged = self.repository._git(["diff", "--cached", "--name-only", "--", rel], check=False)
        if not staged.ok:
            raise VersioningError("No se pudo verificar el índice de Git.")
        if not staged.stdout.strip():
            # Puede ser recuperación donde el archivo quedó modificado pero no staged.
            status = self.repository._git(["status", "--porcelain", "--", rel], check=False)
            if status.ok and status.stdout.strip():
                self._ensure_staged(path)
                staged = self.repository._git(
                    ["diff", "--cached", "--name-only", "--", rel], check=False
                )
            if not staged.ok or not staged.stdout.strip():
                # Último intento de recuperación: buscar commit por mensaje.
                found = self.repository._git(
                    ["log", "--format=%H", "-n", "20", "--grep", message],
                    check=False,
                )
                if found.ok:
                    for line in found.stdout.splitlines():
                        sha = line.strip()
                        if sha:
                            return sha
                raise VersioningError(
                    "No hay cambios del archivo de versión preparados para crear el "
                    "commit de release."
                )

        result = run_git_mutation(
            ["commit", "-m", message, "--", rel], cwd=self.repository.path, check=False
        )
        if not result.ok:
            combined = (result.stderr or "") + "\n" + (result.stdout or "")
            if "nothing to commit" in combined.lower():
                existing = self.repository._git(["rev-parse", "HEAD"], check=False)
                if existing.ok and existing.stdout.strip():
                    return existing.stdout.strip()
            raise VersioningError(
                f"No se pudo crear el commit de versión: {result.stderr or result.stdout}"
            )

        new_head = self.repository._git(["rev-parse", "HEAD"], check=False)
        if not new_head.ok or not new_head.stdout.strip():
            raise VersioningError("El commit de versión se creó pero no se pudo obtener su SHA.")
        return new_head.stdout.strip()

    def _ensure_tag(self, tag: str, commit_sha: str) -> None:
        existing = self.repository._git(
            ["rev-parse", "-q", "--verify", f"refs/tags/{tag}"], check=False
        )
        if existing.ok:
            tag_sha = existing.stdout.strip()
            target = self.repository._git(["rev-list", "-n", "1", tag], check=False)
            target_sha = target.stdout.strip() if target.ok else tag_sha
            if target_sha == commit_sha:
                return
            raise VersioningError(
                f"La etiqueta {tag} ya existe y apunta a otro commit ({target_sha[:7]})."
            )
        result = run_git_mutation(["tag", tag, commit_sha], cwd=self.repository.path, check=False)
        if not result.ok:
            raise VersioningError(f"No se pudo crear la etiqueta {tag}: {result.stderr}")

    def _verify(
        self,
        tag: str,
        commit_sha: str,
        target_file: Path | None,
        version: SemVer,
        proposal: ProposalRecord,
    ) -> None:
        tag_target = self.repository._git(["rev-list", "-n", "1", tag], check=False)
        if not tag_target.ok or tag_target.stdout.strip() != commit_sha:
            raise VersioningError("La etiqueta no apunta al commit de versión esperado.")
        if proposal.kind == "release" and proposal.bump != BumpLevel.SIN_INCREMENTO.value:
            if target_file is None or not target_file.exists():
                raise VersioningError("No se pudo verificar el archivo de versión.")
            from agente_versionado.versioning.version_source import read_version_source

            source = read_version_source(target_file)
            if source.version != version:
                raise VersioningError("El archivo de versión no contiene la versión esperada.")

    def push_release(
        self,
        *,
        remote: str = "origin",
        branch: str | None = None,
        tag: str | None = None,
        push_branch: bool = True,
        push_tag: bool = True,
    ) -> PushResult:
        """Publica la versión en el remoto (solo tras confirmación explícita)."""
        if not push_branch and not push_tag:
            raise VersioningError("No hay nada para publicar: activa rama o etiqueta.")
        target_branch = branch or self.repository.main_branch
        pushed_branch = False
        pushed_tag = False

        if push_branch:
            push_ref = target_branch
            upstream = self.repository._git(
                ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], check=False
            )
            if upstream.ok and upstream.stdout.strip():
                ref = upstream.stdout.strip()  # e.g. origin/master
                if "/" in ref:
                    rem, remote_branch = ref.split("/", 1)
                    if rem == remote:
                        push_ref = f"{target_branch}:{remote_branch}"
            result = run_git_mutation(
                ["push", remote, push_ref], cwd=self.repository.path, check=False
            )
            if not result.ok:
                raise VersioningError(
                    f"No se pudo hacer push de la rama '{target_branch}' a '{remote}': "
                    f"{result.stderr or result.stdout}"
                )
            pushed_branch = True

        if push_tag:
            if not tag:
                raise VersioningError("No se indicó la etiqueta de versión para publicar.")
            result = run_git_mutation(["push", remote, tag], cwd=self.repository.path, check=False)
            if not result.ok:
                raise VersioningError(
                    f"No se pudo hacer push de la etiqueta '{tag}' a '{remote}': "
                    f"{result.stderr or result.stdout}"
                )
            pushed_tag = True

        return PushResult(
            remote=remote,
            branch=target_branch if pushed_branch else None,
            tag=tag if pushed_tag else None,
            pushed_branch=pushed_branch,
            pushed_tag=pushed_tag,
        )

    def _finalize(
        self,
        proposal: ProposalRecord,
        operation_id: int,
        version: SemVer,
        tag: str,
        commit_sha: str,
        commit_ids: list[int],
    ) -> None:
        self.store.record_applied_version(
            version=version.format(prefix=""),
            tag=tag,
            commit_sha=commit_sha,
            proposal_id=proposal.id,
            kind=proposal.kind,
        )
        if commit_ids:
            self.store.mark_commits_published(commit_ids)
        self.store.set_proposal_status(proposal.id, "aplicada")
        # invalidar otras propuestas pendientes/autorizadas
        rows = self.store.list_proposals()
        for other in rows:
            if other.id != proposal.id and other.status in {"pendiente", "autorizada", "pospuesta"}:
                self.store.set_proposal_status(
                    other.id,
                    "invalidada",
                    invalidated_reason=f"Invalidada porque se aplicó la propuesta #{proposal.id}.",
                )
