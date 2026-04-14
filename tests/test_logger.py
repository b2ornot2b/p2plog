from __future__ import annotations

import json
import os
import queue
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import p2plog.logger as logger_mod
from p2plog import init_logging, log


def _reset_logger() -> None:
    """Reset module-level state between tests."""
    logger_mod._peer_id = None
    logger_mod._session_id = None
    logger_mod._collector_url = None
    logger_mod._warned_unreachable = False
    # Drain the queue
    while True:
        try:
            logger_mod._queue.get_nowait()
        except queue.Empty:
            break


def _get_event() -> dict[str, object]:
    """Get an event from the queue, unpacking the (url, event) tuple."""
    item = logger_mod._queue.get(timeout=1)
    return item[1]  # (url, event) -> event


class _FakeCollector(BaseHTTPRequestHandler):
    received: list[dict] = []

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        _FakeCollector.received.append(body)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args: object) -> None:
        pass  # suppress stderr noise


def test_log_event_shape() -> None:
    """log() should produce an event with the right keys and caller info."""
    _reset_logger()
    with mock.patch("p2plog.logger.urllib.request.urlopen"):
        init_logging(peer_id="test-peer", collector="http://localhost:9999")

    startup = _get_event()
    assert startup["msg"] == "peer_startup"
    assert startup["peer"] == "test-peer"
    assert "git_commit" in startup["fields"]
    assert "pid" in startup["fields"]

    log("info", "test message", foo="bar", count=42)
    event = _get_event()

    assert event["level"] == "info"
    assert event["msg"] == "test message"
    assert event["peer"] == "test-peer"
    assert event["fields"]["foo"] == "bar"
    assert event["fields"]["count"] == 42
    assert isinstance(event["ts"], float)
    assert event["session"] is not None


def test_caller_info_points_to_caller() -> None:
    """file/line/func should point to the caller of log(), not logger internals."""
    _reset_logger()
    with mock.patch("p2plog.logger.urllib.request.urlopen"):
        init_logging(peer_id="test-peer", collector="http://localhost:9999")
    _get_event()  # drain startup

    log("info", "check caller")
    event = _get_event()

    assert event["file"] == __file__
    assert event["func"] == "test_caller_info_points_to_caller"
    assert isinstance(event["line"], int)


def test_startup_banner_git_fields() -> None:
    """Startup banner should include git info (may be None in CI)."""
    _reset_logger()
    with mock.patch("p2plog.logger.urllib.request.urlopen"):
        init_logging(peer_id="git-test", collector="http://localhost:9999")

    event = _get_event()
    assert event["msg"] == "peer_startup"
    fields = event["fields"]
    for key in ("git_commit", "git_short", "git_branch", "git_dirty"):
        assert key in fields
    assert "python_version" in fields
    assert "pid" in fields
    assert "cwd" in fields
    assert fields["pid"] == os.getpid()


def test_queue_full_does_not_crash() -> None:
    """When the queue is full, events are dropped with a stderr warning."""
    _reset_logger()
    original_queue = logger_mod._queue
    logger_mod._queue = queue.Queue(maxsize=1)
    try:
        with mock.patch("p2plog.logger.urllib.request.urlopen"):
            init_logging(peer_id="full-test", collector="http://localhost:9999")
        logger_mod._queue.get(timeout=1)  # drain startup
        logger_mod._queue.put(("url", {"dummy": True}))
        log("info", "should be dropped")  # should not raise
    finally:
        logger_mod._queue = original_queue


def test_log_before_init() -> None:
    """log() before init_logging() should warn, not crash."""
    _reset_logger()
    log("info", "too early")


def test_unknown_level() -> None:
    """Unknown level should fallback to 'info', not crash."""
    _reset_logger()
    with mock.patch("p2plog.logger.urllib.request.urlopen"):
        init_logging(peer_id="lvl-test", collector="http://localhost:9999")
    _get_event()  # drain startup
    log("critical", "bad level")
    event = _get_event()
    assert event["level"] == "info"


def test_real_http_delivery() -> None:
    """Events actually arrive at a real HTTP server."""
    _reset_logger()
    _FakeCollector.received = []

    server = HTTPServer(("127.0.0.1", 0), _FakeCollector)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever)
    t.daemon = True
    t.start()

    try:
        init_logging(peer_id="http-test", collector=f"http://127.0.0.1:{port}")
        log("info", "delivered", x=1)
        import time
        time.sleep(1)
    finally:
        server.shutdown()

    assert len(_FakeCollector.received) >= 2
    msgs = [e["msg"] for e in _FakeCollector.received]
    assert "peer_startup" in msgs
    assert "delivered" in msgs
