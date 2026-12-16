"""Pruebas de detección de duplicados por patch-id."""

from agente_versionado.analyzer.duplicates import find_duplicate_pairs


def test_no_duplicates_with_different_patch_ids() -> None:
    commits = [("a" * 40, "id-1"), ("b" * 40, "id-2")]

    assert find_duplicate_pairs(commits) == []


def test_same_patch_id_generates_pairs_against_first() -> None:
    original = "a" * 40
    second = "b" * 40
    third = "c" * 40

    pairs = find_duplicate_pairs(
        [(original, "id-1"), (second, "id-1"), (third, "id-1"), ("d" * 40, "id-2")]
    )

    assert pairs == [
        (original, second, "patch_id"),
        (original, third, "patch_id"),
    ]


def test_commits_without_patch_id_are_ignored() -> None:
    commits = [("a" * 40, ""), ("b" * 40, ""), ("c" * 40, "id-1")]

    assert find_duplicate_pairs(commits) == []
