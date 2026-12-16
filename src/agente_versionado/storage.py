"""Consultas y transacciones sobre la base de datos del agente.

Concentra el SQL para que el escaneo y la interfaz no dependan de detalles del
esquema. Cada operación que modifica datos se ejecuta dentro de una
transacción.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from agente_versionado.db import Database
from agente_versionado.git_repository import CommitInfo, FileChange


@dataclass(frozen=True)
class EventRecord:
    """Evento pendiente de procesar."""

    id: int
    sha: str
    branch: str | None
    source: str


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
