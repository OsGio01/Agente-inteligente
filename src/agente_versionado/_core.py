"""Aceleradores opcionales en Rust (con fallback a Python).

El módulo compilado se llama ``_agente_core`` (PyO3/maturin). Si no está
disponible, se usan implementaciones Python equivalentes.
"""

from __future__ import annotations

try:
    from _agente_core import categorize_path as _rust_categorize_path
    from _agente_core import classify_paths as _rust_classify_paths
    from _agente_core import parse_numstat as _rust_parse_numstat
    from _agente_core import parse_show as _rust_parse_show
except Exception:  # pragma: no cover - fallback cuando no hay extensión compilada
    _rust_categorize_path = None
    _rust_classify_paths = None
    _rust_parse_numstat = None
    _rust_parse_show = None


def parse_numstat(token: str) -> tuple[int, int, bool]:
    """Parsea una línea de `git diff --numstat`."""
    if _rust_parse_numstat is not None:
        add, delete, is_binary = _rust_parse_numstat(token)
        return int(add), int(delete), bool(is_binary)

    parts = token.split("\t", 2)
    if len(parts) < 2:
        return 0, 0, False
    if parts[0] == "-" or parts[1] == "-":
        return 0, 0, True
    try:
        return int(parts[0]), int(parts[1]), False
    except ValueError:
        return 0, 0, False


def rust_parse_show(output: str):
    """Parsea `git show -z` en Rust. Devuelve dict o None si no hay extensión."""
    if _rust_parse_show is None:
        return None
    return _rust_parse_show(output)


def rust_categorize_path(path: str) -> str | None:
    if _rust_categorize_path is None:
        return None
    return str(_rust_categorize_path(path))


def rust_classify_paths(paths: list[str]) -> list[str] | None:
    if _rust_classify_paths is None:
        return None
    return list(_rust_classify_paths(paths))
