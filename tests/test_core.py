from agente_versionado._core import parse_numstat


def test_parse_numstat_normal() -> None:
    assert parse_numstat("10\t2\tsrc/file.py") == (10, 2, False)


def test_parse_numstat_binary() -> None:
    assert parse_numstat("-\t-\timage.png") == (0, 0, True)


def test_parse_numstat_invalid() -> None:
    assert parse_numstat("oops") == (0, 0, False)
