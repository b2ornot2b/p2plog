from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from p2plog.collector import app, init_db


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_path = str(tmp_path / "test.db")
    init_db(db_path)
    # Force re-init of connection
    import p2plog.collector as col
    col._conn = None
    return TestClient(app)


def _make_event(**overrides: object) -> dict:
    base = {
        "ts": 1700000000.0,
        "peer": "peer-a",
        "session": "123-456",
        "level": "info",
        "file": "test.py",
        "line": 42,
        "func": "test_fn",
        "msg": "hello",
        "fields": {"key": "value"},
    }
    base.update(overrides)
    return base


def test_ingest_single_event(client: TestClient) -> None:
    event = _make_event()
    resp = client.post("/log", json=event)
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ingest_persists_to_db(client: TestClient, tmp_path: Path) -> None:
    event = _make_event(msg="persisted")
    client.post("/log", json=event)

    db_path = str(tmp_path / "test.db")
    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT msg, peer, level FROM logs").fetchall()
    assert len(rows) == 1
    assert rows[0] == ("persisted", "peer-a", "info")
    conn.close()


def test_ingest_stores_fields_as_json(client: TestClient, tmp_path: Path) -> None:
    event = _make_event(fields={"rtt_ms": 12.4, "remote": "peer-b"})
    client.post("/log", json=event)

    db_path = str(tmp_path / "test.db")
    conn = sqlite3.connect(db_path)
    row = conn.execute("SELECT fields FROM logs").fetchone()
    fields = json.loads(row[0])
    assert fields["rtt_ms"] == 12.4
    assert fields["remote"] == "peer-b"
    conn.close()


def test_ingest_multiple_events(client: TestClient, tmp_path: Path) -> None:
    for i in range(5):
        client.post("/log", json=_make_event(msg=f"event-{i}"))

    db_path = str(tmp_path / "test.db")
    conn = sqlite3.connect(db_path)
    count = conn.execute("SELECT COUNT(*) FROM logs").fetchone()[0]
    assert count == 5
    conn.close()


def test_wal_mode_enabled(client: TestClient, tmp_path: Path) -> None:
    # Just ingesting triggers db init
    client.post("/log", json=_make_event())
    db_path = str(tmp_path / "test.db")
    conn = sqlite3.connect(db_path)
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode == "wal"
    conn.close()
