from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest

from p2plog.cli import (
    _parse_since,
    cmd_around,
    cmd_peers,
    cmd_query,
    cmd_startups,
    cmd_tail,
)


@pytest.fixture()
def db(tmp_path: Path) -> sqlite3.Connection:
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            peer TEXT NOT NULL,
            session TEXT,
            level TEXT NOT NULL,
            file TEXT,
            line INTEGER,
            func TEXT,
            msg TEXT NOT NULL,
            fields TEXT
        )
    """)
    conn.execute("CREATE INDEX idx_ts ON logs(ts)")
    conn.execute("CREATE INDEX idx_peer ON logs(peer)")
    conn.execute("CREATE INDEX idx_level ON logs(level)")

    now = time.time()
    events = [
        (now - 100, "peer-a", "s1", "info", "app.py", 10, "main", "peer_startup",
         json.dumps({"git_short": "abc1234", "git_branch": "main", "git_dirty": False,
                      "cwd": "/tmp", "pid": 123})),
        (now - 90, "peer-b", "s2", "info", "app.py", 10, "main", "peer_startup",
         json.dumps({"git_short": "abc1234", "git_branch": "main", "git_dirty": True,
                      "cwd": "/tmp", "pid": 456})),
        (now - 80, "peer-a", "s1", "info", "net.py", 42, "handshake", "handshake sent",
         json.dumps({"remote": "peer-b"})),
        (now - 70, "peer-b", "s2", "info", "net.py", 55, "handshake", "handshake received",
         json.dumps({"remote": "peer-a"})),
        (now - 60, "peer-a", "s1", "error", "net.py", 99, "send", "connection timeout",
         json.dumps({"remote": "peer-b", "rtt_ms": 5000})),
        (now - 50, "peer-b", "s2", "warn", "sync.py", 20, "sync", "slow sync",
         json.dumps({"lag_ms": 200})),
        (now - 40, "peer-a", "s1", "debug", "debug.py", 1, "dbg", "trace data", None),
    ]
    conn.executemany(
        "INSERT INTO logs (ts, peer, session, level, file, line, func, msg, fields) VALUES (?,?,?,?,?,?,?,?,?)",
        events,
    )
    conn.commit()
    conn.row_factory = sqlite3.Row
    return conn


def test_cmd_startups(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    cmd_startups(db, "json")
    out = capsys.readouterr().out
    data = json.loads(out)
    assert len(data) == 2
    assert all(r["git_short"] == "abc1234" for r in data)
    peers = {r["peer"] for r in data}
    assert peers == {"peer-a", "peer-b"}


def test_cmd_peers(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    cmd_peers(db, "json")
    out = capsys.readouterr().out
    data = json.loads(out)
    assert len(data) == 2
    peer_a = next(r for r in data if r["peer"] == "peer-a")
    assert peer_a["events"] == 4
    assert peer_a["errors"] == 1


def test_cmd_tail(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    cmd_tail(db, 3, "json")
    out = capsys.readouterr().out
    data = json.loads(out)
    assert len(data) == 3
    # Should be in chronological order (oldest first of last 3)
    assert data[-1]["msg"] == "trace data"


def test_cmd_query_by_level(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    cmd_query(db, peer=None, level="error", since=None, contains=None, file=None, limit=100, fmt="json")
    out = capsys.readouterr().out
    data = json.loads(out)
    assert len(data) == 1
    assert data[0]["msg"] == "connection timeout"


def test_cmd_query_by_peer(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    cmd_query(db, peer="peer-b", level=None, since=None, contains=None, file=None, limit=100, fmt="json")
    out = capsys.readouterr().out
    data = json.loads(out)
    assert all(r["peer"] == "peer-b" for r in json.loads(capsys.readouterr().out or "[]") or data)
    assert len(data) == 3


def test_cmd_query_contains(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    cmd_query(db, peer=None, level=None, since=None, contains="handshake", file=None, limit=100, fmt="json")
    out = capsys.readouterr().out
    data = json.loads(out)
    assert len(data) == 2


def test_cmd_query_by_file(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    cmd_query(db, peer=None, level=None, since=None, contains=None, file="sync.py", limit=100, fmt="json")
    out = capsys.readouterr().out
    data = json.loads(out)
    assert len(data) == 1
    assert data[0]["msg"] == "slow sync"


def test_cmd_around(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    # Get a timestamp from the middle
    row = db.execute("SELECT ts FROM logs ORDER BY ts LIMIT 1 OFFSET 3").fetchone()
    ts = row["ts"]
    cmd_around(db, ts, 2, "json")
    out = capsys.readouterr().out
    data = json.loads(out)
    # Should have up to 2 before + the center + up to 2 after
    assert len(data) >= 3


def test_parse_since_relative() -> None:
    now = time.time()
    result = _parse_since("5m")
    assert abs(result - (now - 300)) < 2

    result = _parse_since("2h")
    assert abs(result - (now - 7200)) < 2

    result = _parse_since("1d")
    assert abs(result - (now - 86400)) < 2


def test_parse_since_absolute() -> None:
    assert _parse_since("1700000000.0") == 1700000000.0


def test_toon_output(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    cmd_peers(db, "toon")
    out = capsys.readouterr().out
    assert out.startswith("[2]{peer,events,errors,first_seen,last_seen}:")


def test_table_output(db: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    cmd_peers(db, "table")
    out = capsys.readouterr().out
    assert "peer" in out
    assert "peer-a" in out
    assert "---" in out
