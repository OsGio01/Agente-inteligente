"""Ventana principal de la interfaz gráfica."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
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
from agente_versionado.hooks import install_hook
from agente_versionado.storage import AgentStore
from agente_versionado.versioning.applier import VersionApplier
from agente_versionado.versioning.service import VersioningService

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
        review_btn = QPushButton("Revisar cambios")
        review_btn.clicked.connect(self.show_review)
        commands_btn = QPushButton("Comandos")
        commands_btn.clicked.connect(self.show_commands)
        hook_btn = QPushButton("Instalar hook")
        hook_btn.clicked.connect(self.install_hook_action)
        publish_btn = QPushButton("Publicar versión")
        publish_btn.clicked.connect(self.publish_release)
        actions.addWidget(refresh)
        actions.addWidget(review_btn)
        actions.addWidget(commands_btn)
        actions.addWidget(hook_btn)
        actions.addWidget(publish_btn)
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
        repo_path = None
        try:
            repo_path = discover_repository(config.app.repo_path)
            git_dir = resolve_git_dir(repo_path)
        except GitError:
            git_dir = None
        db_path = resolve_database_path(config.database.path, git_dir=git_dir)
        if (
            git_dir is not None
            and repo_path is not None
            and db_path == git_dir / "agente" / "agente.db"
            and repo_path.resolve() == Path.cwd().resolve()
        ):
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

    def _repo_path(self) -> Path:
        return Path(self._config.app.repo_path)

    def show_commands(self) -> None:
        try:
            from importlib import resources

            text = (
                resources.files("agente_versionado")
                .joinpath("data/comandos_terminal.txt")
                .read_text(encoding="utf-8")
            )
        except Exception:
            text = "No se pudo cargar la lista de comandos."
        QMessageBox.information(self, "Comandos del agente", text)

    def install_hook_action(self) -> None:
        answer = QMessageBox.question(
            self,
            "Instalar hook",
            "?Instalar el hook post-commit en el repositorio configurado?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            from agente_versionado.git_repository import GitRepository

            repo = GitRepository(self._repo_path(), main_branch=self._config.app.main_branch)
            result = install_hook(repo)
            QMessageBox.information(self, "Hook instalado", f"Hook instalado en:\n{result.path}")
        except Exception as exc:
            QMessageBox.warning(self, "Error al instalar hook", str(exc))

    def show_review(self) -> None:
        try:
            database = Database(self._database_path)
            database.initialize()
            with AgentStore(database) as store:
                from agente_versionado.git_repository import GitRepository

                repo = GitRepository(self._repo_path(), main_branch=self._config.app.main_branch)
                latest_tag = repo.latest_tag(self._config.versioning.tag_prefix)
                published_after_shas = set(repo.commit_shas([latest_tag])) if latest_tag else None
                summary = store.review_summary(
                    repo.main_branch, published_after_shas=published_after_shas
                )
                commits = store.review_commits(pending_only=False)
            lines = [
                f"Repositorio: {self._repo_path()}",
                f"Total commits: {summary['total_commits']}",
                f"Analizados: {summary['analyzed']}",
                f"Pendientes de versi?n: {summary['pending_version']}",
                f"Publicados: {summary['published']}",
                "",
                "Cambios:",
            ]
            for item in commits[-50:]:
                lines.append(
                    f"- {str(item['sha'])[:12]} [{item.get('state')}] "
                    f"{item.get('classification') or 'SIN_ANALISIS'}/"
                    f"{item.get('confidence') or '-'} "
                    f"{str(item.get('message', '')).splitlines()[0]}"
                )
            QMessageBox.information(self, "Revisi?n de cambios", "\n".join(lines))
        except Exception as exc:
            QMessageBox.warning(self, "Error al revisar", str(exc))

    def publish_release(self) -> None:
        try:
            from agente_versionado.analyzer.service import AnalyzerService
            from agente_versionado.events import EventSpool
            from agente_versionado.git_repository import GitRepository
            from agente_versionado.scanner import Scanner

            self.statusBar().showMessage("Publicando: escaneando cambios...")
            QApplication.processEvents()
            repo = GitRepository(self._repo_path(), main_branch=self._config.app.main_branch)
            database = Database(self._database_path)
            database.initialize()
            with AgentStore(database) as store:
                Scanner(repo, store, EventSpool(repo.git_dir)).scan(full=False)
                self.statusBar().showMessage("Publicando: analizando cambios...")
                QApplication.processEvents()
                AnalyzerService(
                    repo,
                    store,
                    max_file_bytes=self._config.analysis.max_file_bytes,
                    max_patch_bytes=self._config.analysis.max_patch_bytes,
                ).analyze()
                self.statusBar().showMessage("Publicando: generando propuesta...")
                QApplication.processEvents()
                service = VersioningService(repo, store, self._config.versioning)
                proposal = service.create_release_proposal()

                answer = QMessageBox.question(
                    self,
                    "Publicar versi?n",
                    "Se detectaron y analizaron los cambios.\n\n"
                    f"Propuesta #{proposal.id}\n"
                    f"Versi?n: {proposal.previous_version} -> {proposal.proposed_version}\n"
                    f"Bump: {proposal.bump}\n"
                    f"Confianza: {proposal.confidence}\n\n"
                    "?Autorizar y aplicar esta versi?n?",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    QMessageBox.information(
                        self, "Publicaci?n cancelada", "La propuesta qued? pendiente."
                    )
                    self.refresh()
                    return

                service.decide(proposal.id, "approve")
                self.statusBar().showMessage("Publicando: aplicando versi?n...")
                QApplication.processEvents()
                applier = VersionApplier(repo, store, service)
                result = applier.apply(proposal.id)

                push_answer = QMessageBox.question(
                    self,
                    "Git push",
                    f"Versi?n aplicada: {result.version} ({result.tag}).\n\n"
                    "?Hacer git push de la nueva versi?n (rama y tag)?",
                )
                push_msg = "Push omitido (versi?n local)."
                if push_answer == QMessageBox.StandardButton.Yes:
                    self.statusBar().showMessage("Publicando: haciendo git push...")
                    QApplication.processEvents()
                    push_result = applier.push_release(
                        remote=self._config.release.remote,
                        branch=repo.main_branch,
                        tag=result.tag,
                        push_branch=self._config.release.push_branch,
                        push_tag=self._config.release.push_tag,
                    )
                    push_msg = (
                        f"Push realizado a {push_result.remote}. "
                        f"Rama: {push_result.branch or '-'} Tag: {push_result.tag or '-'}"
                    )

                self.refresh()
                QMessageBox.information(
                    self,
                    "Publicaci?n completada",
                    f"Versi?n: {result.version}\nTag: {result.tag}\n"
                    f"Commit: {result.commit_sha[:12]}\n\n{push_msg}",
                )
        except Exception as exc:
            self.refresh()
            QMessageBox.warning(self, "Error en publicaci?n", str(exc))
