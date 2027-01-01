#!/usr/bin/env python3
"""Pass approved model requests to the provider, and nothing else.

Purpose:
    The only way from the sandbox to the model provider. It listens inside this computer only. For each request it
    checks a pass, runs request_checker.py, drops every header the agent sent, adds the real key and sends the
    clean copy on. If it stops, nothing gets through. Rehearsal only: not yet approved for a real key.

Usage Examples:
    python3 scripts/model_relay.py --port 18080 --provider https://api.example.com < TWO_LINES
    python3 scripts/model_relay.py --port 18085 --provider http://127.0.0.1:18001 --local-model < TWO_LINES
    python3 tests/test_model_relay.py    (runs this file's tests)

Key Input Dependencies:
    - Standard input, two lines: the pass that requests must show, then the provider's key. They are never read from
      the command line or the environment, where other programs could see them
    - scripts/request_checker.py, in the same folder: the decision, the limits and the only headers that may be sent
    - Python standard library only

Output:
    One line for each request: the time, the decision and a short reason. Never a header, an address or any content.

Key Functions:
    say() - Write one UTC decision line under a lock so concurrent threads never mix output.
    request_id() - Return a sanitized caller X-Request-Id or a fresh 12-char hex correlation ID.
    provider_address() - Check the provider's address.
    Relay.__init__() - Keep the settings and start listening on this computer only.
    Relay.process_request() - Take a connection only while there is room.
    Relay.process_request_thread() - Handle one connection, then make room for the next.
    Handler.log_message() - Write nothing, because the default line would show the address.
    Handler.answer() - Send a short answer of our own, and log the decision.
    Handler.send_error() - Refuse a request the library itself couldn't read, in our own words.
    Handler.header() - Read a header that must appear exactly once.
    Handler.read_body() - Read an exact body length within a total wall-clock deadline.
    Handler.read_request() - Check the pass and the headers, then read the body.
    Handler.handle_any() - Decide on one request, and send it on only when every check passes.
    Handler.forward() - Send the clean copy to the provider and pass its answer back.
    main() - Read the pass and the key, then serve until stopped.
"""
from __future__ import annotations

import argparse
import contextlib
import hmac
import http.client
import http.server
import re
import socket
import sys
import threading
import time
import uuid
from collections.abc import Collection
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import request_checker as checker  # noqa: E402

WAIT = 120  # seconds of silence before giving up on an answer
IDLE = 10  # seconds a caller may be silent while sending its request
REQUEST_DEADLINE = 15.0  # total wall-clock seconds to finish sending headers and body
STREAM_DEADLINE = 300.0  # total wall-clock seconds to receive and forward one answer
MAX_REPLY = 8 * 1024 * 1024
AT_ONCE, CONNECTIONS = 4, 16  # requests being answered, and open connections. More are closed at once
REPLY_TYPES = ("application/json", "text/event-stream")
STATUS = {"wrong_pass": 401, "busy": 503, "timed_out": 408, "checker_error": 500, "provider_failed": 502, "provider_refused": 502}
LOG_LOCK = threading.Lock()
REQ_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


def say(event: str) -> None:
    """Write one UTC decision line under a lock so concurrent threads never interleave.

    Args:
        event: The decision text, such as 'req=<id> SENT' or 'req=<id> REFUSED wrong_pass'.
    """
    with LOG_LOCK:
        print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {event}", flush=True)


# Accepts only a strict alphanumeric correlation token so untrusted header bytes never reach logs.
def request_id(headers: Any) -> str:
    """Return a sanitized caller X-Request-Id or a fresh 12-char hex correlation ID.

    Args:
        headers: HTTPMessage headers from the incoming request.

    Returns:
        Safe ASCII correlation identifier.
    """
    vals = headers.get_all("X-Request-Id") or [] if headers else []
    if len(vals) == 1 and REQ_ID_RE.fullmatch(vals[0].strip()):
        return vals[0].strip()
    return uuid.uuid4().hex[:12]


def provider_address(text: str) -> tuple[bool, str, int]:
    """Check the provider's address. Without HTTPS the key could be read on the way, so that is only for this computer.

    Args:
        text: The address, such as https://api.example.com, with no path.

    Returns:
        Whether to use HTTPS, the host and the port.

    Raises:
        ValueError: When the address isn't acceptable.
    """
    parts = urlsplit(text)
    secure = parts.scheme == "https"
    if not parts.hostname or parts.path or parts.query or parts.fragment or parts.username is not None:
        raise ValueError("give only https:// and a host name")
    if not secure and (parts.scheme, parts.hostname) != ("http", "127.0.0.1"):
        raise ValueError("the provider must use https")
    return secure, parts.hostname, parts.port or (443 if secure else 80)


