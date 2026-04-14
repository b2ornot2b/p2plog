"""`logq` — query CLI for p2plog. Opens logs.db in read-only mode.

Subcommands: startups, peers, tail, query, around.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

from p2plog.toon import encode as toon_encode

DEFAULT_DB = "logs.db"


def _connect(db_path: str) -> sqlite3.Connection:
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _parse_since(value: str) -> float:
    """Parse relative durations like 5m, 2h, 1d, 30s or absolute epoch."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd])", value)
    if m:
        n, unit = float(m.group(1)), m.group(2)
        multipliers = {"s": 1, "m": 60, "h": 3600, "d": 86400}
        return time.time() - n * multipliers[unit]
    try:
        return float(value)
    except ValueError:
        print(f"Invalid --since value: {value!r}", file=sys.stderr)
        sys.exit(1)


def _format_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, object]]:
    return [dict(r) for r in rows]


def _output(rows: list[dict[str, object]], fmt: str) -> None:
    if not rows:
        print("(no results)")
        return
    if fmt == "toon":
        sys.stdout.write(toon_encode(rows))
    elif fmt == "json":
        json.dump(rows, sys.stdout, indent=2, default=str)
        sys.stdout.write("\n")
    elif fmt == "table":
        _print_table(rows)


def _print_table(rows: list[dict[str, object]]) -> None:
    if not rows:
        return
    keys = list(rows[0].keys())
    widths = {k: len(k) for k in keys}
    str_rows: list[dict[str, str]] = []
    for row in rows:
        sr: dict[str, str] = {}
        for k in keys:
            v = row[k]
            if k == "ts" and isinstance(v, (int, float)):
                s = _format_ts(v)
            elif isinstance(v, dict):
                s = json.dumps(v, separators=(",", ":"))
            else:
                s = "" if v is None else str(v)
            sr[k] = s
            widths[k] = max(widths[k], len(s))
        str_rows.append(sr)

    header = "  ".join(k.ljust(widths[k]) for k in keys)
    print(header)
    print("  ".join("-" * widths[k] for k in keys))
    for sr in str_rows:
        print("  ".join(sr[k].ljust(widths[k]) for k in keys))


def cmd_startups(conn: sqlite3.Connection, fmt: str) -> None:
    rows = conn.execute(
        """SELECT ts, peer, session, fields FROM logs
           WHERE msg = 'peer_startup' ORDER BY ts DESC"""
    ).fetchall()
    result = []
    for r in rows:
        fields = json.loads(r["fields"]) if r["fields"] else {}
        result.append({
            "ts": r["ts"],
            "peer": r["peer"],
            "session": r["session"],
            "git_short": fields.get("git_short"),
            "git_branch": fields.get("git_branch"),
            "git_dirty": fields.get("git_dirty"),
            "cwd": fields.get("cwd"),
            "pid": fields.get("pid"),
        })
    _output(result, fmt)


def cmd_peers(conn: sqlite3.Connection, fmt: str) -> None:
    rows = conn.execute("""
        SELECT peer,
               COUNT(*) as events,
               SUM(CASE WHEN level = 'error' THEN 1 ELSE 0 END) as errors,
               MIN(ts) as first_seen,
               MAX(ts) as last_seen
        FROM logs GROUP BY peer ORDER BY last_seen DESC
    """).fetchall()
    _output(_rows_to_dicts(rows), fmt)


