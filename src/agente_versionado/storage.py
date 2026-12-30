"""Consultas y transacciones sobre la base de datos del agente.

Concentra el SQL para que el escaneo y la interfaz no dependan de detalles del
esquema. Cada operación que modifica datos se ejecuta dentro de una
transacción.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from agente_versionado.analyzer.models import AnalysisResult
from agente_versionado.db import Database
from agente_versionado.git_repository import CommitInfo, FileChange


@dataclass(frozen=True)
class EventRecord:
    """Evento pendiente de procesar."""

    id: int
    sha: str
    branch: str | None
    source: str


@dataclass(frozen=True)
class CommitRecord:
    """Commit registrado que aún no tiene análisis."""

    id: int
    sha: str
    branch: str
    committed_at: str
    patch_id: str | None


@dataclass(frozen=True)
class PendingAnalysisRecord:
    """Commit analizado e integrado en la rama principal."""

    id: int
    sha: str
    classification: str
    confidence: str


@dataclass(frozen=True)
class PendingCommitRecord:
    """Commit pendiente de inclusión en una versión oficial."""

    id: int
    sha: str
    message: str
    committed_at: str
    classification: str
    confidence: str
    justification: str
    evidence: list[dict[str, object]]
    warnings: list[str]
    is_definitive: bool


@dataclass(frozen=True)
class ProposalRecord:
    """Propuesta de versión almacenada."""

    id: int
    kind: str
    previous_version: str
    proposed_version: str
    bump: str
    confidence: str
    justification: str
    status: str
    version_file: str | None
    snapshot: dict[str, object]
    warnings: list[str]
    files: list[str]
    created_at: str
    decided_at: str | None
    decision_note: str | None
    invalidated_reason: str | None
    commit_shas: list[str]


class AgentStore:
    """Acceso transaccional a la base de datos local."""

    def __init__(self, database: Database) -> None:
        self.connection = database.connect()

    def __enter__(self) -> AgentStore:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.connection.close()

    # Commits -----------------------------------------------------------------

    def commit_exists(self, sha: str) -> bool:
        row = self.connection.execute("SELECT 1 FROM commits WHERE sha = ?", (sha,)).fetchone()
        return row is not None

    def all_commit_shas(self) -> list[str]:
        rows = self.connection.execute("SELECT sha FROM commits ORDER BY id").fetchall()
        return [row["sha"] for row in rows]

    def count_commits(self) -> int:
        return int(self.connection.execute("SELECT COUNT(*) FROM commits").fetchone()[0])

    def commits_without_analysis(self) -> list[CommitRecord]:
        rows = self.connection.execute(
            """
            SELECT c.id, c.sha, c.branch, c.committed_at, c.patch_id
            FROM commits c
            LEFT JOIN analyses a ON a.commit_id = c.id
            WHERE a.id IS NULL AND c.state != 'descartado'
            ORDER BY c.id
            """
        ).fetchall()
        return [
            CommitRecord(
                id=row["id"],
                sha=row["sha"],
                branch=row["branch"],
                committed_at=row["committed_at"],
                patch_id=row["patch_id"],
            )
            for row in rows
        ]

    def review_commits(self, *, pending_only: bool = False) -> list[dict[str, object]]:
        """Lista commits con su análisis para revisión."""
        where = "WHERE c.state != 'publicado'" if pending_only else ""
        rows = self.connection.execute(
            f"""
            SELECT c.id, c.sha, c.branch, c.committed_at, c.message, c.state,
                   a.classification, a.confidence, a.justification, a.warnings,
                   a.is_definitive,
                   (SELECT COUNT(*) FROM commit_files cf WHERE cf.commit_id = c.id) AS files_count
            FROM commits c
            LEFT JOIN analyses a ON a.commit_id = c.id
            {where}
            ORDER BY c.id
            """
        ).fetchall()
        result: list[dict[str, object]] = []
        for row in rows:
            item = dict(row)
            item["warnings"] = json.loads(item["warnings"]) if item["warnings"] else []
            item["is_definitive"] = (
                bool(item["is_definitive"]) if item["is_definitive"] is not None else None
            )
            result.append(item)
        return result

    def review_summary(
        self, main_branch: str, *, published_after_shas: set[str] | None = None
    ) -> dict[str, int]:
        """Resumen de estado para revisión."""
        total = self.count_commits()
        analyzed = self.analysis_count()
        pending = len(self.pending_version_commits(main_branch, published_after_shas))
        published = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM commits WHERE state = 'publicado'"
            ).fetchone()[0]
        )
        proposals_pending = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM proposals WHERE status = 'pendiente'"
            ).fetchone()[0]
        )
        proposals_authorized = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM proposals WHERE status = 'autorizada'"
            ).fetchone()[0]
        )
        return {
            "total_commits": total,
            "analyzed": analyzed,
            "pending_version": pending,
            "published": published,
            "proposals_pending": proposals_pending,
            "proposals_authorized": proposals_authorized,
        }

    def commit_files(self, commit_id: int) -> list[FileChange]:
        rows = self.connection.execute(
            """
            SELECT path, old_path, status, additions, deletions, is_binary
            FROM commit_files
            WHERE commit_id = ?
            ORDER BY id
            """,
            (commit_id,),
        ).fetchall()
        return [
            FileChange(
                path=row["path"],
                old_path=row["old_path"],
                status=row["status"],
                additions=row["additions"],
                deletions=row["deletions"],
                is_binary=bool(row["is_binary"]),
            )
            for row in rows
        ]

    def set_patch_id(self, commit_id: int, patch_id: str) -> None:
        with self.connection:
            self.connection.execute(
                "UPDATE commits SET patch_id = ? WHERE id = ?", (patch_id, commit_id)
            )

    def commits_with_patch_id(self) -> list[tuple[str, str]]:
        rows = self.connection.execute(
            """
            SELECT sha, patch_id FROM commits
            WHERE patch_id IS NOT NULL
            ORDER BY committed_at, id
            """
        ).fetchall()
        return [(row["sha"], row["patch_id"]) for row in rows]

    # Análisis -----------------------------------------------------------------

    def save_analysis(self, commit_id: int, result: AnalysisResult) -> bool:
        """Guarda el análisis de un commit y lo marca como analizado.

        Returns:
            ``True`` si el análisis era nuevo.
        """
        evidence = json.dumps([item.to_dict() for item in result.evidence], ensure_ascii=False)
        warnings = json.dumps(list(result.warnings), ensure_ascii=False)
        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT OR IGNORE INTO analyses
                    (commit_id, classification, confidence, justification, evidence,
                     is_definitive, proposed_classification, warnings)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    commit_id,
                    result.classification.value,
                    result.confidence.value,
                    result.justification,
                    evidence,
                    int(result.is_definitive),
                    result.proposed_classification.value,
                    warnings,
                ),
            )
            if cursor.rowcount == 0:
                return False
            self.connection.execute(
                "UPDATE commits SET state = 'analizado' WHERE id = ?", (commit_id,)
            )
        return True

    def analysis_count(self) -> int:
        return int(self.connection.execute("SELECT COUNT(*) FROM analyses").fetchone()[0])

    def analysis_for_sha(self, sha: str) -> dict[str, object] | None:
        row = self.connection.execute(
            """
            SELECT a.* FROM analyses a
            JOIN commits c ON c.id = a.commit_id
            WHERE c.sha = ?
            """,
            (sha,),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["evidence"] = json.loads(result["evidence"])
        result["warnings"] = json.loads(result["warnings"])
        result["is_definitive"] = bool(result["is_definitive"])
        return result

    def pending_analyzed_commits(self, main_branch: str) -> list[PendingAnalysisRecord]:
        rows = self.connection.execute(
            """
            SELECT c.id, c.sha, a.classification, a.confidence
            FROM commits c
            JOIN analyses a ON a.commit_id = c.id
            JOIN integrations i ON i.commit_sha = c.sha
                AND i.main_branch = ? AND i.integrated = 1
            ORDER BY c.id
            """,
            (main_branch,),
        ).fetchall()
        return [
            PendingAnalysisRecord(
                id=row["id"],
                sha=row["sha"],
                classification=row["classification"],
                confidence=row["confidence"],
            )
            for row in rows
        ]

    # Duplicados y grupos ------------------------------------------------------

    def replace_duplicate_pairs(self, pairs: Sequence[tuple[str, str, str]]) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM duplicate_pairs")
            self.connection.executemany(
                """
                INSERT OR IGNORE INTO duplicate_pairs (original_sha, duplicate_sha, method)
                VALUES (?, ?, ?)
                """,
                pairs,
            )

    def duplicate_pairs(self) -> list[tuple[str, str, str]]:
        rows = self.connection.execute(
            """
            SELECT original_sha, duplicate_sha, method
            FROM duplicate_pairs
            ORDER BY id
            """
        ).fetchall()
        return [(row["original_sha"], row["duplicate_sha"], row["method"]) for row in rows]

    def replace_change_groups(self, groups: Sequence[tuple[str, str, str, Sequence[int]]]) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM change_groups")
            for classification, confidence, rationale, commit_ids in groups:
                cursor = self.connection.execute(
                    """
                    INSERT INTO change_groups (classification, confidence, rationale)
                    VALUES (?, ?, ?)
                    """,
                    (classification, confidence, rationale),
                )
                self.connection.executemany(
                    "INSERT INTO change_group_members (group_id, commit_id) VALUES (?, ?)",
                    [(cursor.lastrowid, commit_id) for commit_id in commit_ids],
                )

    def change_groups(self) -> list[tuple[str, str, str, list[int]]]:
        groups = self.connection.execute(
            "SELECT id, classification, confidence, rationale FROM change_groups ORDER BY id"
        ).fetchall()
        result: list[tuple[str, str, str, list[int]]] = []
        for group in groups:
            members = self.connection.execute(
                "SELECT commit_id FROM change_group_members WHERE group_id = ? ORDER BY commit_id",
                (group["id"],),
            ).fetchall()
            result.append(
                (
                    group["classification"],
                    group["confidence"],
                    group["rationale"],
                    [member["commit_id"] for member in members],
                )
            )
        return result

    def record_commit(
        self, event_id: int, commit: CommitInfo, files: Sequence[FileChange], branch: str
    ) -> bool:
        """Guarda el commit y sus archivos, y marca el evento como procesado.

        Returns:
            ``True`` si el commit era nuevo.
        """
        created = False
        with self.connection:
            row = self.connection.execute(
                "SELECT id FROM commits WHERE sha = ?", (commit.sha,)
            ).fetchone()
            if row is None:
                cursor = self.connection.execute(
                    """
                    INSERT INTO commits
                        (sha, branch, author, committed_at, message, state)
                    VALUES (?, ?, ?, ?, ?, 'detectado')
                    """,
                    (
                        commit.sha,
                        branch,
                        commit.author,
                        commit.committed_at,
                        commit.message,
                    ),
                )
                commit_id = cursor.lastrowid
                self.connection.executemany(
                    """
                    INSERT INTO commit_files
                        (commit_id, path, old_path, status, additions, deletions, is_binary)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            commit_id,
                            change.path,
                            change.old_path,
                            change.status,
                            change.additions,
                            change.deletions,
                            int(change.is_binary),
                        )
                        for change in files
                    ],
                )
                created = True
            self.connection.execute(
                """
                UPDATE commit_events
                SET status = 'procesado', processed_at = datetime('now')
                WHERE id = ?
                """,
                (event_id,),
            )
        return created

    # Eventos -----------------------------------------------------------------

    def has_event(self, sha: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM commit_events WHERE sha = ?", (sha,)
        ).fetchone()
        return row is not None

    def enqueue_event(self, sha: str, branch: str | None, source: str) -> bool:
        """Encola un evento si ese SHA no estaba registrado."""
        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT OR IGNORE INTO commit_events (sha, branch, source)
                VALUES (?, ?, ?)
                """,
                (sha, branch, source),
            )
        return cursor.rowcount == 1

    def enqueue_events(self, shas: Iterable[str], branch: str | None, source: str) -> int:
        """Encola varios SHA y devuelve cuántos eran nuevos."""
        values = [(sha, branch, source) for sha in shas]
        if not values:
            return 0
        before = self.connection.total_changes
        with self.connection:
            self.connection.executemany(
                """
                INSERT OR IGNORE INTO commit_events (sha, branch, source)
                VALUES (?, ?, ?)
                """,
                values,
            )
        return self.connection.total_changes - before

    def pending_event_count(self) -> int:
        return int(
            self.connection.execute(
                "SELECT COUNT(*) FROM commit_events WHERE status = 'pendiente'"
            ).fetchone()[0]
        )

    def pending_events(self) -> list[EventRecord]:
        rows = self.connection.execute(
            """
            SELECT id, sha, branch, source
            FROM commit_events
            WHERE status = 'pendiente'
            ORDER BY id
            """
        ).fetchall()
        return [
            EventRecord(
                id=row["id"],
                sha=row["sha"],
                branch=row["branch"],
                source=row["source"],
            )
            for row in rows
        ]

    def mark_event_error(self, event_id: int, message: str) -> None:
        with self.connection:
            self.connection.execute(
                """
                UPDATE commit_events
                SET status = 'error', error = ?, processed_at = datetime('now')
                WHERE id = ?
                """,
                (message[:2000], event_id),
            )

    def reset_error_events(self) -> int:
        with self.connection:
            cursor = self.connection.execute(
                """
                UPDATE commit_events
                SET status = 'pendiente', error = NULL, processed_at = NULL
                WHERE status = 'error'
                """
            )
        return cursor.rowcount

    # Avance por rama ----------------------------------------------------------

    def get_marker(self, repo_path: str, branch: str) -> str | None:
        row = self.connection.execute(
            """
            SELECT last_commit_sha FROM repo_state
            WHERE repo_path = ? AND branch = ?
            """,
            (repo_path, branch),
        ).fetchone()
        return row["last_commit_sha"] if row else None

    def set_marker(self, repo_path: str, branch: str, sha: str) -> None:
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO repo_state (repo_path, branch, last_commit_sha, updated_at)
                VALUES (?, ?, ?, datetime('now'))
                ON CONFLICT(repo_path, branch) DO UPDATE SET
                    last_commit_sha = excluded.last_commit_sha,
                    updated_at = datetime('now')
                """,
                (repo_path, branch, sha),
            )

    # Integraciones ------------------------------------------------------------

    def integration_status(self, main_branch: str) -> dict[str, int]:
        rows = self.connection.execute(
            "SELECT commit_sha, integrated FROM integrations WHERE main_branch = ?",
            (main_branch,),
        ).fetchall()
        return {row["commit_sha"]: row["integrated"] for row in rows}

    def upsert_integrations(self, main_branch: str, values: Iterable[tuple[str, int]]) -> None:
        items = [(sha, main_branch, integrated) for sha, integrated in values]
        if not items:
            return
        with self.connection:
            self.connection.executemany(
                """
                INSERT INTO integrations (commit_sha, main_branch, integrated)
                VALUES (?, ?, ?)
                ON CONFLICT(commit_sha, main_branch) DO UPDATE SET
                    integrated = excluded.integrated,
                    detected_at = datetime('now')
                WHERE integrations.integrated != excluded.integrated
                """,
                items,
            )

    # Versionado ---------------------------------------------------------------

    def pending_version_commits(
        self, main_branch: str, published_after_shas: set[str] | None = None
    ) -> list[PendingCommitRecord]:
        """Commits analizados e integrados en main que aún no están publicados.

        Args:
            main_branch: Rama principal configurada.
            published_after_shas: SHAs ya cubiertos por la última versión oficial.
                Si se indica, se excluyen.
        """
        excluded = published_after_shas or set()
        rows = self.connection.execute(
            """
            SELECT c.id, c.sha, c.message, c.committed_at,
                   a.classification, a.confidence, a.justification, a.evidence,
                   a.warnings, a.is_definitive
            FROM commits c
            JOIN analyses a ON a.commit_id = c.id
            JOIN integrations i ON i.commit_sha = c.sha
                AND i.main_branch = ? AND i.integrated = 1
            WHERE c.state IN ('analizado', 'pendiente')
            ORDER BY c.id
            """,
            (main_branch,),
        ).fetchall()
        records: list[PendingCommitRecord] = []
        for row in rows:
            if row["sha"] in excluded:
                continue
            records.append(
                PendingCommitRecord(
                    id=row["id"],
                    sha=row["sha"],
                    message=row["message"],
                    committed_at=row["committed_at"],
                    classification=row["classification"],
                    confidence=row["confidence"],
                    justification=row["justification"],
                    evidence=json.loads(row["evidence"]),
                    warnings=json.loads(row["warnings"]),
                    is_definitive=bool(row["is_definitive"]),
                )
            )
        return records

    def mark_commits_state(self, commit_ids: Sequence[int], state: str) -> None:
        if not commit_ids:
            return
        with self.connection:
            self.connection.executemany(
                "UPDATE commits SET state = ? WHERE id = ?",
                [(state, commit_id) for commit_id in commit_ids],
            )

    def latest_applied_version(self) -> dict[str, object] | None:
        row = self.connection.execute(
            """
            SELECT version, tag, commit_sha, proposal_id, kind, applied_at
            FROM applied_versions
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        return dict(row) if row is not None else None

    def list_proposals(self) -> list[ProposalRecord]:
        rows = self.connection.execute(
            """
            SELECT id, kind, previous_version, proposed_version, bump, confidence,
                   justification, status, version_file, snapshot_json, warnings_json,
                   files_json, created_at, decided_at, decision_note, invalidated_reason
            FROM proposals
            ORDER BY id DESC
            """
        ).fetchall()
        return [self._proposal_from_row(row) for row in rows]

    def get_proposal(self, proposal_id: int) -> ProposalRecord | None:
        row = self.connection.execute(
            """
            SELECT id, kind, previous_version, proposed_version, bump, confidence,
                   justification, status, version_file, snapshot_json, warnings_json,
                   files_json, created_at, decided_at, decision_note, invalidated_reason
            FROM proposals
            WHERE id = ?
            """,
            (proposal_id,),
        ).fetchone()
        return self._proposal_from_row(row) if row is not None else None

    def create_proposal(
        self,
        *,
        kind: str,
        previous_version: str,
        proposed_version: str,
        bump: str,
        confidence: str,
        justification: str,
        version_file: str | None,
        snapshot: dict[str, object],
        warnings: Sequence[str],
        files: Sequence[str],
        commit_ids: Sequence[int],
    ) -> int:
        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT INTO proposals
                    (kind, previous_version, proposed_version, bump, confidence,
                     justification, status, version_file, snapshot_json, warnings_json, files_json)
                VALUES (?, ?, ?, ?, ?, ?, 'pendiente', ?, ?, ?, ?)
                """,
                (
                    kind,
                    previous_version,
                    proposed_version,
                    bump,
                    confidence,
                    justification,
                    version_file,
                    json.dumps(snapshot, ensure_ascii=False),
                    json.dumps(list(warnings), ensure_ascii=False),
                    json.dumps(list(files), ensure_ascii=False),
                ),
            )
            proposal_id = int(cursor.lastrowid)
            self.connection.executemany(
                """
                INSERT INTO proposal_commits (proposal_id, commit_id, position)
                VALUES (?, ?, ?)
                """,
                [(proposal_id, commit_id, index) for index, commit_id in enumerate(commit_ids)],
            )
            if commit_ids:
                self.connection.executemany(
                    "UPDATE commits SET state = 'pendiente' WHERE id = ? AND state = 'analizado'",
                    [(commit_id,) for commit_id in commit_ids],
                )
        return proposal_id

    def set_proposal_status(
        self,
        proposal_id: int,
        status: str,
        *,
        decision_note: str | None = None,
        invalidated_reason: str | None = None,
    ) -> None:
        with self.connection:
            self.connection.execute(
                """
                UPDATE proposals
                SET status = ?,
                    decided_at = CASE
                        WHEN ? IN ('autorizada', 'rechazada', 'pospuesta') THEN datetime('now')
                        ELSE decided_at
                    END,
                    decision_note = COALESCE(?, decision_note),
                    invalidated_reason = COALESCE(?, invalidated_reason)
                WHERE id = ?
                """,
                (status, status, decision_note, invalidated_reason, proposal_id),
            )

    def invalidate_pending_proposals(self, reason: str) -> int:
        with self.connection:
            cursor = self.connection.execute(
                """
                UPDATE proposals
                SET status = 'invalidada', invalidated_reason = ?
                WHERE status IN ('pendiente', 'autorizada', 'pospuesta')
                """,
                (reason,),
            )
        return cursor.rowcount

    def create_operation(
        self, kind: str, proposal_id: int | None, details: dict[str, object]
    ) -> int:
        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT INTO operations (kind, status, proposal_id, details)
                VALUES (?, 'en_curso', ?, ?)
                """,
                (kind, proposal_id, json.dumps(details, ensure_ascii=False)),
            )
        return int(cursor.lastrowid)

    def finish_operation(self, operation_id: int, status: str, details: dict[str, object]) -> None:
        with self.connection:
            self.connection.execute(
                """
                UPDATE operations
                SET status = ?, details = ?, finished_at = datetime('now')
                WHERE id = ?
                """,
                (status, json.dumps(details, ensure_ascii=False), operation_id),
            )

    def upsert_checkpoint(self, operation_id: int, step: str, status: str) -> None:
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO checkpoints (operation_id, step, status)
                VALUES (?, ?, ?)
                ON CONFLICT(operation_id, step) DO UPDATE SET
                    status = excluded.status,
                    created_at = datetime('now')
                """,
                (operation_id, step, status),
            )

    def checkpoints(self, operation_id: int) -> dict[str, str]:
        rows = self.connection.execute(
            "SELECT step, status FROM checkpoints WHERE operation_id = ? ORDER BY id",
            (operation_id,),
        ).fetchall()
        return {row["step"]: row["status"] for row in rows}

    def record_applied_version(
        self,
        *,
        version: str,
        tag: str,
        commit_sha: str,
        proposal_id: int | None,
        kind: str,
    ) -> None:
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO applied_versions (version, tag, commit_sha, proposal_id, kind)
                VALUES (?, ?, ?, ?, ?)
                """,
                (version, tag, commit_sha, proposal_id, kind),
            )

    def mark_commits_published(self, commit_ids: Sequence[int]) -> None:
        self.mark_commits_state(commit_ids, "publicado")

    def operations(self, limit: int = 50) -> list[dict[str, object]]:
        rows = self.connection.execute(
            """
            SELECT id, kind, status, proposal_id, details, started_at, finished_at
            FROM operations
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item["details"])
            result.append(item)
        return result

    def proposal_commit_ids(self, proposal_id: int) -> list[int]:
        rows = self.connection.execute(
            """
            SELECT commit_id FROM proposal_commits
            WHERE proposal_id = ?
            ORDER BY position
            """,
            (proposal_id,),
        ).fetchall()
        return [int(row["commit_id"]) for row in rows]

    def _proposal_from_row(self, row) -> ProposalRecord:
        proposal_id = int(row["id"])
        commit_rows = self.connection.execute(
            """
            SELECT c.sha
            FROM proposal_commits pc
            JOIN commits c ON c.id = pc.commit_id
            WHERE pc.proposal_id = ?
            ORDER BY pc.position
            """,
            (proposal_id,),
        ).fetchall()
        return ProposalRecord(
            id=proposal_id,
            kind=row["kind"],
            previous_version=row["previous_version"],
            proposed_version=row["proposed_version"],
            bump=row["bump"],
            confidence=row["confidence"],
            justification=row["justification"],
            status=row["status"],
            version_file=row["version_file"],
            snapshot=json.loads(row["snapshot_json"]),
            warnings=json.loads(row["warnings_json"]),
            files=json.loads(row["files_json"]),
            created_at=row["created_at"],
            decided_at=row["decided_at"],
            decision_note=row["decision_note"],
            invalidated_reason=row["invalidated_reason"],
            commit_shas=[r["sha"] for r in commit_rows],
        )
