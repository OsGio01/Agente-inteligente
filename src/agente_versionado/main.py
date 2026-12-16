"""Punto de entrada de la aplicación."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from agente_versionado.config import ConfigError, load_config
from agente_versionado.db import Database, DatabaseError
from agente_versionado.ui.main_window import MainWindow


def main(argv: list[str] | None = None) -> int:
    """Inicia la aplicación y devuelve el código de salida."""
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Agente de versionado")

    try:
        config = load_config()
        database = Database(config.database.path)
        database.initialize()
    except (ConfigError, DatabaseError) as exc:
        QMessageBox.critical(None, "Error de inicio", str(exc))
        return 1

    window = MainWindow(config)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
