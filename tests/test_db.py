"""Pruebas de la persistencia SQLite."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from agente_versionado.db import (
    MIGRATIONS,
    SCHEMA_VERSION,
    Database,
    DatabaseError,
)


@pytest.fixture
def database(tmp_path: Path) -> Database:
    db = Database(tmp_path / "agente.db")
    db.initialize()
    return db


def test_initialize_creates_schema(database: Database) -> None:
    with closing(database.connect()) as connection:
        tables = {
            row["name"]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }

    assert {
        "schema_version",
        "commits",
        "analyses",
        "proposals",
        "applied_versions",
        "operations",
        "checkpoints",
        "commit_events",
        "repo_state",
        "commit_files",
        "integrations",
    } <= tables


def test_initialize_is_idempotent(database: Database) -> None:
    assert database.initialize() == SCHEMA_VERSION

    with closing(database.connect()) as connection:
        registered = connection.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0]

    assert registered == SCHEMA_VERSION


def test_foreign_keys_are_enforced(database: Database) -> None:
    with closing(database.connect()) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO analyses (commit_id, classification, confidence, justification)
                VALUES (99, 'PATCH', 'ALTA', 'commit inexistente')
                """
            )


def test_commit_state_constraint(database: Database) -> None:
    with closing(database.connect()) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO commits (sha, branch, author, committed_at, message, state)
                VALUES ('abc123', 'main', 'Oscar', '2026-01-01', 'mensaje', 'estado-invalido')
                """
            )


def test_valid_commit_and_analysis_are_stored(database: Database) -> None:
    with closing(database.connect()) as connection, connection:
        cursor = connection.execute(
            """
            INSERT INTO commits (sha, branch, author, committed_at, message)
            VALUES ('abc123', 'main', 'Oscar', '2026-01-01', 'feat: nueva función')
            """
        )
        connection.execute(
            """
            INSERT INTO analyses (commit_id, classification, confidence, justification)
            VALUES (?, 'MINOR', 'ALTA', 'Se agrega una función pública')
            """,
            (cursor.lastrowid,),
        )

        result = connection.execute(
            """
            SELECT commits.sha, analyses.classification
            FROM analyses JOIN commits ON commits.id = analyses.commit_id
            """
        ).fetchone()

    assert result["sha"] == "abc123"
    assert result["classification"] == "MINOR"


def _tables(database: Database) -> set[str]:
    with closing(database.connect()) as connection:
        return {
            row["name"]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }


def test_migrates_from_v1(tmp_path: Path) -> None:
    path = tmp_path / "v1.db"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    connection.executescript(MIGRATIONS[1])
    connection.execute("INSERT INTO schema_version (version) VALUES (1)")
    connection.commit()
    connection.close()

    database = Database(path)
    assert database.initialize() == SCHEMA_VERSION

    with closing(database.connect()) as connection:
        version = connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]

    assert version == SCHEMA_VERSION
    assert {"commit_events", "repo_state", "commit_files", "integrations"} <= _tables(database)


def test_rejects_newer_schema(tmp_path: Path) -> None:
    database = Database(tmp_path / "futuro.db")
    database.initialize()

    with closing(database.connect()) as connection, connection:
        connection.execute("INSERT INTO schema_version (version) VALUES (99)")

    with pytest.raises(DatabaseError, match="solo soporta"):
        database.initialize()
