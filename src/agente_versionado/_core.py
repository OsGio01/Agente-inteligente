"""Aceleradores opcionales en Rust (con fallback a Python).

El módulo compilado se llama ``_agente_core`` (PyO3/maturin). Si no está
disponible, se usan implementaciones Python equivalentes.
"""

from __future__ import annotations

try:
    from _agente_core import parse_numstat as _rust_parse_numstat
except Exception:  # pragma: no cover - fallback cuando no hay extensión compilada
    _rust_parse_numstat = None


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