# The key lives only in this object's memory. It is never printed or logged.
class Relay(http.server.ThreadingHTTPServer):
    """The listening server and its settings."""

    daemon_threads = True

    # Rejects unsafe credentials or non-loopback plain HTTP before opening the listening socket.
    def __init__(
        self,
        port: int,
        provider: str,
        entry_pass: str,
        key: str,
        models: Collection[str] | None = None,
        local_model: bool = False,
    ) -> None:
        """Keep the settings and start listening on this computer only.

        Args:
            port: The port to listen on, or 0 for any free one.
            provider: The provider's address.
            entry_pass: What a request must show in its Authorization header.
            key: The provider's key.
            models: Optional allowed model names. Defaults to request_checker.ALLOWED_MODELS.
            local_model: True only when started with --local-model for a local 127.0.0.1 backend.

        Raises:
            ValueError: When the pass or the key is missing or the same, or the address isn't acceptable.
        """
        if len(entry_pass) < 16 or not key or entry_pass == key or not all(33 <= ord(c) <= 126 for c in entry_pass + key):
            raise ValueError("needs a pass of 16 or more characters and a different key, with no spaces or odd characters")
        self.secure, self.host, self.provider_port = provider_address(provider)
        self.entry_pass, self.key = entry_pass, key
        self.models = frozenset(checker.ALLOWED_MODELS if models is None else models)
        if not self.models:
            raise ValueError("needs at least one allowed model name")
        # Higher daily limits apply only when explicitly flagged AND verified plain-HTTP loopback.
        self.local_model = (local_model is True) and (not self.secure) and (self.host == "127.0.0.1")
        self.allowance = checker.Allowance(limits=checker.limits_for("local" if self.local_model else "remote"))
        self.places, self.room = threading.BoundedSemaphore(AT_ONCE), threading.BoundedSemaphore(CONNECTIONS)
        super().__init__(("127.0.0.1", port), Handler)

    # Each connection costs this computer a thread, so the limit has to come before the thread is made.
    def process_request(self, request: socket.socket, client_address: tuple) -> None:
        """Take a connection only while there is room.

        Args:
            request: The new connection.
            client_address: Where it came from.
        """
        if not self.room.acquire(blocking=False):
            say("REFUSED too_many_connections")
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except Exception:  # no thread was made, so nothing else will make room
            self.room.release()
            raise

    def process_request_thread(self, request: socket.socket, client_address: tuple) -> None:
        """Handle one connection, then make room for the next.

        Args:
            request: The connection.
            client_address: Where it came from.
        """
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.room.release()


