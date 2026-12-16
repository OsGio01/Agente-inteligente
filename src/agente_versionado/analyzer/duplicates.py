"""Detección de cambios duplicados mediante ``patch-id``.

Git calcula un identificador estable del parche que no cambia cuando el commit
se reescribe (rebase) o se reaplica en otra rama (cherry-pick). Comparar esos
identificadores permite señalar cambios que ya existían en el historial.
"""

from __future__ import annotations

from collections.abc import Sequence


def find_duplicate_pairs(
    commits: Sequence[tuple[str, str]],
) -> list[tuple[str, str, str]]:
    """Agrupa commits con el mismo ``patch_id``.

    Args:
        commits: Pares ``(sha, patch_id)`` ordenados del más antiguo al más
            reciente.

    Returns:
        Tripletas ``(sha_original, sha_duplicado, método)``. El primero del
        grupo se considera el original.
    """
    groups: dict[str, list[str]] = {}
    for sha, patch_id in commits:
        if not patch_id:
            continue
        groups.setdefault(patch_id, []).append(sha)

    pairs: list[tuple[str, str, str]] = []
    for shas in groups.values():
        if len(shas) < 2:
            continue
        original = shas[0]
        for duplicate in shas[1:]:
            pairs.append((original, duplicate, "patch_id"))
    return pairs
