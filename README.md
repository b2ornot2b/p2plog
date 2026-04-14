# p2plog

Centralized structured logging for peer-to-peer systems on a local network,
designed for LLM-assisted debugging. Peers ship structured events over HTTP to
a single collector backed by SQLite; a CLI queries the database directly for
fast, token-efficient output that Claude Code (or any LLM agent) can reason
over.

## Install

```bash
pip install p2plog
```

For development:

```bash
git clone https://github.com/youruser/p2plog && cd p2plog
pip install -e ".[dev]"
```

## Quickstart

**1. Start the collector** (one terminal):

```bash
p2plog-collector --host 0.0.0.0 --port 8765
```

**2. Add three lines to your peer** (each peer process):

```python
from p2plog import init_logging, log

init_logging(peer_id="peer-a", collector="http://192.168.1.10:8765")
log("info", "handshake complete", remote="peer-b", rtt_ms=12.4)
```

**3. Query the logs** (any terminal with access to `logs.db`):

```bash
logq startups          # verify git revisions across all peers
logq peers             # summary of each peer's activity
logq tail -n 20        # most recent 20 events
logq query --level error --since 5m
```

## Architecture

```
┌─────────┐  POST /log   ┌───────────┐  WAL   ┌─────────┐
│  peer-a  │────────────>│ collector  │──────>│ logs.db  │
│  peer-b  │────────────>│ (FastAPI)  │       │ (SQLite) │
│  peer-c  │────────────>│            │       │          │
└─────────┘              └───────────┘       └────┬─────┘
                                                   │ read-only
                                              ┌────┴─────┐
                                              │  logq CLI │
                                              └──────────┘
```

Three components, one database:

- **`logger.py`** — stdlib-only client. Ships events via HTTP POST in a
  background thread with a bounded queue. Never blocks the caller. Always
  mirrors to stderr as a safety net.
- **`collector.py`** — FastAPI ingest server. Single `POST /log` endpoint.
  SQLite WAL mode so readers don't block writers.
- **`cli.py`** (`logq`) — reads `logs.db` directly in read-only mode. No HTTP
  round-trip. Composes with `grep`, `jq`, `less`.

## Logger API

```python
from p2plog import init_logging, log

init_logging(peer_id="peer-a", collector="http://192.168.1.10:8765")

log("info", "handshake complete", remote="peer-b", rtt_ms=12.4)
log("error", "connection timeout", remote="peer-b", retries=3)
log("debug", "raw frame", size=1024, data="...")
```

- **Levels:** `debug`, `info`, `warn`, `error`
- **`log(level, msg, **fields)`** — arbitrary kwargs become a JSON fields dict.
- File, line number, and function name are captured automatically.
- On `init_logging()`, a `peer_startup` banner is emitted containing: git
  commit, branch, dirty flag, cwd, argv, pid, Python version, and a session ID.
  This pins every log session to a known source revision.

### Graceful degradation

- Collector unreachable → logger warns once to stderr, keeps running.
- Queue full → event dropped with stderr warning, keeps running.
- Not in a git repo → git fields are `None`, no crash.
- **The peer never crashes because of logging.**

## `logq` CLI

### `logq startups`

List every peer startup banner with git revisions. **Run this first** when
debugging to verify all peers are on the same code:

```
$ logq --format table startups
ts                       peer    session                  git_short  git_branch  git_dirty  cwd                   pid
-----------------------  ------  -----------------------  ---------  ----------  ---------  --------------------  -----
2026-04-14 06:34:40.274  peer-b  1776128680.167528-66820  5cdd1ff    main        False      /home/user/myproject  66820
2026-04-14 06:34:39.862  peer-a  1776128679.732334-66820  5cdd1ff    main        False      /home/user/myproject  66818
```

### `logq peers`

Peer summary with event counts, error counts, and time range:

```
$ logq --format table peers
peer    events  errors  first_seen         last_seen
------  ------  ------  -----------------  -----------------
peer-b  9       0       1776128680.274375  1776128681.264402
peer-a  6       1       1776128679.862384  1776128681.159372
```

