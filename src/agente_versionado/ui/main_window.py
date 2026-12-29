"""Ventana principal de la interfaz gráfica."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from agente_versionado.config import AppConfig
from agente_versionado.db import (
    Database,
    DatabaseError,
    migrate_legacy_database,
    resolve_database_path,
)
from agente_versionado.git_client import GitError, discover_repository, resolve_git_dir
from agente_versionado.storage import AgentStore

_STYLESHEET = """
QMainWindow { background-color: #f5f6f8; }
QLabel#titleLabel { font-size: 22px; font-weight: 600; color: #1f2933; }
QLabel#subtitleLabel { color: #52606d; }
QLabel#placeholderLabel { color: #7b8794; font-size: 14px; }
QTabWidget::pane { border: 1px solid #d9e2ec; border-radius: 6px; background: #ffffff; }
QTabBar::tab { padding: 8px 18px; }
QTableWidget { background: #ffffff; gridline-color: #e5e7eb; }
"""


class MainWindow(QMainWindow):
    """Ventana principal: presenta el estado del agente y sus secciones."""

    def __init__(
        self,
        config: AppConfig,
        database_path: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._database_path = database_path or self._resolve_database_path(config)
        self.setWindowTitle(config.app.name)
        self.resize(1100, 700)
        self.setStyleSheet(_STYLESHEET)
        self._changes_table = QTableWidget(self)
        self._proposals_table = QTableWidget(self)
        self._operations_table = QTableWidget(self)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)

        title = QLabel(self._config.app.name)
        title.setObjectName("titleLabel")

        subtitle = QLabel(
            f"Repositorio: {self._config.app.repo_path}  ·  "
            f"Rama principal: {self._config.app.main_branch}"
        )
        subtitle.setObjectName("subtitleLabel")

        actions = QHBoxLayout()
        refresh = QPushButton("Actualizar")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(refresh)
        actions.addStretch(1)

        tabs = QTabWidget(self)
        tabs.addTab(self._table_panel(self._changes_table), "Cambios")
        tabs.addTab(self._table_panel(self._proposals_table), "Propuestas")
        tabs.addTab(self._table_panel(self._operations_table), "Registro")

        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addLayout(actions)
        layout.addSpacing(12)
        layout.addWidget(tabs, 1)

        self.setCentralWidget(central)
        self.statusBar().showMessage(f"Base de datos: {self._database_path}")

    def _table_panel(self, table: QTableWidget) -> QWidget:
        container = QWidget(self)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(table)
        return container

    def _resolve_database_path(self, config: AppConfig) -> Path:
        git_dir = None
        try:
            repo_path = discover_repository(config.app.repo_path)
            git_dir = resolve_git_dir(repo_path)
        except GitError:
            git_dir = None
        db_path = resolve_database_path(config.database.path, git_dir=git_dir)
        if git_dir is not None and db_path == git_dir / "agente" / "agente.db":
            migrate_legacy_database(db_path)
        return db_path

    def refresh(self) -> None:
        try:
            database = Database(self._database_path)
            database.initialize()
            with AgentStore(database) as store:
                self._load_changes(store)
                self._load_proposals(store)
                self._load_operations(store)
            self.statusBar().showMessage(f"Base de datos: {self._database_path} ? Actualizado")
        except (DatabaseError, OSError) as exc:
            self.statusBar().showMessage("No se pudo leer la base de datos")
            QMessageBox.warning(self, "Error al leer datos", str(exc))

    def _load_changes(self, store: AgentStore) -> None:
        rows = store.connection.execute(
            """
            SELECT c.sha, c.branch, c.state, c.message, c.committed_at,
                   a.classification, a.confidence
            FROM commits c
            LEFT JOIN analyses a ON a.commit_id = c.id
            ORDER BY c.id DESC
            LIMIT 200
            """
        ).fetchall()
        headers = ["SHA", "Rama", "Estado", "Clasificación", "Confianza", "Fecha", "Mensaje"]
        self._fill_table(
            self._changes_table,
            headers,
            [
                [
                    row["sha"][:10],
                    row["branch"],
                    row["state"],
                    row["classification"] or "-",
                    row["confidence"] or "-",
                    row["committed_at"],
                    (row["message"] or "").splitlines()[0],
                ]
                for row in rows
            ],
        )

    def _load_proposals(self, store: AgentStore) -> None:
        proposals = store.list_proposals()
        headers = [
            "ID",
            "Estado",
            "Tipo",
            "Actual",
            "Propuesta",
            "Bump",
            "Confianza",
            "Commits",
            "Justificación",
        ]
        self._fill_table(
            self._proposals_table,
            headers,
            [
                [
                    str(p.id),
                    p.status,
                    p.kind,
                    p.previous_version,
                    p.proposed_version,
                    p.bump,
                    p.confidence,
                    str(len(p.commit_shas)),
                    p.justification,
                ]
                for p in proposals
            ],
        )

    def _load_operations(self, store: AgentStore) -> None:
        operations = store.operations(limit=100)
        headers = ["ID", "Tipo", "Estado", "Propuesta", "Inicio", "Fin", "Detalle"]
        self._fill_table(
            self._operations_table,
            headers,
            [
                [
                    str(item["id"]),
                    str(item["kind"]),
                    str(item["status"]),
                    str(item.get("proposal_id") or "-"),
                    str(item.get("started_at") or ""),
                    str(item.get("finished_at") or ""),
                    json.dumps(item.get("details", {}), ensure_ascii=False),
                ]
                for item in operations
            ],
        )

    def _fill_table(self, table: QTableWidget, headers: list[str], rows: list[list[str]]) -> None:
        table.clear()
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for col_index, value in enumerate(row):
                item = QTableWidgetItem(value)
                if headers[col_index] == "ID":
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                table.setItem(row_index, col_index, item)
        table.resizeColumnsToContents()

    def _placeholder(self, text: str) -> QWidget:
        container = QWidget(self)
        layout = QVBoxLayout(container)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label = QLabel(text)
        label.setObjectName("placeholderLabel")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        return container