def cmd_tail(conn: sqlite3.Connection, n: int, fmt: str) -> None:
    rows = conn.execute(
        "SELECT ts, peer, level, file, line, func, msg, fields FROM logs ORDER BY ts DESC LIMIT ?",
        (n,),
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        if d["fields"]:
            d["fields"] = json.loads(d["fields"])
        loc = f"{d.pop('file', '')}:{d.pop('line', '')}"
        d["location"] = loc
        result.append(d)
    result.reverse()
    _output(result, fmt)


def cmd_query(
    conn: sqlite3.Connection,
    peer: str | None,
    level: str | None,
    since: str | None,
    contains: str | None,
    file: str | None,
    limit: int,
    fmt: str,
) -> None:
    clauses: list[str] = []
    params: list[object] = []

    if peer:
        clauses.append("peer = ?")
        params.append(peer)
    if level:
        clauses.append("level = ?")
        params.append(level)
    if since:
        clauses.append("ts >= ?")
        params.append(_parse_since(since))
    if contains:
        clauses.append("(msg LIKE ? OR fields LIKE ?)")
        params.extend([f"%{contains}%", f"%{contains}%"])
    if file:
        clauses.append("file LIKE ?")
        params.append(f"%{file}%")

    where = " AND ".join(clauses) if clauses else "1=1"
    sql = f"SELECT ts, peer, level, file, line, msg, fields FROM logs WHERE {where} ORDER BY ts DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        if d["fields"]:
            d["fields"] = json.loads(d["fields"])
        result.append(d)
    result.reverse()
    _output(result, fmt)


def cmd_around(conn: sqlite3.Connection, ts: float, window: int, fmt: str) -> None:
    before = conn.execute(
        "SELECT ts, peer, level, file, line, msg, fields FROM logs WHERE ts <= ? ORDER BY ts DESC LIMIT ?",
        (ts, window),
    ).fetchall()
    after = conn.execute(
        "SELECT ts, peer, level, file, line, msg, fields FROM logs WHERE ts > ? ORDER BY ts ASC LIMIT ?",
        (ts, window),
    ).fetchall()
    combined = list(reversed(before)) + list(after)
    result = []
    for r in combined:
        d = dict(r)
        if d["fields"]:
            d["fields"] = json.loads(d["fields"])
        result.append(d)
    _output(result, fmt)


def main() -> None:
    parser = argparse.ArgumentParser(prog="logq", description="Query p2plog events")
    parser.add_argument("--db", default=DEFAULT_DB, help="Path to logs.db")
    parser.add_argument(
        "--format", choices=["toon", "json", "table"], default="toon",
        help="Output format (default: toon)",
    )

    sub = parser.add_subparsers(dest="command")

    sub.add_parser("startups", help="List peer startup banners with git revisions")
    sub.add_parser("peers", help="Peer summary: event count, errors, first/last seen")

    tail_p = sub.add_parser("tail", help="Most recent N events")
    tail_p.add_argument("-n", type=int, default=50, help="Number of events (default: 50)")

    q_p = sub.add_parser("query", help="Filter events")
    q_p.add_argument("--peer", help="Filter by peer ID")
    q_p.add_argument("--level", help="Filter by level")
    q_p.add_argument("--since", help="Events since: 5m, 2h, 1d, 30s, or epoch")
    q_p.add_argument("--contains", help="Search msg and fields")
    q_p.add_argument("--file", help="Filter by source file (substring match)")
    q_p.add_argument("--limit", type=int, default=100, help="Max results (default: 100)")

    a_p = sub.add_parser("around", help="Events around a timestamp")
    a_p.add_argument("ts", type=float, help="Center timestamp (epoch)")
    a_p.add_argument("--window", type=int, default=10, help="Events before and after (default: 10)")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    db_path = args.db
    if not Path(db_path).exists():
        print(f"Database not found: {db_path}", file=sys.stderr)
        sys.exit(1)

    conn = _connect(db_path)
    fmt = args.format

    if args.command == "startups":
        cmd_startups(conn, fmt)
    elif args.command == "peers":
        cmd_peers(conn, fmt)
    elif args.command == "tail":
        cmd_tail(conn, args.n, fmt)
    elif args.command == "query":
        cmd_query(conn, args.peer, args.level, args.since, args.contains, args.file, args.limit, fmt)
    elif args.command == "around":
        cmd_around(conn, args.ts, args.window, fmt)

    conn.close()


if __name__ == "__main__":
    main()
