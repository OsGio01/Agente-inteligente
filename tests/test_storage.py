"""Pruebas de las consultas y transacciones de la base de datos."""

from agente_versionado.git_repository import CommitInfo, FileChange
from agente_versionado.storage import AgentStore

SHA = "a" * 40


def _commit_info(sha: str = SHA) -> CommitInfo:
    return CommitInfo(
        sha=sha,
        parents=(),
        author="Pruebas",
        email="pruebas@example.com",
        committed_at="2026-01-01T00:00:00+00:00",
        message="feat: cambio",
    )


def test_enqueue_event_deduplicates(store: AgentStore) -> None:
    assert store.enqueue_event(SHA, "main", "hook")
    assert not store.enqueue_event(SHA, "main", "reconciliacion")
    assert store.pending_event_count() == 1


def test_enqueue_events_counts_new_rows(store: AgentStore) -> None:
    assert store.enqueue_events([SHA, "b" * 40], "main", "reconciliacion") == 2
    assert store.enqueue_events([SHA], "main", "reconciliacion") == 0


def test_record_commit_marks_event_processed(store: AgentStore) -> None:
    store.enqueue_event(SHA, "main", "hook")
    event = store.pending_events()[0]

    created = store.record_commit(
        event.id,
        _commit_info(),
        [FileChange(path="a.py", status="A", additions=2)],
        "main",
    )

    assert created
    assert store.commit_exists(SHA)
    assert store.pending_event_count() == 0
    row = store.connection.execute("SELECT path, additions FROM commit_files").fetchone()
    assert row["path"] == "a.py"
    assert row["additions"] == 2


def test_record_commit_is_idempotent(store: AgentStore) -> None:
    store.enqueue_event(SHA, "main", "hook")
    event = store.pending_events()[0]
    files = [FileChange(path="a.py", status="A", additions=1)]

    assert store.record_commit(event.id, _commit_info(), files, "main")
    assert not store.record_commit(event.id, _commit_info(), files, "main")
    count = store.connection.execute("SELECT COUNT(*) FROM commit_files").fetchone()[0]
    assert count == 1


def test_marker_roundtrip(store: AgentStore) -> None:
    assert store.get_marker("repo", "main") is None

    store.set_marker("repo", "main", "abc")
    assert store.get_marker("repo", "main") == "abc"

    store.set_marker("repo", "main", "def")
    assert store.get_marker("repo", "main") == "def"


def test_integration_status_and_upsert(store: AgentStore) -> None:
    store.upsert_integrations("main", [("a", 1), ("b", 0)])
    assert store.integration_status("main") == {"a": 1, "b": 0}

    store.upsert_integrations("main", [("b", 1)])
    assert store.integration_status("main") == {"a": 1, "b": 1}


def test_error_events_can_be_reset(store: AgentStore) -> None:
    store.enqueue_event(SHA, "main", "hook")
    event = store.pending_events()[0]
    store.mark_event_error(event.id, "falló")

    assert store.pending_event_count() == 0
    assert store.reset_error_events() == 1
    assert store.pending_event_count() == 1
