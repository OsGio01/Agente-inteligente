"""Pruebas de la persistencia SQLite."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from agente_versionado.db import SCHEMA_VERSION, Database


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
