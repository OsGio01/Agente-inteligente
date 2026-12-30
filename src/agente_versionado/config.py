"""Carga y validación de la configuración TOML del agente.

La configuración se lee con ``tomllib`` (incluido en Python 3.11+) y se
convierte en objetos inmutables tipados. Si el archivo no existe se usan los
valores por defecto; si existe pero es inválido se lanza :class:`ConfigError`.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path("config/config.toml")
REPO_DB_SENTINEL = ":repo:"


class ConfigError(Exception):
    """Error al leer o validar la configuración del agente."""


@dataclass(frozen=True)
class AppSection:
    """Datos generales de la aplicación y del repositorio analizado."""

    name: str = "Agente de versionado"
    repo_path: Path = Path(".")
    main_branch: str = "main"


@dataclass(frozen=True)
class DatabaseSection:
    """Ubicación de la base de datos local."""

    # Valor por defecto: BD por repositorio (<repo>/.git/agente/agente.db).
    # Se mantiene compatibilidad con rutas explícitas configuradas por el usuario.
    path: Path = Path(REPO_DB_SENTINEL)


@dataclass(frozen=True)
class UiSection:
    """Preferencias de la interfaz gráfica."""

    language: str = "es"
    theme: str = "light"


@dataclass(frozen=True)
class AnalysisSection:
    """Parámetros del motor de análisis de cambios."""

    enabled_languages: tuple[str, ...] = ("python",)
    high_confidence_signals: int = 2
    max_file_bytes: int = 512_000
    max_patch_bytes: int = 1_000_000


@dataclass(frozen=True)
class VersioningSection:
    """Parámetros para propuestas y aplicación de versiones."""

    tag_prefix: str = "v"
    version_file: str = ""
    initial_version: str = "0.0.0"


@dataclass(frozen=True)
class ReleaseSection:
    """Automatización del flujo de publicación."""

    auto_approve: bool = False
    auto_apply: bool = False
    auto_push: bool = False
    remote: str = "origin"
    push_branch: bool = True
    push_tag: bool = True


@dataclass(frozen=True)
class AppConfig:
    """Configuración completa del agente."""

    app: AppSection = field(default_factory=AppSection)
    database: DatabaseSection = field(default_factory=DatabaseSection)
    ui: UiSection = field(default_factory=UiSection)
    analysis: AnalysisSection = field(default_factory=AnalysisSection)
    versioning: VersioningSection = field(default_factory=VersioningSection)
    release: ReleaseSection = field(default_factory=ReleaseSection)


_SECTIONS: dict[str, type] = {
    "app": AppSection,
    "database": DatabaseSection,
    "ui": UiSection,
    "analysis": AnalysisSection,
    "versioning": VersioningSection,
    "release": ReleaseSection,
}


def load_config(path: Path | str | None = None) -> AppConfig:
    """Carga la configuración desde ``path``.

    Args:
        path: Ruta del archivo TOML. Si es ``None`` se usa
            :data:`DEFAULT_CONFIG_PATH`.

    Returns:
        La configuración validada.

    Raises:
        ConfigError: Si el archivo no es TOML válido o contiene valores
            desconocidos o de tipo incorrecto.
    """
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        return AppConfig()

    try:
        with config_path.open("rb") as handle:
            raw = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"El archivo {config_path} no es TOML válido: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"No se pudo leer {config_path}: {exc}") from exc

    return _from_mapping(raw)


def _from_mapping(raw: dict[str, Any]) -> AppConfig:
    unknown_sections = set(raw) - set(_SECTIONS)
    if unknown_sections:
        names = ", ".join(sorted(unknown_sections))
        raise ConfigError(f"Secciones desconocidas en la configuración: {names}")

    sections: dict[str, Any] = {}
    for name, section_cls in _SECTIONS.items():
        section_raw = raw.get(name, {})
        if not isinstance(section_raw, dict):
            raise ConfigError(f"La sección [{name}] debe ser una tabla TOML")
        sections[name] = _build_section(section_cls, section_raw, name)

    return AppConfig(**sections)


def _build_section(section_cls: type, raw: dict[str, Any], section_name: str) -> Any:
    known_fields = {field_.name: field_ for field_ in fields(section_cls)}
    unknown_keys = set(raw) - set(known_fields)
    if unknown_keys:
        names = ", ".join(sorted(unknown_keys))
        raise ConfigError(f"Claves desconocidas en [{section_name}]: {names}")

    values: dict[str, Any] = {}
    for name, field_ in known_fields.items():
        if name not in raw:
            continue
        values[name] = _coerce_value(
            raw[name],
            field_.default,
            f"[{section_name}] {name}",
        )
    return section_cls(**values)


def _coerce_value(value: Any, default: Any, location: str) -> Any:
    """Convierte ``value`` al tipo del valor por defecto, o falla con un mensaje claro."""
    if isinstance(default, Path):
        if not isinstance(value, str):
            raise ConfigError(f"{location} debe ser una ruta de texto")
        return Path(value)
    if isinstance(default, tuple):
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ConfigError(f"{location} debe ser una lista de textos")
        return tuple(value)
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ConfigError(f"{location} debe ser verdadero o falso")
        return value
    if isinstance(default, int):
        if not isinstance(value, int) or isinstance(value, bool):
            raise ConfigError(f"{location} debe ser un número entero")
        return value
    if isinstance(default, str):
        if not isinstance(value, str):
            raise ConfigError(f"{location} debe ser texto")
        return value
    raise ConfigError(f"{location} usa un tipo de configuración no soportado")
