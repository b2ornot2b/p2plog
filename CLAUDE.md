# CLAUDE.md — p2plog

## What this project is

p2plog is a minimal centralized structured-logging toolkit for debugging
peer-to-peer systems on a local network. The primary log consumer is an LLM
coding agent, so design decisions optimize for structured events, rich context,
and token-efficient query output.

## Project layout

```
src/p2plog/
  __init__.py      — public API: init_logging, log
  logger.py        — client-side logger (stdlib-only, zero external deps)
  collector.py     — FastAPI ingest server (POST /log -> SQLite)
  cli.py           — `logq` query CLI (reads SQLite directly, no HTTP)
  toon.py          — TOON encoder for list[dict] (~30 lines)
tests/             — pytest tests for each module
examples/
  demo_peer.py     — runnable end-to-end demo
```

## Build and test

```bash
uv venv .venv && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest                         # 31 tests, all should pass
python examples/demo_peer.py   # end-to-end demo
```

## Architecture invariants

- **Three components, one SQLite database.** Logger ships events via HTTP POST,
  collector writes to `logs.db`, CLI reads `logs.db` directly in read-only mode.
- **logger.py has zero non-stdlib dependencies.** It uses urllib, threading,
  queue, inspect, subprocess, json, socket, atexit. Do not add external deps.
- **collector.py depends on FastAPI + uvicorn only.**
- **cli.py depends on stdlib + toon.py only.**
- **SQLite WAL mode** is enabled so readers don't block writers.
- **`logq` reads the DB directly** — no query HTTP endpoints on the collector.

## Event schema (SQLite table `logs`)

```
id INTEGER PRIMARY KEY, ts REAL, peer TEXT, session TEXT, level TEXT,
file TEXT, line INTEGER, func TEXT, msg TEXT, fields TEXT (JSON blob)
```

Indexes on: ts, peer, level.

## Key design decisions

- `log(level, msg, **fields)` — kwargs become the JSON fields dict.
- `inspect.stack()` captures caller file/line/func. The frame index is
  `caller_frame=2` in both `init_logging` and `log` — changing the call chain
  depth will break caller attribution. Test this if refactoring.
- The background send thread enqueues `(url, event)` tuples so the collector
  URL is captured at enqueue time, not send time.
- TOON is the default CLI output format for token efficiency (~40% fewer tokens
  than JSON). `--format json` and `--format table` are also available.
- Levels are exactly: debug, info, warn, error. No others.
- `--format` flag must come before the subcommand in `logq` (argparse limitation
  with top-level flags vs subparsers).

## Graceful degradation rules

- Collector unreachable: warn once to stderr, keep running.
- Queue full (4096 cap): drop event, warn to stderr, keep running.
- No git repo: git fields are None, no crash.
- **Never crash the peer because of logging.**

## Console scripts

```
p2plog-collector = p2plog.collector:main   # start the collector server
logq             = p2plog.cli:main         # query the logs
```

## logq subcommands

- `logq startups` — list peer_startup banners with git revisions
- `logq peers` — per-peer summary (event count, error count, time range)
- `logq tail [-n N]` — most recent N events (default 50)
- `logq query [--peer] [--level] [--since] [--contains] [--file] [--limit]`
- `logq around <ts> [--window N]` — events before/after a timestamp

## Testing patterns

- **toon**: pure unit tests on encode()
- **logger**: mock urllib.request.urlopen, read events from the internal queue
  as `(url, event)` tuples; one integration test with a real HTTPServer
- **collector**: FastAPI TestClient with a tmp_path SQLite DB; reset `_conn = None`
  between tests via `init_db()`
- **cli**: seed a temp SQLite DB with test data, call cmd_* functions directly,
  assert on captured stdout

## Things to watch out for

- The `inspect.stack()` frame index (caller_frame=2) is fragile. If you add
  wrapper functions around `log()` or `init_logging()`, the captured file/line
  will point to the wrong place. The test `test_caller_info_points_to_caller`
  verifies this.
- collector.py uses module-level `_conn` state. Tests must call `init_db()` and
  set `_conn = None` to reset between test cases.
- logger.py uses module-level state (`_peer_id`, `_session_id`, etc.). Tests
  must call `_reset_logger()` to clean up between cases.