### `logq tail [-n N]`

Most recent N events (default 50):

```bash
logq tail -n 10
logq --format table tail -n 10
```

### `logq query`

Filter events by peer, level, time, content, or source file:

```bash
logq query --level error --since 5m
logq query --peer peer-a --contains "handshake"
logq query --file net.py --limit 20
logq query --since 2h --level warn
```

`--since` accepts relative durations (`5m`, `2h`, `1d`, `30s`) or absolute
epoch timestamps.

### `logq around <ts> [--window N]`

The killer command for correlating peer behavior during an incident. Shows N
events before and after a timestamp, across **all peers**:

```bash
logq --format table around 1776128681.159 --window 5
```

### Output formats

Global `--format {toon,json,table}`, default `toon`.

```bash
logq query --level error                    # TOON (default)
logq --format json query --level error      # JSON (pipe to jq)
logq --format table query --level error     # human-readable table
```

## Example `logq` session

```bash
# 1. What code are all peers running?
$ logq startups
[2]{ts,peer,session,git_short,git_branch,git_dirty,cwd,pid}:
1776128680.274375,peer-b,1776128680.167528-66820,5cdd1ff,main,False,/home/user/project,66820
1776128679.862384,peer-a,1776128679.732334-66818,5cdd1ff,main,False,/home/user/project,66818

# 2. Any errors in the last 5 minutes?
$ logq query --level error --since 5m
[1]{ts,peer,level,file,line,msg,fields}:
1776128681.159372,peer-a,error,demo_peer.py,107,connection timeout,{'remote': 'peer-b', 'rtt_ms': 5000, 'retries': 3}

# 3. What happened around that error?
$ logq --format table around 1776128681.159 --window 3
ts                       peer    level  file          line  msg                 fields
-----------------------  ------  -----  -----------   ----  ------------------  ------------------------------------------
2026-04-14 06:34:41.049  peer-b  info   demo_peer.py  102   data block sent     {"remote":"peer-a","block":3,"size_kb":81}
2026-04-14 06:34:41.104  peer-a  info   demo_peer.py  102   data block sent     {"remote":"peer-b","block":4,"size_kb":93}
2026-04-14 06:34:41.159  peer-a  error  demo_peer.py  107   connection timeout  {"remote":"peer-b","rtt_ms":5000,"retries":3}
2026-04-14 06:34:41.264  peer-b  warn   demo_peer.py  111   peer unreachable    {"remote":"peer-a","last_seen_ago_ms":5200}
```

## Why TOON format?

Query results use TOON (Token-Optimized Object Notation) by default because it
uses ~40% fewer tokens than JSON when an LLM reads them. TOON is a simple CSV
variant with a header:

```
[2]{peer,events,errors}:
peer-a,15,1
peer-b,12,0
```

Use `--format json` for scripting and `--format table` for human reading.

## Why CLI, not HTTP for queries?

The collector writes; `logq` reads the SQLite file directly in WAL mode. No
network hop, composes with `grep`/`jq`/`less`, faster. Just point `--db` at the
same file the collector writes to.

## Security

**p2plog is a LAN debugging tool.** There is no authentication, no encryption,
no access control. Bind the collector to your local network only. Do not expose
it to untrusted networks or the public internet.

## Storage

SQLite handles databases of many gigabytes without issues. Log rotation is not
implemented — for most debugging sessions, the database stays small. If you need
rotation, stop the collector, archive or delete `logs.db`, and restart.

## Running the demo

```bash
pip install -e ".[dev]"
python examples/demo_peer.py
```

This starts a collector, runs two fake peers that exchange messages for a few
seconds, then queries the logs to show what `logq` output looks like.

## Running tests

```bash
pip install -e ".[dev]"
pytest
```

## Publishing

```bash
pip install build twine
python -m build
twine upload dist/*
```

## License

MIT
