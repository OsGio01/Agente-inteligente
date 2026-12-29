"""Persistencia local en SQLite.

Centraliza la conexión, el esquema y las migraciones incrementales de la base
de datos del agente. Cada migración se aplica una sola vez y queda registrada
en la tabla ``schema_version``.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

SCHEMA_VERSION = 4
LEGACY_DEFAULT_DB_PATH = Path("data/agente.db")
REPO_DB_SENTINEL = ":repo:"


class DatabaseError(Exception):
    """Error al abrir, migrar o consultar la base de datos."""


_MIGRATION_1 = """
CREATE TABLE commits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha TEXT NOT NULL UNIQUE,
    branch TEXT NOT NULL,
    author TEXT NOT NULL,
    committed_at TEXT NOT NULL,
    message TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'detectado'
        CHECK (state IN ('detectado', 'analizado', 'pendiente', 'publicado', 'descartado')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    commit_id INTEGER NOT NULL REFERENCES commits(id) ON DELETE CASCADE,
    classification TEXT NOT NULL
        CHECK (classification IN ('MAJOR', 'MINOR', 'PATCH', 'SIN_INCREMENTO', 'SIN_DETERMINAR')),
    confidence TEXT NOT NULL CHECK (confidence IN ('ALTA', 'MEDIA', 'BAJA')),
    justification TEXT NOT NULL,
    evidence TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    previous_version TEXT NOT NULL,
    proposed_version TEXT NOT NULL,
    bump TEXT NOT NULL CHECK (bump IN ('MAJOR', 'MINOR', 'PATCH', 'SIN_INCREMENTO')),
    confidence TEXT NOT NULL CHECK (confidence IN ('ALTA', 'MEDIA', 'BAJA')),
    justification TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pendiente'
        CHECK (status IN (
            'pendiente', 'autorizada', 'rechazada', 'pospuesta', 'aplicada', 'invalidada'
        )),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE applied_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version TEXT NOT NULL,
    tag TEXT NOT NULL UNIQUE,
    commit_sha TEXT NOT NULL,
    proposal_id INTEGER REFERENCES proposals(id),
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE operations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('en_curso', 'completada', 'fallida', 'interrumpida')),
    details TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT
);

CREATE TABLE checkpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id INTEGER NOT NULL REFERENCES operations(id) ON DELETE CASCADE,
    step TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pendiente', 'completado', 'fallido')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX idx_commits_branch ON commits(branch);
CREATE INDEX idx_analyses_commit ON analyses(commit_id);
CREATE INDEX idx_proposals_status ON proposals(status);
CREATE INDEX idx_checkpoints_operation ON checkpoints(operation_id);
"""

_MIGRATION_2 = """
CREATE TABLE commit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha TEXT NOT NULL UNIQUE,
    branch TEXT,
    source TEXT NOT NULL CHECK (source IN ('hook', 'reconciliacion', 'manual')),
    status TEXT NOT NULL DEFAULT 'pendiente'
        CHECK (status IN ('pendiente', 'procesado', 'error')),
    error TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    processed_at TEXT
);

CREATE INDEX idx_commit_events_status ON commit_events(status);

CREATE TABLE repo_state (
    repo_path TEXT NOT NULL,
    branch TEXT NOT NULL,
    last_commit_sha TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (repo_path, branch)
);

CREATE TABLE commit_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    commit_id INTEGER NOT NULL REFERENCES commits(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    old_path TEXT,
    status TEXT NOT NULL,
    additions INTEGER NOT NULL DEFAULT 0,
    deletions INTEGER NOT NULL DEFAULT 0,
    is_binary INTEGER NOT NULL DEFAULT 0 CHECK (is_binary IN (0, 1)),
    UNIQUE (commit_id, path, old_path)
);

CREATE INDEX idx_commit_files_commit ON commit_files(commit_id);

CREATE TABLE integrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    commit_sha TEXT NOT NULL,
    main_branch TEXT NOT NULL,
    integrated INTEGER NOT NULL CHECK (integrated IN (0, 1)),
    detected_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (commit_sha, main_branch)
);

CREATE INDEX idx_integrations_main ON integrations(main_branch, integrated);
"""

_MIGRATION_3 = """
ALTER TABLE commits ADD COLUMN patch_id TEXT;
CREATE INDEX idx_commits_patch_id ON commits(patch_id);

ALTER TABLE analyses ADD COLUMN is_definitive INTEGER NOT NULL DEFAULT 1
    CHECK (is_definitive IN (0, 1));
ALTER TABLE analyses ADD COLUMN proposed_classification TEXT;
ALTER TABLE analyses ADD COLUMN warnings TEXT NOT NULL DEFAULT '[]';

