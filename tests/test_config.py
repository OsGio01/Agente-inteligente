"""Pruebas de la carga de configuración TOML."""

from pathlib import Path

import pytest

from agente_versionado.config import (
    AppConfig,
    AppSection,
    ConfigError,
    DatabaseSection,
    load_config,
)

PROJECT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "config.toml"


def test_missing_file_returns_defaults(tmp_path: Path) -> None:
    config = load_config(tmp_path / "no-existe.toml")

    assert config == AppConfig()
    assert config.app.main_branch == "main"


def test_reads_values_from_toml(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
[app]
name = "Mi agente"
repo_path = "C:/repo"
main_branch = "trunk"

[database]
path = "datos/agente.db"

[analysis]
enabled_languages = ["python", "javascript"]
high_confidence_signals = 3
""",
        encoding="utf-8",
    )

    config = load_config(path)

    assert config.app == AppSection(
        name="Mi agente", repo_path=Path("C:/repo"), main_branch="trunk"
    )
    assert config.database == DatabaseSection(path=Path("datos/agente.db"))
    assert config.analysis.enabled_languages == ("python", "javascript")
    assert config.analysis.high_confidence_signals == 3
    assert config.ui.language == "es"


def test_project_config_is_valid() -> None:
    config = load_config(PROJECT_CONFIG)

    assert config.app.main_branch == "main"
    assert "python" in config.analysis.enabled_languages


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("[app\nmain_branch = 'main'", "no es TOML válido"),
        ("[desconocida]\nvalor = 1", "Secciones desconocidas"),
        ("[app]\nclave_rara = 1", "Claves desconocidas"),
        ("[app]\nmain_branch = 5", "debe ser texto"),
        ("[analysis]\nenabled_languages = 'python'", "debe ser una lista de textos"),
        ("[analysis]\nhigh_confidence_signals = true", "debe ser un número entero"),
    ],
)
def test_invalid_configuration_raises(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "config.toml"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ConfigError, match=message):
        load_config(path)


def test_versioning_defaults_and_values(tmp_path: Path) -> None:
    config = load_config(tmp_path / "no-existe.toml")
    assert config.versioning.tag_prefix == "v"
    assert config.versioning.version_file == ""
    assert config.versioning.initial_version == "0.0.0"

    path = tmp_path / "config.toml"
    path.write_text(
        """
[versioning]
tag_prefix = "ver-"
version_file = "pyproject.toml"
initial_version = "1.0.0"
""",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.versioning.tag_prefix == "ver-"
    assert config.versioning.version_file == "pyproject.toml"
    assert config.versioning.initial_version == "1.0.0"
