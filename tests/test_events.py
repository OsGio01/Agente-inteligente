"""Pruebas del spool de eventos del hook."""

from pathlib import Path

from agente_versionado.events import EventSpool
from agente_versionado.storage import AgentStore


def _write_event(directory: Path, name: str, content: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(content, encoding="utf-8")
    return path


def test_read_event(tmp_path: Path) -> None:
    path = _write_event(tmp_path, "abc.event", "abc123\tmain\t2026-01-01T00:00:00Z\n")

    event = EventSpool.read(path)

    assert event is not None
    assert event.sha == "abc123"
    assert event.branch == "main"
    assert event.created_at == "2026-01-01T00:00:00Z"


def test_read_event_without_optional_fields(tmp_path: Path) -> None:
    path = _write_event(tmp_path, "abc.event", "abc123\n")

    event = EventSpool.read(path)

    assert event is not None
    assert event.branch is None
    assert event.created_at is None


def test_read_empty_event_returns_none(tmp_path: Path) -> None:
    path = _write_event(tmp_path, "vacio.event", "  \n")

    assert EventSpool.read(path) is None


def test_ingest_enqueues_and_removes_files(repo: Path, store: AgentStore) -> None:
    spool = EventSpool(repo / ".git")
    _write_event(spool.directory, "a.event", "sha-a\tmain\t2026-01-01\n")

    assert spool.ingest(store) == 1

    assert not list(spool.directory.glob("*.event"))
    assert store.has_event("sha-a")
    assert store.pending_event_count() == 1


def test_ingest_deduplicates_events(repo: Path, store: AgentStore) -> None:
    spool = EventSpool(repo / ".git")
    _write_event(spool.directory, "a.event", "sha-a\tmain\n")
    _write_event(spool.directory, "b.event", "sha-a\tmain\n")

    assert spool.ingest(store) == 1
    assert store.pending_event_count() == 1

    _write_event(spool.directory, "c.event", "sha-a\tmain\n")
    assert spool.ingest(store) == 0
