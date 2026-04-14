#!/usr/bin/env python3
"""Demo: spins up the collector, runs two fake peers that exchange messages,
then queries the logs with `logq`.

Usage:
    python examples/demo_peer.py
"""
from __future__ import annotations

import os
import random
import subprocess
import sys
import tempfile
import threading
import time
def _wait_for_collector(host: str, port: int, timeout: float = 10) -> bool:
    """Poll until the collector is accepting TCP connections."""
    import socket
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def main() -> None:
    db_path = os.path.join(tempfile.mkdtemp(), "demo-logs.db")
    port = 18765
    base_url = f"http://127.0.0.1:{port}"

    print("=== p2plog demo ===", flush=True)
    print(f"Database: {db_path}", flush=True)
    print(f"Collector: {base_url}", flush=True)
    print(flush=True)

    # Start the collector in a background thread
    from p2plog.collector import init_db

    init_db(db_path)

    import uvicorn
    from p2plog.collector import app

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()

    if not _wait_for_collector("127.0.0.1", port):
        print("ERROR: collector did not start in time", file=sys.stderr)
        sys.exit(1)

    print("Collector started. Running fake peers...\n")

    try:
        _run_peers(base_url, db_path)
    finally:
        server.should_exit = True

    print("\nDone!")


def _run_peers(base_url: str, db_path: str) -> None:
    import p2plog.logger as logger_mod
    from p2plog import init_logging, log

    # --- Peer A starts ---
    init_logging(peer_id="peer-a", collector=base_url)
    log("info", "looking for peers", broadcast_port=9999)
    time.sleep(0.3)

    # --- Peer B starts (simulate by resetting logger state) ---
    logger_mod._peer_id = None
    logger_mod._session_id = None
    logger_mod._collector_url = None
    init_logging(peer_id="peer-b", collector=base_url)
    log("info", "discovered peer", remote="peer-a")
    time.sleep(0.3)

    # --- Handshake ---
    logger_mod._peer_id = "peer-a"
    log("info", "handshake sent", remote="peer-b", nonce="abc123")
    time.sleep(0.1)

    logger_mod._peer_id = "peer-b"
    log("info", "handshake received", remote="peer-a", nonce="abc123")
    log("info", "handshake ack sent", remote="peer-a", rtt_ms=12.4)
    time.sleep(0.1)

    logger_mod._peer_id = "peer-a"
    log("info", "handshake complete", remote="peer-b", rtt_ms=12.4)
    time.sleep(0.1)

    # --- Data exchange ---
    for i in range(5):
        peer = random.choice(["peer-a", "peer-b"])
        logger_mod._peer_id = peer
        other = "peer-b" if peer == "peer-a" else "peer-a"
        log("info", "data block sent", remote=other, block=i, size_kb=random.randint(1, 100))
        time.sleep(0.05)

    # --- Error scenario ---
    logger_mod._peer_id = "peer-a"
    log("error", "connection timeout", remote="peer-b", rtt_ms=5000, retries=3)
    time.sleep(0.1)

    logger_mod._peer_id = "peer-b"
    log("warn", "peer unreachable", remote="peer-a", last_seen_ago_ms=5200)

    # Give the background thread time to flush all events
    time.sleep(3)

    # --- Query the logs ---
    logq = [sys.executable, "-m", "p2plog.cli", "--db", db_path]

    def _run(label: str, args: list[str]) -> None:
        print("\n" + "=" * 60)
        print(f"$ {label}")
        print("=" * 60)
        sys.stdout.flush()
        subprocess.run(logq + args)
        sys.stdout.flush()

    _run("logq --format table startups", ["--format", "table", "startups"])
    _run("logq --format table peers", ["--format", "table", "peers"])
    _run("logq --format table tail -n 8", ["--format", "table", "tail", "-n", "8"])
    _run("logq query --level error  (TOON format)", ["query", "--level", "error"])
    _run("logq tail -n 5  (TOON format)", ["tail", "-n", "5"])


if __name__ == "__main__":
    main()
