"""p2plog collector — FastAPI ingest server that writes to SQLite.

Ingestion only. No query endpoints — use `logq` CLI for reads.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

DEFAULT_DB = "logs.db"

_db_path: str = DEFAULT_DB
_conn: sqlite3.Connection | None = None


def _get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(_db_path, check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("""
            CREATE TABLE IF NOT EXISTS logs (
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
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_ts ON logs(ts)")
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_peer ON logs(peer)")
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_level ON logs(level)")
        _conn.commit()
    return _conn


def init_db(db_path: str) -> None:
    """Set the database path before the app starts."""
    global _db_path, _conn
    _db_path = db_path
    _conn = None


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    _get_conn()
    yield


app = FastAPI(title="p2plog-collector", lifespan=_lifespan)


@app.post("/log")
async def ingest(request: Request) -> JSONResponse:
    body: dict[str, Any] = await request.json()
    conn = _get_conn()
    fields_json = json.dumps(body.get("fields")) if body.get("fields") else None
    conn.execute(
        """INSERT INTO logs (ts, peer, session, level, file, line, func, msg, fields)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            body["ts"],
            body["peer"],
            body.get("session"),
            body["level"],
            body.get("file"),
            body.get("line"),
            body.get("func"),
            body["msg"],
            fields_json,
        ),
    )
    conn.commit()
    return JSONResponse({"status": "ok"})


def main() -> None:
    """Entry point for `p2plog-collector` command."""
    import argparse

    parser = argparse.ArgumentParser(description="p2plog collector server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address")
    parser.add_argument("--port", type=int, default=8765, help="Port")
    parser.add_argument("--db", default=DEFAULT_DB, help="SQLite database path")
    args = parser.parse_args()

    init_db(args.db)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
