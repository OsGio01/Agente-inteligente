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
        "duplicate_pairs",
        "change_groups",
        "change_group_members",
        "proposal_commits",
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
    assert {
        "commit_events",
        "repo_state",
        "commit_files",
        "integrations",
        "duplicate_pairs",
        "change_groups",
        "change_group_members",
        "proposal_commits",
    } <= _tables(database)


def test_migrates_v2_preserving_data(tmp_path: Path) -> None:
    path = tmp_path / "v2.db"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    connection.executescript(MIGRATIONS[1])
    connection.executescript(MIGRATIONS[2])
    connection.executescript(
        "INSERT INTO schema_version (version) VALUES (1);"
        "INSERT INTO schema_version (version) VALUES (2);"
        "INSERT INTO commits (sha, branch, author, committed_at, message) "
        "VALUES ('abc', 'main', 'Oscar', '2026-01-01', 'feat: algo');"
        "INSERT INTO analyses (commit_id, classification, confidence, justification) "
        "VALUES (1, 'MINOR', 'ALTA', 'justificación previa');"
    )
    connection.commit()
    connection.close()

    database = Database(path)
    assert database.initialize() == SCHEMA_VERSION

    with closing(database.connect()) as connection:
        row = connection.execute(
            "SELECT classification, is_definitive, warnings FROM analyses WHERE commit_id = 1"
        ).fetchone()
        columns = {column["name"] for column in connection.execute("PRAGMA table_info(commits)")}

    assert row["classification"] == "MINOR"
    assert row["is_definitive"] == 1
    assert row["warnings"] == "[]"
    assert "patch_id" in columns


def test_migrates_v3_preserving_data(tmp_path: Path) -> None:
    path = tmp_path / "v3.db"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    connection.executescript(MIGRATIONS[1])
    connection.executescript(MIGRATIONS[2])
    connection.executescript(MIGRATIONS[3])
    connection.executescript(
        "INSERT INTO schema_version (version) VALUES (1);"
        "INSERT INTO schema_version (version) VALUES (2);"
        "INSERT INTO schema_version (version) VALUES (3);"
        "INSERT INTO commits (sha, branch, author, committed_at, message) "
        "VALUES ('abc', 'main', 'Oscar', '2026-01-01', 'feat: algo');"
        "INSERT INTO analyses (commit_id, classification, confidence, justification) "
        "VALUES (1, 'MINOR', 'ALTA', 'justificación previa');"
        "INSERT INTO proposals ("
        "previous_version, proposed_version, bump, confidence, justification"
        ") "
        "VALUES ('0.0.0', '0.1.0', 'MINOR', 'ALTA', 'base');"
    )
    connection.commit()
    connection.close()

    database = Database(path)
    assert database.initialize() == SCHEMA_VERSION

    with closing(database.connect()) as connection:
        columns = {c["name"] for c in connection.execute("PRAGMA table_info(proposals)")}
        op_columns = {c["name"] for c in connection.execute("PRAGMA table_info(operations)")}
        row = connection.execute("SELECT kind, snapshot_json FROM proposals").fetchone()

    assert "kind" in columns
    assert "snapshot_json" in columns
    assert "proposal_id" in op_columns
    assert row["kind"] == "release"
    assert row["snapshot_json"] == "{}"


def test_analysis_is_unique_per_commit(database: Database) -> None:
    with closing(database.connect()) as connection, connection:
        connection.execute(
            "INSERT INTO commits (sha, branch, author, committed_at, message) "
            "VALUES ('abc', 'main', 'Oscar', '2026-01-01', 'feat: algo')"
        )
        connection.execute(
            "INSERT INTO analyses (commit_id, classification, confidence, justification) "
            "VALUES (1, 'MINOR', 'ALTA', 'primero')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO analyses (commit_id, classification, confidence, justification) "
                "VALUES (1, 'PATCH', 'MEDIA', 'duplicado')"
            )


def test_resolve_database_path_defaults_to_repo_git_dir(tmp_path: Path) -> None:
    from agente_versionado.db import resolve_database_path

    git_dir = tmp_path / ".git"
    assert resolve_database_path(":repo:", git_dir=git_dir) == git_dir / "agente" / "agente.db"
    assert (
        resolve_database_path("data/agente.db", git_dir=git_dir) == git_dir / "agente" / "agente.db"
    )
    assert resolve_database_path("custom.db", git_dir=git_dir) == Path("custom.db")


def test_migrate_legacy_database_copies_once(tmp_path: Path) -> None:
    from agente_versionado.db import migrate_legacy_database

    legacy = tmp_path / "data" / "agente.db"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"legacy")
    target = tmp_path / ".git" / "agente" / "agente.db"

    migrated = migrate_legacy_database(target, cwd=tmp_path)
    assert migrated == legacy
    assert target.read_bytes() == b"legacy"

    # no sobrescribe
    target.write_bytes(b"nuevo")
    assert migrate_legacy_database(target, cwd=tmp_path) is None
    assert target.read_bytes() == b"nuevo"


def test_rejects_newer_schema(tmp_path: Path) -> None:
    database = Database(tmp_path / "futuro.db")
    database.initialize()

    with closing(database.connect()) as connection, connection:
        connection.execute("INSERT INTO schema_version (version) VALUES (99)")

    with pytest.raises(DatabaseError, match="solo soporta"):
        database.initialize()
