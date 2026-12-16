"""Ventana principal de la interfaz gráfica."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMainWindow, QTabWidget, QVBoxLayout, QWidget

from agente_versionado.config import AppConfig

_STYLESHEET = """
QMainWindow { background-color: #f5f6f8; }
QLabel#titleLabel { font-size: 22px; font-weight: 600; color: #1f2933; }
QLabel#subtitleLabel { color: #52606d; }
QLabel#placeholderLabel { color: #7b8794; font-size: 14px; }
QTabWidget::pane { border: 1px solid #d9e2ec; border-radius: 6px; background: #ffffff; }
QTabBar::tab { padding: 8px 18px; }
"""


class MainWindow(QMainWindow):
    """Ventana principal: presenta el estado del agente y sus secciones."""

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self.setWindowTitle(config.app.name)
        self.resize(900, 600)
        self.setStyleSheet(_STYLESHEET)
        self._build_ui()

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

        tabs = QTabWidget(self)
        tabs.addTab(self._placeholder("Aún no hay cambios analizados."), "Cambios")
        tabs.addTab(self._placeholder("Aún no hay propuestas de versión."), "Propuestas")
        tabs.addTab(self._placeholder("Aún no hay operaciones registradas."), "Registro")

        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(12)
        layout.addWidget(tabs, 1)

        self.setCentralWidget(central)
        self.statusBar().showMessage(f"Base de datos: {self._config.database.path}")

    def _placeholder(self, text: str) -> QWidget:
        container = QWidget(self)
        layout = QVBoxLayout(container)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label = QLabel(text)
        label.setObjectName("placeholderLabel")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        return container