CREATE UNIQUE INDEX idx_analyses_commit_unique ON analyses(commit_id);

CREATE TABLE duplicate_pairs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_sha TEXT NOT NULL,
    duplicate_sha TEXT NOT NULL,
    method TEXT NOT NULL CHECK (method IN ('hash', 'patch_id')),
    detected_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (original_sha, duplicate_sha, method)
);

CREATE TABLE change_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    classification TEXT NOT NULL
        CHECK (classification IN ('MAJOR', 'MINOR', 'PATCH', 'SIN_INCREMENTO')),
    confidence TEXT NOT NULL CHECK (confidence IN ('ALTA', 'MEDIA', 'BAJA')),
    rationale TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE change_group_members (
    group_id INTEGER NOT NULL REFERENCES change_groups(id) ON DELETE CASCADE,
    commit_id INTEGER NOT NULL REFERENCES commits(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, commit_id)
);
"""

_MIGRATION_4 = """
ALTER TABLE proposals ADD COLUMN kind TEXT NOT NULL DEFAULT 'release'
    CHECK (kind IN ('release', 'baseline'));
ALTER TABLE proposals ADD COLUMN version_file TEXT;
ALTER TABLE proposals ADD COLUMN snapshot_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE proposals ADD COLUMN warnings_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE proposals ADD COLUMN files_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE proposals ADD COLUMN decided_at TEXT;
ALTER TABLE proposals ADD COLUMN decision_note TEXT;
ALTER TABLE proposals ADD COLUMN invalidated_reason TEXT;

CREATE TABLE proposal_commits (
    proposal_id INTEGER NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
    commit_id INTEGER NOT NULL REFERENCES commits(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    PRIMARY KEY (proposal_id, commit_id)
);

CREATE INDEX idx_proposal_commits_commit ON proposal_commits(commit_id);

ALTER TABLE operations ADD COLUMN proposal_id INTEGER REFERENCES proposals(id);

ALTER TABLE applied_versions ADD COLUMN kind TEXT NOT NULL DEFAULT 'release'
    CHECK (kind IN ('release', 'baseline'));

CREATE UNIQUE INDEX idx_checkpoints_operation_step ON checkpoints(operation_id, step);
"""

MIGRATIONS: dict[int, str] = {
    1: _MIGRATION_1,
    2: _MIGRATION_2,
    3: _MIGRATION_3,
    4: _MIGRATION_4,
}


def resolve_database_path(configured: Path | str, *, git_dir: Path | None = None) -> Path:
    """Resuelve la ruta de la BD.

    - ``:repo:`` (o valor por defecto): usa ``<git_dir>/agente/agente.db``.
    - ``data/agente.db`` (legado): si hay repo, usa la BD del repo; si no, conserva legado.
    - cualquier otra ruta: se respeta (relativa al CWD o absoluta).
    """
    path = Path(configured)
    raw = path.as_posix()
    if raw in {REPO_DB_SENTINEL, LEGACY_DEFAULT_DB_PATH.as_posix()}:
        if git_dir is None:
            return LEGACY_DEFAULT_DB_PATH
        return git_dir / "agente" / "agente.db"
    return path


def migrate_legacy_database(target: Path, *, cwd: Path | None = None) -> Path | None:
    """Copia la BD legada ``data/agente.db`` al destino nuevo si aplica."""
    base = cwd or Path.cwd()
    legacy = base / LEGACY_DEFAULT_DB_PATH
    if target == legacy or not legacy.exists() or target.exists():
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    import shutil

    shutil.copy2(legacy, target)
    return legacy


class Database:
    """Acceso a la base de datos SQLite del agente."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def connect(self) -> sqlite3.Connection:
        """Abre una conexión con las restricciones del agente activadas."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def initialize(self) -> int:
        """Crea o actualiza el esquema y devuelve la versión aplicada."""
        try:
            with closing(self.connect()) as connection, connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)"
                )
                row = connection.execute("SELECT MAX(version) FROM schema_version").fetchone()
                current = row[0] or 0
                if current > SCHEMA_VERSION:
                    raise DatabaseError(
                        f"La base de datos usa la versión {current}, pero la aplicación "
                        f"solo soporta hasta la {SCHEMA_VERSION}"
                    )
                for version in range(current + 1, SCHEMA_VERSION + 1):
                    connection.executescript(MIGRATIONS[version])
                    connection.execute(
                        "INSERT INTO schema_version (version) VALUES (?)", (version,)
                    )
        except sqlite3.Error as exc:
            raise DatabaseError(f"No se pudo inicializar la base de datos: {exc}") from exc
        return SCHEMA_VERSION
