#!/usr/bin/env python3
"""Serve the Digital Brain Research partition over a read-only loopback HTTP server.

Purpose:
    Expose a live, read-only local web view and JSON search API for ~/DigitalBrain/research/brain.sqlite
    on loopback (127.0.0.1 or ::1) only. Never opens or serves the Personal partition.

Usage Examples:
    python3 scripts/brain_web.py
    python3 scripts/brain_web.py --root ~/DigitalBrain --host 127.0.0.1 --port 18775

Key Input Dependencies:
    Python standard library (argparse, contextlib, http, ipaddress, json, pathlib, socket, sqlite3,
    urllib.parse), sibling modules brain.py and render.py, and shared knowledge_search.py and knowledge_store.py.

Key Functions:
    validate_loopback() - Verify that the bind host is a loopback IP address.
    open_research_ro() - Open research/brain.sqlite strictly read-only and verify its partition.
    _parse_limit() - Parse and clamp the search result limit between 1 and 50.
    BrainWebHandler.log_message() - Silence default stderr HTTP request logging.
    BrainWebHandler._send_bytes() - Send status, security headers, and optional response body.
    BrainWebHandler._send_json() - Serialize a JSON payload and send it with security headers.
    BrainWebHandler._method_not_allowed() - Reject mutating HTTP methods with 405 Method Not Allowed.
    BrainWebHandler._serve_page() - Render and serve the live Research HTML page.
    BrainWebHandler._serve_search() - Run a search in the chosen mode and return JSON hits.
    BrainWebHandler._serve_item() - Return one Research record as JSON or 404 if missing/rejected.
    BrainWebHandler._dispatch() - Route GET and HEAD requests to the matching endpoint.
    BrainWebHandler.do_GET() - Handle HTTP GET requests.
    BrainWebHandler.do_HEAD() - Handle HTTP HEAD requests.
    BrainWebHandler.do_POST() - Reject POST requests with 405.
    BrainWebHandler.do_PUT() - Reject PUT requests with 405.
    BrainWebHandler.do_DELETE() - Reject DELETE requests with 405.
    BrainWebHandler.do_PATCH() - Reject PATCH requests with 405.
    create_server() - Build a loopback-only ThreadingHTTPServer bound to the Research store.
    _parse_args() - Parse CLI arguments for host, port, and library root.
    main() - Run the read-only loopback server until interrupted.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import socket
import sqlite3
import sys
from contextlib import closing
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain
import knowledge_search
import knowledge_store
import render

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18775
DEFAULT_LIMIT = 20
MAX_LIMIT = 50
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Cache-Control", "no-store"),
)


# Refuse non-loopback addresses and hostnames so the server never binds to a LAN or public interface.
def validate_loopback(host: str) -> str:
    """Verify that the bind host is a loopback IP address.

    Args:
        host: Host IP string such as '127.0.0.1' or '::1'.

    Returns:
        Normalized loopback IP string.
    """
    try:
        addr = ipaddress.ip_address(host)
    except ValueError as error:
        raise ValueError(f"host must be a loopback IP address: {host}") from error
    if not addr.is_loopback:
        raise ValueError(f"refusing non-loopback bind host: {host}")
    return str(addr)


# Opens SQLite in URI ?mode=ro and verifies stored partition metadata before returning the connection.
def open_research_ro(root: Path) -> sqlite3.Connection:
    """Open research/brain.sqlite strictly read-only and verify its partition.

    Args:
        root: Digital Brain library root directory.

    Returns:
        Read-only sqlite3.Connection with Row factory.
    """
    if root.is_symlink():
        raise ValueError("library paths must not be symlinks")
    return knowledge_store.open_db_at(root / "research" / "brain.sqlite", "research", read_only=True)


def _parse_limit(params: dict[str, list[str]]) -> int:
    """Parse and clamp the search limit query parameter between 1 and 50.

    Args:
        params: Parsed query string dictionary.

    Returns:
        Integer limit in [1, 50].
    """
    raw = params.get("limit", [str(DEFAULT_LIMIT)])[0]
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_LIMIT
    return max(1, min(MAX_LIMIT, value))


# Request handler serving read-only Research HTML and JSON endpoints with strict security headers.
class BrainWebHandler(BaseHTTPRequestHandler):
    """Serve read-only Digital Brain Research endpoints over loopback HTTP."""

    brain_root: Path = Path.home() / "DigitalBrain"

    def log_message(self, _format: str, *_args: object) -> None:
        """Silence default HTTP server stderr logging."""
        return None

    # Every response carries nosniff, DENY framing, no-referrer, and no-store cache headers.
    def _send_bytes(self, status: HTTPStatus, content_type: str, body: bytes, head_only: bool = False) -> None:
        """Send an HTTP response with mandatory security headers.

        Args:
            status: HTTP status code.
            content_type: Response MIME type and charset.
            body: Encoded response body bytes.
            head_only: When True, omit body bytes for HEAD requests.
        """
        self.send_response(status.value)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for header, value in SECURITY_HEADERS:
            self.send_header(header, value)
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _send_json(self, status: HTTPStatus, payload: object, head_only: bool = False) -> None:
        """Serialize a JSON payload and send it with security headers.

        Args:
            status: HTTP status code.
            payload: JSON-serializable object.
            head_only: When True, omit body bytes for HEAD requests.
        """
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", body, head_only=head_only)

    # Mutating HTTP methods are always rejected with 405 Method Not Allowed.
    def _method_not_allowed(self) -> None:
        """Reject non-GET/HEAD requests with 405 Method Not Allowed."""
        body = json.dumps({"error": "method not allowed"}).encode("utf-8")
        self.send_response(HTTPStatus.METHOD_NOT_ALLOWED.value)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for header, value in SECURITY_HEADERS:
            self.send_header(header, value)
        self.end_headers()
        self.wfile.write(body)

    # Renders the live HTML snapshot directly from research/brain.sqlite on each request.
    def _serve_page(self, head_only: bool = False) -> None:
        """Render and serve the live Research HTML page.

        Args:
            head_only: When True, omit body bytes for HEAD requests.
        """
        with closing(open_research_ro(self.brain_root)) as db:
            items = [brain.show(db, hit["id"]) for hit in brain.find(db, "")]
        html = render.build_page("research", items, brain.now()).encode("utf-8")
        self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html, head_only=head_only)

    # Validates explicit search mode and returns matching Research records or 400 on bad mode.
    def _serve_search(self, query_string: str, head_only: bool = False) -> None:
        """Execute keyword, phrase, semantic, or hybrid search against Research and return JSON hits.

        Args:
            query_string: Raw URL query string.
            head_only: When True, omit body bytes for HEAD requests.
        """
        params = parse_qs(query_string, keep_blank_values=True)
        query = params.get("q", [""])[0]
        mode = params.get("mode", ["hybrid"])[0]
        if mode not in knowledge_search.VALID_MODES:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid mode"}, head_only=head_only)
            return
        limit = _parse_limit(params)
        vdb_path = brain.vector_db_path(self.brain_root, "research")
        with closing(open_research_ro(self.brain_root)) as db:
            hits = knowledge_search.search(
                db, query, vector_db_path=vdb_path, model_dir=brain.DEFAULT_MODEL_DIR, mode=mode, partial=True,
            )[:limit]
            # An empty meaning search can hide plain word matches, so the page is told what Hybrid would show.
            words = knowledge_search.search(db, query, partial=True) if mode == "semantic" and not hits else []
        payload = {"query": query, "mode": mode, "count": len(hits), "results": hits, "word_matches": len(words),
                   "word_matches_partial": bool(words) and words[0]["match_type"] == "partial"}
        self._send_json(HTTPStatus.OK, payload, head_only=head_only)

    # Rejected or missing records both return 404 so rejected items are never exposed over HTTP.
    def _serve_item(self, raw_id: str, head_only: bool = False) -> None:
        """Return one Research record by ID or 404 when missing or rejected.

        Args:
            raw_id: URL-encoded record ID segment.
            head_only: When True, omit body bytes for HEAD requests.
        """
        item_id = unquote(raw_id)
        try:
            with closing(open_research_ro(self.brain_root)) as db:
                item = brain.show(db, item_id)
        except ValueError:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"}, head_only=head_only)
            return
        if item.get("status") == "rejected":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"}, head_only=head_only)
            return
        self._send_json(HTTPStatus.OK, item, head_only=head_only)

    # Route GET and HEAD requests across the four read-only endpoints.
    def _dispatch(self, head_only: bool = False) -> None:
        """Route GET and HEAD requests to the appropriate endpoint.

        Args:
            head_only: When True, omit response body bytes.
        """
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/healthz":
            self._send_json(HTTPStatus.OK, {"ok": True, "partition": "research"}, head_only=head_only)
        elif path == "/":
            self._serve_page(head_only=head_only)
        elif path == "/api/search":
            self._serve_search(parsed.query, head_only=head_only)
        elif path.startswith("/api/item/") and len(path) > len("/api/item/"):
            self._serve_item(path.removeprefix("/api/item/"), head_only=head_only)
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"}, head_only=head_only)

    def do_GET(self) -> None:
        """Handle HTTP GET requests."""
        self._dispatch(head_only=False)

    def do_HEAD(self) -> None:
        """Handle HTTP HEAD requests."""
        self._dispatch(head_only=True)

    def do_POST(self) -> None:
        """Reject HTTP POST requests with 405 Method Not Allowed."""
        self._method_not_allowed()

    def do_PUT(self) -> None:
        """Reject HTTP PUT requests with 405 Method Not Allowed."""
        self._method_not_allowed()

    def do_DELETE(self) -> None:
        """Reject HTTP DELETE requests with 405 Method Not Allowed."""
        self._method_not_allowed()

    def do_PATCH(self) -> None:
        """Reject HTTP PATCH requests with 405 Method Not Allowed."""
        self._method_not_allowed()


# Validates loopback host before creating and binding the HTTP server.
def create_server(root: Path, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    """Create a loopback-only ThreadingHTTPServer serving the Research partition.

    Args:
        root: Digital Brain library root directory.
        host: Loopback bind address ('127.0.0.1' or '::1').
        port: TCP port (0 for ephemeral port in tests).

    Returns:
        Configured ThreadingHTTPServer instance.
    """
    safe_host = validate_loopback(host)
    family = socket.AF_INET6 if ipaddress.ip_address(safe_host).version == 6 else socket.AF_INET
    handler_cls = type("BoundBrainWebHandler", (BrainWebHandler,), {"brain_root": root})
    server_cls = type("LoopbackBrainServer", (ThreadingHTTPServer,), {"address_family": family, "daemon_threads": True})
    return server_cls((safe_host, port), handler_cls)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line options for brain_web.

    Args:
        argv: Optional argument list; defaults to sys.argv[1:].

    Returns:
        Parsed argparse.Namespace.
    """
    parser = argparse.ArgumentParser(description="Read-only loopback web server for Digital Brain Research.")
    parser.add_argument("--root", type=Path, default=Path.home() / "DigitalBrain", help="Digital Brain root folder")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Loopback bind IP (127.0.0.1 or ::1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="TCP port to listen on")
    return parser.parse_args(argv)


# Re-exec into brain-venv when needed, then start the read-only loopback HTTP server.
def main(argv: list[str] | None = None) -> int:
    """Start the read-only loopback Digital Brain web server.

    Args:
        argv: Optional CLI argument list.

    Returns:
        Exit status code (0 on clean shutdown).
    """
    brain.maybe_reexec_venv()
    args = _parse_args(argv)
    server = create_server(args.root.expanduser(), host=args.host, port=args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
