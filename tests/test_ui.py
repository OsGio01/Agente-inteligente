"""Pruebas de la interfaz gráfica."""

from PySide6.QtWidgets import QLabel, QTabWidget

from agente_versionado.config import AppConfig
from agente_versionado.ui.main_window import MainWindow


def test_window_shows_configuration(qtbot) -> None:
    window = MainWindow(AppConfig())
    qtbot.addWidget(window)
    window.show()

    assert window.windowTitle() == "Agente de versionado"

    tabs = window.findChild(QTabWidget)
    assert tabs is not None
    assert tabs.count() == 3
    assert [tabs.tabText(index) for index in range(3)] == ["Cambios", "Propuestas", "Registro"]


def test_window_displays_repository_and_branch(qtbot) -> None:
    window = MainWindow(AppConfig())
    qtbot.addWidget(window)

    labels = {label.objectName(): label.text() for label in window.findChildren(QLabel)}

    assert "main" in labels["subtitleLabel"]
    assert "agente.db" in window.statusBar().currentMessage()
