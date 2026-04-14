# QuickStart

Get p2plog running in under 2 minutes.

## Prerequisites

- Python 3.10+
- Two or more machines on the same LAN (or localhost for testing)

## 1. Install

```bash
pip install p2plog
```

Or from source:

```bash
git clone https://github.com/youruser/p2plog && cd p2plog
pip install -e ".[dev]"
```

## 2. Start the collector

Pick one machine to collect logs. Run:

```bash
p2plog-collector --host 0.0.0.0 --port 8765
```

This creates `logs.db` in the current directory. You can change the location
with `--db /path/to/logs.db`.

## 3. Add logging to your peers

In each peer's code, add:

```python
from p2plog import init_logging, log

# Point to your collector's IP and port
init_logging(peer_id="peer-a", collector="http://192.168.1.10:8765")

# Log structured events — any keyword arguments become searchable fields
log("info", "handshake complete", remote="peer-b", rtt_ms=12.4)
log("error", "connection timeout", remote="peer-b", retries=3)
log("debug", "raw frame received", size=1024)
```

That's it. Events are shipped in a background thread and never block your code.
Every log line also prints to stderr as a safety net.

On startup, `init_logging()` automatically records a `peer_startup` event with
your git commit, branch, dirty flag, pid, and Python version so you can always
verify what code is running.

## 4. Query the logs

On the collector machine (or anywhere with access to `logs.db`):

```bash
# First: verify what code each peer is running
logq startups

# Peer summary — who's active, who has errors
logq peers

# Recent events
logq tail -n 20

# Filter by level and time
logq query --level error --since 5m

# Search across messages and fields
logq query --contains "handshake" --peer peer-a

# Correlate what all peers were doing at a specific moment
logq around 1776128681.159 --window 5
```

## 5. Choose your output format

```bash
logq tail                           # TOON (default, token-efficient for LLMs)
logq --format json tail             # JSON (pipe to jq)
logq --format table tail            # human-readable table
```

**TOON output** (default) looks like:

```
[3]{ts,peer,level,func,msg,fields,location}:
1776128681.05,peer-b,info,send,data block sent,{"remote":"peer-a","block":3},net.py:42
1776128681.16,peer-a,error,send,connection timeout,{"remote":"peer-b","rtt_ms":5000},net.py:99
1776128681.26,peer-b,warn,sync,peer unreachable,{"remote":"peer-a"},sync.py:20
```

**Table output** looks like:

```
ts                       peer    level  func  msg                 fields                           location
-----------------------  ------  -----  ----  ------------------  -------------------------------  --------
2026-04-14 06:34:41.049  peer-b  info   send  data block sent     {"remote":"peer-a","block":3}    net.py:42
2026-04-14 06:34:41.159  peer-a  error  send  connection timeout  {"remote":"peer-b","rtt_ms":5000} net.py:99
2026-04-14 06:34:41.264  peer-b  warn   sync  peer unreachable    {"remote":"peer-a"}              sync.py:20
```

## Typical debugging workflow

```bash
# Step 1: Check that all peers are running the same git revision
logq --format table startups

# Step 2: See if any peer has errors
logq --format table peers

# Step 3: Look at recent errors
logq query --level error --since 10m

# Step 4: Pick an error timestamp and see what all peers were doing around it
logq --format table around 1776128681.159 --window 10
```

## Run the demo

To see everything working end-to-end without setting up real peers:

```bash
python examples/demo_peer.py
```

This starts a collector, runs two fake peers that exchange messages, then shows
the `logq` output.

## Notes

- **No auth.** This is a LAN debugging tool. Don't expose the collector to
  untrusted networks.
- **No log rotation.** SQLite handles many GB. Archive or delete `logs.db` when
  you're done.
- **`--format` goes before the subcommand:**
  `logq --format table peers` (not `logq peers --format table`).