# The standard library reads the request line and headers. Everything after that is refused unless it is expected.
class Handler(http.server.BaseHTTPRequestHandler):
    """Handle one request from the sandbox."""

    server: Relay
    timeout = IDLE
    server_version, sys_version = "relay", ""

    def log_message(self, *_: object) -> None:
        """Write nothing, because the default line would show the address."""

    # Suppresses broken-pipe errors so a caller that disconnects early doesn't clutter the relay log.
    def answer(self, reason: str) -> None:
        """Send a short answer of our own, and log the decision.

        Args:
            reason: The reason code. It never holds content from the request.
        """
        rid = getattr(self, "req_id", "") or request_id(getattr(self, "headers", None))
        say(f"req={rid} REFUSED {reason}")
        body = f'{{"error":"{reason}"}}'.encode()
        with contextlib.suppress(OSError):
            if getattr(self, "request_version", None) == "HTTP/0.9":
                self.request_version = self.protocol_version
            self.send_response(STATUS.get(reason, 429 if reason.startswith("too_m") else 400))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Relay-Request-Id", rid)
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        self.close_connection = True

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Refuse a request the library itself couldn't read, in our own words.

        Args:
            code: The library's status. Not used.
            message: The library's reason. Left out, because it can repeat part of the request.
            explain: The library's longer reason. Left out too.
        """
        self.answer("bad_request")

    def header(self, name: str) -> str:
        """Read a header that must appear exactly once. Two copies could be read differently by two programs.

        Args:
            name: The header's name.

        Returns:
            Its value.

        Raises:
            checker.Refused: When it is missing or repeated.
        """
        values = self.headers.get_all(name) or []
        checker.need(len(values) == 1, "bad_header")
        return values[0]

    # Reading in chunks against a total deadline prevents slow-body trickling from holding a slot open.
    def read_body(self, total: int, deadline: float) -> bytes:
        """Read an exact body length within a total wall-clock deadline.

        Args:
            total: Expected number of bytes from Content-Length.
            deadline: Monotonic timestamp after which reading stops.

        Returns:
            The full body bytes.

        Raises:
            checker.Refused: With 'timed_out' or 'cut_short' when the body does not arrive in time.
        """
        chunks, got = [], 0
        while got < total:
            left = deadline - time.monotonic()
            checker.need(left > 0, "timed_out")
            self.connection.settimeout(min(IDLE, left))
            try:
                piece = self.rfile.read1(min(65536, total - got))
            except socket.timeout:
                raise checker.Refused("timed_out")
            if not piece:
                break
            chunks.append(piece)
            got += len(piece)
        checker.need(got == total, "cut_short")
        return b"".join(chunks)

    # A pass that is wrong, missing or given twice stops everything else.
    def read_request(self) -> bytes:
        """Check the pass and the headers, then read the body. The pass comes first, so a stranger learns nothing else.

        Returns:
            The body.

        Raises:
            checker.Refused: With the reason, when something isn't as expected.
        """
        deadline = time.monotonic() + REQUEST_DEADLINE
        shown = (self.headers.get_all("Authorization") or [""])
        right = hmac.compare_digest(shown[0].encode("utf-8", "replace"), f"Bearer {self.server.entry_pass}".encode())
        checker.need(len(shown) == 1 and right, "wrong_pass")
        checker.need("Transfer-Encoding" not in self.headers and "Content-Encoding" not in self.headers, "bad_header")
        size = self.header("Content-Length")
        checker.need(size.isascii() and size.isdigit() and len(size) < 10, "bad_header")
        checker.need(int(size) <= checker.MAX_BYTES, "too_big")
        return self.read_body(int(size), deadline)

    # Any surprise ends in a refusal. Only a clean copy from the checker is ever sent on.
    def handle_any(self) -> None:
        """Decide on one request, and send it on only when every check passes."""
        self.req_id = request_id(self.headers)
        if not self.server.places.acquire(blocking=False):
            return self.answer("busy")
        try:
            body = self.read_request()
            good, result = checker.check(self.command, self.path, self.header("Content-Type"), body, models=self.server.models)
            checker.need(good, str(result))
            good, reason = self.server.allowance.take(result, time.monotonic())
            checker.need(good, reason)
        except checker.Refused as error:
            return self.answer(str(error))
        except Exception:
            return self.answer("checker_error")
        else:
            self.forward(result)
        finally:
            self.server.places.release()

    do_POST = do_GET = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = handle_any

    # http.client ignores proxy settings and never follows a redirect, so the key goes to one address only.
    def forward(self, body: bytes) -> None:
        """Send the clean copy to the provider and pass its answer back.

        Args:
            body: The clean copy from the checker.
        """
        kind = http.client.HTTPSConnection if self.server.secure else http.client.HTTPConnection
        deadline = time.monotonic() + STREAM_DEADLINE
        self.connection.settimeout(WAIT)
        link, begun = kind(self.server.host, self.server.provider_port, timeout=WAIT), False
        try:
            link.request(checker.METHOD, checker.PATH, body, {**checker.SEND_HEADERS, "Authorization": f"Bearer {self.server.key}"})
            reply = link.getresponse()
            form = (reply.getheader("Content-Type") or "").split(";")[0].strip().lower()
            size = reply.length  # None when the provider doesn't say, as with a streamed answer
            if reply.status != 200 or form not in REPLY_TYPES or (size or 0) > MAX_REPLY:
                return self.answer("provider_refused")  # its own text is left out, because it could repeat part of the key
            say(f"req={self.req_id} SENT")
            begun = True
            self.send_response(200)
            self.send_header("Content-Type", form)
            self.send_header("X-Relay-Request-Id", self.req_id.replace("\r", "").replace("\n", ""))
            if size is not None:
                self.send_header("Content-Length", str(size))  # so the agent can tell when an answer was cut short
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection, passed = True, 0
            while passed < MAX_REPLY and time.monotonic() < deadline:
                piece = reply.read1(min(65536, MAX_REPLY - passed))
                if not piece:
                    break
                passed += len(piece)
                self.wfile.write(piece)
            if passed >= MAX_REPLY and reply.read1(1):
                say("TRUNCATED max_reply")
        except (OSError, http.client.HTTPException):
            if not begun:
                self.answer("provider_failed")
        finally:
            link.close()


# The first line it prints says it is ready, so a test or a start script knows when to begin.
def main() -> int:
    """Read the pass and the key, then serve until stopped.

    Returns:
        0 when stopped by the owner, 2 when it couldn't start.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--provider", required=True, help="such as https://api.example.com")
    parser.add_argument("--model", action="append", default=None, help="allowed model name (may be repeated)")
    parser.add_argument("--local-model", action="store_true", help="enable higher daily limits for a verified local 127.0.0.1 model backend")
    args = parser.parse_args()
    try:
        relay = Relay(
            args.port,
            args.provider,
            sys.stdin.readline().strip(),
            sys.stdin.readline().strip(),
            models=args.model,
            local_model=args.local_model,
        )
    except (ValueError, OSError, OverflowError) as error:
        print(f"Not started: {error}")
        return 2
    print(f"READY {relay.server_port}", flush=True)
    try:
        relay.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        relay.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
