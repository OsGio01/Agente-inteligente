"""Punto de entrada de la aplicación."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from agente_versionado.config import ConfigError, load_config
from agente_versionado.db import (
    Database,
    DatabaseError,
    migrate_legacy_database,
    resolve_database_path,
)
from agente_versionado.git_client import GitError, discover_repository, resolve_git_dir
from agente_versionado.ui.main_window import MainWindow


def main(argv: list[str] | None = None) -> int:
    """Inicia la aplicación y devuelve el código de salida."""
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Agente de versionado")

    try:
        config = load_config()
        git_dir = None
        try:
            repo_path = discover_repository(config.app.repo_path)
            git_dir = resolve_git_dir(repo_path)
        except GitError:
            git_dir = None
        db_path = resolve_database_path(config.database.path, git_dir=git_dir)
        cwd_repo = Path.cwd().resolve()
        if (
            git_dir is not None
            and db_path == git_dir / "agente" / "agente.db"
            and config.app.repo_path.resolve() == cwd_repo
        ):
            migrate_legacy_database(db_path)
        database = Database(db_path)
        database.initialize()
    except (ConfigError, DatabaseError) as exc:
        QMessageBox.critical(None, "Error de inicio", str(exc))
        return 1

    window = MainWindow(config, database_path=db_path)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
