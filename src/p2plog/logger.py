"""Client-side structured logger for p2plog.

Zero dependencies beyond stdlib. Ships events to the collector via HTTP POST
in a background thread. Always mirrors to stderr as a safety net.
"""
from __future__ import annotations

import atexit
import inspect
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

_LEVELS = ("debug", "info", "warn", "error")

_peer_id: str | None = None
_session_id: str | None = None
_collector_url: str | None = None
_queue: queue.Queue[dict[str, object] | None] = queue.Queue(maxsize=4096)
_thread: threading.Thread | None = None
_warned_unreachable: bool = False


def _git_info() -> dict[str, str | bool | None]:
    """Capture git revision info. Returns all-None if not in a git repo."""
    info: dict[str, str | bool | None] = {
        "git_commit": None,
        "git_short": None,
        "git_branch": None,
        "git_dirty": None,
    }
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).decode().strip()
        info["git_commit"] = commit
        info["git_short"] = commit[:7]
        info["git_branch"] = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).decode().strip()
        dirty = subprocess.call(
            ["git", "diff", "--quiet", "HEAD"],
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        info["git_dirty"] = dirty != 0
    except (subprocess.SubprocessError, FileNotFoundError, OSError):
        pass
    return info


def _send_worker() -> None:
    """Background thread: drain the queue and POST events to the collector."""
    global _warned_unreachable
    while True:
        item = _queue.get()
        if item is None:
            break
        url, event = item
        if url is None:
            continue
        try:
            body = json.dumps(event).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=5)
            _warned_unreachable = False
        except Exception:
            if not _warned_unreachable:
                print(
                    f"[p2plog] collector unreachable at {url}, "
                    "falling back to stderr only",
                    file=sys.stderr,
                )
                _warned_unreachable = True


def _build_event(
    level: str,
    msg: str,
    caller_frame: int,
    **fields: object,
) -> dict[str, object]:
    """Build an event dict with auto-captured caller info."""
    frame = inspect.stack()[caller_frame]
    return {
        "ts": time.time(),
        "peer": _peer_id,
        "session": _session_id,
        "level": level,
        "file": frame.filename,
        "line": frame.lineno,
        "func": frame.function,
        "msg": msg,
        "fields": fields,
    }


def _emit(event: dict[str, object]) -> None:
    """Enqueue event and mirror to stderr."""
    ts = event["ts"]
    lvl = event["level"]
    msg = event["msg"]
    peer = event["peer"]
    print(f"[{ts:.3f}] [{lvl}] [{peer}] {msg}", file=sys.stderr)
    try:
        _queue.put_nowait((_collector_url, event))
    except queue.Full:
        print("[p2plog] queue full, dropping event", file=sys.stderr)


def init_logging(peer_id: str, collector: str) -> None:
    """Initialize the logger for this peer.

    Args:
        peer_id: Unique identifier for this peer (e.g. "peer-a").
        collector: Base URL of the collector (e.g. "http://192.168.1.10:8765").
    """
    global _peer_id, _session_id, _collector_url, _thread

    _peer_id = peer_id
    _session_id = f"{time.time():.6f}-{os.getpid()}"
    _collector_url = collector.rstrip("/") + "/log"

    if _thread is None:
        _thread = threading.Thread(target=_send_worker, daemon=True)
        _thread.start()
        atexit.register(_shutdown)

    # Emit startup banner
    git = _git_info()
    startup_fields = {
        **git,
        "cwd": os.getcwd(),
        "argv": sys.argv,
        "pid": os.getpid(),
        "python_version": sys.version,
        "hostname": socket.gethostname(),
    }
    event = _build_event("info", "peer_startup", caller_frame=2, **startup_fields)
    _emit(event)


def log(level: str, msg: str, **fields: object) -> None:
    """Log a structured event.

    Args:
        level: One of debug, info, warn, error.
        msg: Human-readable message.
        **fields: Arbitrary key-value pairs stored as JSON.
    """
    if _peer_id is None:
        print("[p2plog] log() called before init_logging()", file=sys.stderr)
        return
    if level not in _LEVELS:
        print(f"[p2plog] unknown level {level!r}, using 'info'", file=sys.stderr)
        level = "info"
    event = _build_event(level, msg, caller_frame=2, **fields)
    _emit(event)


def _shutdown() -> None:
    """Flush the queue on interpreter exit."""
    _queue.put(None)
    if _thread is not None:
        _thread.join(timeout=3)
