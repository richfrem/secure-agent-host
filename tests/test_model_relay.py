#!/usr/bin/env python3
"""Test the model relay alone, with a stand-in provider on this computer.

Purpose:
    Proves that scripts/model_relay.py sends on only clean requests that show the right pass, that nothing else the
    agent sends reaches the provider, and that the real key never comes back in an answer or the log.

Usage Examples:
    python3 tests/test_model_relay.py

Key Input Dependencies:
    - scripts/model_relay.py and scripts/request_checker.py
    - Python standard library only. The pass and the key are made up

Key Functions:
    Provider.__init__() - Start a stand-in provider that keeps every request.
    RelayTest.setUp() - Start a provider and a relay.
    RelayTest.start() - Start a relay that is stopped after the test.
    RelayTest.ask() - Send one raw request to the relay.
    RelayTest.refused() - Check that a request is refused and never reaches the provider.
    RelayTest.test_a_clean_request_gets_an_answer() - The provider gets the key and fixed headers, and the answer comes back.
    RelayTest.test_a_key_the_agent_brings_never_arrives() - A wrong or second pass is refused, and other headers are dropped.
    RelayTest.test_unclear_requests_are_refused() - Odd headers, sizes, addresses and methods are refused.
    RelayTest.test_the_checker_decides() - A field the checker doesn't know is refused.
    RelayTest.test_the_limits_count() - Requests over the limit are refused.
    RelayTest.test_local_model_limit_selection_and_isolation() - Local limits require --local-model and 127.0.0.1 HTTP, and agent inputs cannot switch limits.
    RelayTest.test_provider_errors_hide_the_key() - A redirect or an error that repeats the key isn't passed on.
    RelayTest.test_no_provider_means_no_answer() - A provider that is off gives a clear refusal.
    RelayTest.test_idle_connections_are_limited() - Extra connections are closed at once, and room comes back.
    RelayTest.test_slow_body_trickle_times_out() - A slow-body trickle hits the total request deadline and frees the slot.
    RelayTest.test_custom_model_is_accepted() - A relay configured with a custom model name allows only that model.
    RelayTest.test_the_log_holds_no_content() - The log shows decisions only.
    RelayTest.test_unsafe_settings_do_not_start() - Plain HTTP to another computer, and a missing key or pass, are refused.
    RelayTest.test_only_this_computer_can_connect() - It listens on the loopback address only.
"""
from __future__ import annotations

import contextlib
import http.server
import io
import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import model_relay  # noqa: E402

PASS, KEY = "made-up-pass-0123456789", "made-up-provider-key"
BODY = {"model": "tiny", "messages": [{"role": "user", "content": "private question"}]}


# It keeps what really arrived, so a test never relies on what the relay says.
class Provider(http.server.ThreadingHTTPServer):
    """A stand-in provider."""

    # The provider runs in a background thread, so a test can send requests meanwhile.
    def __init__(self) -> None:
        """Start a stand-in provider that keeps every request."""
        self.got: list[dict] = []
        self.reply = (200, {"Content-Type": "application/json"}, b'{"answer":"Paris"}')

        outer = self

        # Written inside, so it can reach the list above.
        class Answer(http.server.BaseHTTPRequestHandler):
            """Keep the request, then send the chosen reply."""

            def do_POST(self) -> None:
                """Keep the request, then send the chosen reply."""
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.got.append({"path": self.path, "headers": dict(self.headers.items()), "body": body})
                self.send_response(outer.reply[0])
                for name, value in outer.reply[1].items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(outer.reply[2])

            def log_message(self, *_: object) -> None:
                """Write nothing."""
        super().__init__(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()


# The log is caught in memory, so the last test can search it.
class RelayTest(unittest.TestCase):
    """Real requests to a real relay."""

    def setUp(self) -> None:
        """Start a provider and a relay."""
        self.log = io.StringIO()
        catch = contextlib.redirect_stdout(self.log)
        catch.__enter__()
        self.addCleanup(catch.__exit__, None, None, None)
        self.provider = Provider()
        self.addCleanup(self.provider.server_close)
        self.addCleanup(self.provider.shutdown)
        self.relay = self.start(f"http://127.0.0.1:{self.provider.server_port}")

    def start(self, provider: str, local_model: bool = False) -> model_relay.Relay:
        """Start a relay that is stopped after the test.

        Args:
            provider: The provider's address.
            local_model: Whether to pass local_model=True to Relay.

        Returns:
            The running relay.
        """
        relay = model_relay.Relay(0, provider, PASS, KEY, local_model=local_model)
        threading.Thread(target=relay.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(relay.server_close)
        self.addCleanup(relay.shutdown)
        return relay

    # A raw socket, because a normal HTTP library would tidy up the odd requests first.
    def ask(self, *headers: str, body: dict | None = None, first: str = "POST /v1/chat/completions HTTP/1.1", entry: str = f"Bearer {PASS}",
            size: bool = True) -> tuple[int, str]:
        """Send one raw request to the relay.

        Args:
            *headers: Extra header lines.
            body: The JSON to send. The default is a normal question.
            first: The request line.
            entry: The Authorization value, or "" for none.
            size: Whether to add the Content-Length header.

        Returns:
            The status and everything after the headers.
        """
        data = json.dumps(BODY if body is None else body).encode()
        lines = [first, "Host: x", *([f"Authorization: {entry}"] if entry else []), *([f"Content-Length: {len(data)}"] if size else []), *headers]
        if not any(line.lower().startswith("content-type") for line in headers):
            lines.append("Content-Type: application/json")
        with socket.create_connection(("127.0.0.1", self.relay.server_port), 10) as link:
            link.sendall("\r\n".join(lines).encode() + b"\r\n\r\n" + data)
            link.shutdown(socket.SHUT_WR)
            answer = b""
            with contextlib.suppress(ConnectionResetError):  # a refusal can close before the body is read
                while piece := link.recv(65536):
                    answer += piece
        self.assertNotIn(KEY.encode(), answer)
        head, _, rest = answer.decode().partition("\r\n\r\n")
        return int(head.split()[1]), rest

    def refused(self, status: int, reason: str, *headers: str, **options: object) -> None:
        """Check that a request is refused and never reaches the provider.

        Args:
            status: The expected status.
            reason: The expected reason code.
            *headers: Extra header lines.
            **options: Anything else ask() takes.
        """
        before = len(self.provider.got)
        code, text = self.ask(*headers, **options)
        self.assertEqual((code, json.loads(text)), (status, {"error": reason}))
        self.assertEqual(len(self.provider.got), before)

    def test_a_clean_request_gets_an_answer(self) -> None:
        """The provider gets the key and fixed headers, and the answer comes back."""
        self.assertEqual(self.ask(), (200, '{"answer":"Paris"}'))
        self.provider.reply = (200, {"Content-Type": "application/json", "Content-Length": "2"}, b"{}")
        self.assertEqual(self.ask(), (200, "{}"))
        self.provider.reply = (200, {"Content-Type": "text/event-stream; charset=utf-8"}, b"data: one\n\ndata: two\n\n")
        self.assertEqual(self.ask(body={**BODY, "stream": True}), (200, "data: one\n\ndata: two\n\n"))
        got = self.provider.got[0]
        self.assertEqual((got["path"], got["headers"]["Authorization"]), ("/v1/chat/completions", f"Bearer {KEY}"))
        self.assertEqual(json.loads(got["body"])["messages"], BODY["messages"])

    def test_a_key_the_agent_brings_never_arrives(self) -> None:
        """A wrong or second pass is refused, and other headers are dropped."""
        for entry in ("", "Bearer attacker", f"Bearer {PASS}x", PASS, f"Bearer {KEY}"):
            self.refused(401, "wrong_pass", entry=entry)
        self.refused(401, "wrong_pass", "Authorization: Bearer attacker")
        self.assertEqual(self.ask("x-api-key: attacker", "anthropic-beta: web", "Cookie: attacker", "Proxy-Authorization: attacker")[0], 200)
        got = self.provider.got[0]
        self.assertNotIn("attacker", str(got))
        self.assertNotIn(PASS, str(got))
        self.assertLessEqual({name.lower() for name in got["headers"]},
                             {"host", "accept-encoding", "content-length", "content-type", "accept", "authorization"})

    # Each row is something two programs could read in different ways.
    def test_unclear_requests_are_refused(self) -> None:
        """Odd headers, sizes, addresses and methods are refused."""
        for extra in ("Transfer-Encoding: chunked", "Content-Encoding: gzip", "Content-Length: 5", "Content-Type: text/plain\r\nContent-Type: application/json"):
            self.refused(400, "bad_header", extra)
        for size in ("-1", "+5", "1e3", "9999999999"):
            self.refused(400, "bad_header", f"Content-Length: {size}", size=False)
        self.refused(400, "too_big", "Content-Length: 262145", size=False)
        self.refused(400, "cut_short", "Content-Length: 5000", size=False)
        for first in ("GET /v1/chat/completions HTTP/1.1", "DELETE /v1/chat/completions HTTP/1.1", "POST /v1/files HTTP/1.1",
                      "POST /v1/chat/completions?x=1 HTTP/1.1", "POST http://elsewhere/v1/chat/completions HTTP/1.1"):
            self.refused(400, "wrong_address", first=first)

        for first in ("TRACE /v1/chat/completions HTTP/1.1", "FOO /secret HTTP/1.1", "POST /v1/chat/completions HTTP/9.9"):
            self.refused(400, "bad_request", first=first)

    def test_the_checker_decides(self) -> None:
        """A field the checker doesn't know is refused."""
        self.refused(400, "unknown_field", body={**BODY, "mcp_servers": []})

    def test_the_limits_count(self) -> None:
        """Requests over the limit are refused."""
        for _ in range(model_relay.checker.PER_MINUTE):
            self.assertEqual(self.ask()[0], 200)
        self.refused(429, "too_many_this_minute")

    # Proves local_model=True raises daily limits only on verified loopback HTTP, and never from HTTP requests.
    def test_local_model_limit_selection_and_isolation(self) -> None:
        """Local limits require local_model=True with http://127.0.0.1 and cannot be switched by requests."""
        self.assertEqual(self.relay.allowance.limits, model_relay.checker.DEFAULT_LIMITS)
        local_relay = self.start(f"http://127.0.0.1:{self.provider.server_port}", local_model=True)
        self.assertEqual(local_relay.allowance.limits, model_relay.checker.LOCAL_LIMITS)
        for remote_url in ("https://api.example.com", "https://127.0.0.1:8443"):
            remote_relay = model_relay.Relay(0, remote_url, PASS, KEY, local_model=True)
            self.addCleanup(remote_relay.server_close)
            self.assertFalse(remote_relay.local_model)
            self.assertEqual(remote_relay.allowance.limits, model_relay.checker.DEFAULT_LIMITS)
        self.relay = local_relay
        self.refused(400, "unknown_field", body={**BODY, "local_model": True})
        self.assertEqual(self.ask("X-Local-Model: true", "X-Provider-Kind: local")[0], 200)
        self.assertEqual(local_relay.allowance.limits, model_relay.checker.LOCAL_LIMITS)
        # Advance the relay's clock every 20 requests so 505 requests pass 500/day without waiting real minutes.
        clock = {"now": 1000.0}
        with mock.patch.object(model_relay.time, "monotonic", side_effect=lambda: clock["now"]):
            local_fast = self.start(f"http://127.0.0.1:{self.provider.server_port}", local_model=True)
            default_fast = self.start(f"http://127.0.0.1:{self.provider.server_port}", local_model=False)
            self.relay = local_fast
            for idx in range(505):
                if idx and idx % 20 == 0:
                    clock["now"] += 61.0
                self.assertEqual(self.ask()[0], 200)
            self.relay = default_fast
            small_body = {**BODY, "max_tokens": 1}
            for idx in range(model_relay.checker.PER_DAY):
                if idx and idx % 20 == 0:
                    clock["now"] += 61.0
                self.assertEqual(self.ask(body=small_body)[0], 200)
            clock["now"] += 61.0
            self.refused(429, "too_many_today", body=small_body)

    def test_provider_errors_hide_the_key(self) -> None:
        """A redirect or an error that repeats the key isn't passed on."""
        for reply in ((302, {"Location": f"http://127.0.0.1:{self.provider.server_port}/other"}, b""),
                      (401, {"Content-Type": "application/json"}, KEY.encode()), (200, {"Content-Type": "text/html"}, KEY.encode()),
                      (200, {"Content-Type": "application/json", "Content-Length": str(model_relay.MAX_REPLY + 1)}, b"")):
            self.provider.reply = reply
            before = len(self.provider.got)
            self.assertEqual(self.ask(), (502, '{"error":"provider_refused"}'))
            self.assertEqual(len(self.provider.got), before + 1)

    def test_no_provider_means_no_answer(self) -> None:
        """A provider that is off gives a clear refusal."""
        with socket.socket() as spare:
            spare.bind(("127.0.0.1", 0))
            self.relay = self.start(f"http://127.0.0.1:{spare.getsockname()[1]}")
            self.assertEqual(self.ask(), (502, '{"error":"provider_failed"}'))

    # An idle caller must not use up this computer's threads, which are outside the VM's own limits.
    def test_idle_connections_are_limited(self) -> None:
        """Extra connections are closed at once, and room comes back."""
        address, before = ("127.0.0.1", self.relay.server_port), threading.active_count()
        idle = [socket.create_connection(address, 5) for _ in range(model_relay.CONNECTIONS)]
        for _ in range(20):
            with socket.create_connection(address, 5) as extra:
                self.assertEqual(extra.recv(1), b"")
        self.assertLessEqual(threading.active_count() - before, model_relay.CONNECTIONS)
        for link in idle:
            link.close()
        for _ in range(100):
            with contextlib.suppress(OSError, IndexError):
                if self.ask()[0] == 200:
                    return
            time.sleep(0.05)
        self.fail("no room came back")

    def test_the_log_holds_no_content(self) -> None:
        """The log shows decisions only."""
        self.ask()
        self.refused(401, "wrong_pass", entry="Bearer attacker")
        self.refused(400, "wrong_address", first="POST /secret-path HTTP/1.1")
        text = self.log.getvalue()
        self.assertIn(" SENT\n", text)
        self.assertIn(" REFUSED wrong_pass\n", text)
        for private in (PASS, KEY, "attacker", "secret-path", "private question", "Paris"):
            self.assertNotIn(private, text)

    def test_unsafe_settings_do_not_start(self) -> None:
        """Plain HTTP to another computer, and a missing key or pass, are refused."""
        for address in ("http://api.example.com", "http://localhost", "ftp://127.0.0.1", "https://user@example.com", "https://example.com/path", ""):
            with self.assertRaises(ValueError, msg=address):
                model_relay.provider_address(address)
        self.assertEqual(model_relay.provider_address("https://api.example.com"), (True, "api.example.com", 443))
        for entry, key in (("", KEY), ("short", KEY), (PASS, ""), (PASS, PASS), (PASS + " x", KEY), (PASS, KEY + "\t"), (PASS, "k\u00e9y")):
            with self.assertRaises(ValueError):
                model_relay.Relay(0, "https://api.example.com", entry, key)

    def test_only_this_computer_can_connect(self) -> None:
        """It listens on the loopback address only."""
        self.assertEqual(self.relay.server_address[0], "127.0.0.1")

    # Holds the connection open with an incomplete body so the total request deadline triggers.
    def test_slow_body_trickle_times_out(self) -> None:
        """A slow-body trickle hits the total request deadline and frees the slot."""
        old_deadline, old_idle = model_relay.REQUEST_DEADLINE, model_relay.IDLE
        model_relay.REQUEST_DEADLINE, model_relay.IDLE = 0.25, 0.1
        try:
            head = (f"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {PASS}\r\n"
                    "Content-Type: application/json\r\nContent-Length: 500\r\n\r\n").encode()
            with socket.create_connection(("127.0.0.1", self.relay.server_port), 5) as link:
                link.sendall(head + b"{")
                time.sleep(0.35)
                reply = link.recv(4096).decode(errors="replace")
            self.assertIn("408", reply)
            self.assertIn("timed_out", reply)
        finally:
            model_relay.REQUEST_DEADLINE, model_relay.IDLE = old_deadline, old_idle

    def test_custom_model_is_accepted(self) -> None:
        """A relay configured with a custom model name allows only that model."""
        custom = model_relay.Relay(0, f"http://127.0.0.1:{self.provider.server_port}", PASS, KEY, models={"qwen4"})
        threading.Thread(target=custom.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(custom.server_close)
        self.addCleanup(custom.shutdown)
        self.relay = custom
        self.assertEqual(self.ask(body={**BODY, "model": "qwen4"})[0], 200)
        self.refused(400, "wrong_model", body=BODY)


if __name__ == "__main__":
    unittest.main()
