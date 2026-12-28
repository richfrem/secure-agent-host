#!/usr/bin/env python3
"""Zone 2 owner-controlled, read-only public web search and fetch gateway (ADR 0016 & 0017).

  python3 scripts/web_gateway.py --port 18086 --search-provider parallel < PASS_LINE

Purpose:
    Provides controlled public HTTPS GET-only webpage extraction (/fetch?url=https://...)
    and single-provider Parallel keyless web search (/search?q=...) for Zone 3 while
    preserving default-deny direct internet egress. Enforces per-session bearer auth
    (stdin only), gateway-generated authoritative request IDs (separate from caller refs),
    pinned-IP TLS SNI on port 443 only, bounded overall wall-clock request deadlines,
    thread-safe daily quotas, HTML/script stripping with nonce-delimited untrusted-content
    framing (neutralizing embedded marker impersonation), and zero automatic provider fallback.

Usage Examples:
    printf '%s\\n' "$PASS" | python3 scripts/web_gateway.py --port 18086 --search-provider parallel
    printf '%s\\n' "$PASS" | python3 scripts/web_gateway.py --port 18086 --search-provider none
    python3 tests/test_web_gateway.py

Key Input Dependencies:
    - Standard input, one line: the per-session bearer pass (distinct from relay & model keys)
    - Python standard library only (http.client, http.server, html.parser, ipaddress, socket, ssl)

Output:
    One UTC audit line per request: timestamp, authoritative req=<gw_id>, optional caller_ref,
    ALLOWED/REFUSED, status/reason, host:port/path, and byte count. Never logs credentials or page content.

Key Functions:
    say() - Write one UTC audit line under a thread lock.
    allow_rate() - Enforce per-minute sliding-window request rate limit.
    new_request_ids() - Generate authoritative gateway request ID and optional sanitized caller ref.
    is_public_ip() - Return True only for globally routable public IP addresses.
    _resolve_public_ips() - Resolve hostname and verify every returned IP is publicly routable.
    validate_public_url() - Validate HTTPS scheme, port 443, URL length, and public-only DNS resolution.
    _TextExtractor.__init__() - Initialize empty buffer and tag skip depth.
    _TextExtractor.handle_starttag() - Enter skip mode for active or non-content tags.
    _TextExtractor.handle_endtag() - Leave skip mode when closing a skipped tag.
    _TextExtractor.handle_data() - Collect visible text outside skipped tags.
    extract_text() - Strip scripts, styles, HTML tags, and spoofed boundary markers into bounded text.
    frame_untrusted() - Wrap sanitized text in a per-response nonce-delimited untrusted boundary.
    _read_bounded_with_deadline() - Read up to max_bytes while enforcing an overall wall-clock deadline.
    _PinnedHTTPSConnection.__init__() - Initialize pinned HTTPS connection to a validated port.
    _PinnedHTTPSConnection.connect() - Open TCP directly to validated public IP with TLS SNI.
    _extract_jsonrpc_envelope() - Extract the last JSON-RPC object from plain JSON or SSE bytes.
    parse_parallel_body() - Parse JSON or SSE JSON-RPC response from Parallel into bounded result items.
    parallel_search() - Execute single fixed Parallel web_search JSON-RPC call with deadline and no redirects.
    safe_fetch() - Perform bounded GET-only HTTPS fetch with SSRF checks and overall deadline.
    WebGatewayHandler.log_message() - Suppress default stderr HTTP logs.
    WebGatewayHandler.send_json() - Send a JSON response with authoritative X-Web-Request-Id header.
    WebGatewayHandler.do_GET() - Authenticate, rate-limit, dispatch /health, /search, or /fetch, and audit.
    WebGatewayHandler._handle_search() - Enforce thread-safe daily quota and invoke Parallel (no fallback).
    WebGatewayHandler._handle_fetch() - Fetch one public HTTPS URL and return nonce-framed plain text.
    WebGatewayHandler.do_OTHER() - Reject all non-GET HTTP methods with 405.
    main() - Read session pass from stdin and listen on 127.0.0.1 only.
"""
from __future__ import annotations

import argparse
import contextlib
import hmac
import html
import http.client
import http.server
import ipaddress
import json
import re
import secrets
import socket
import ssl
import sys
import threading
import time
import urllib.parse
from html.parser import HTMLParser
from typing import Any, Callable, Optional

MAX_URL_LEN = 512
MAX_QUERY_LEN = 256
MAX_RAW_BYTES = 512 * 1024
MAX_TEXT_CHARS = 16 * 1024
MAX_SNIPPET_CHARS = 400
MAX_RESULTS = 5
MAX_REDIRECTS = 3
TOTAL_DEADLINE_SECS = 15.0
RATE_LIMIT_PER_MIN = 30
MAX_DAILY_SEARCHES = 50
ALLOWED_PORT = 443
PARALLEL_HOST = "mcp.parallel.ai"
PARALLEL_PATH = "/mcp"
USER_AGENT = "secure-agent-host-web-gateway/1.0"
CALLER_REF_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
MARKER_RE = re.compile(r"\[/?UNTRUSTED_WEB_CONTENT[^\]]*\]", re.I)
LOG_LOCK = threading.Lock()
RATE_LOCK = threading.Lock()
SEARCH_LOCK = threading.Lock()
REQUEST_TIMES: list[float] = []


def say(event: str) -> None:
    """Write one UTC audit line under a thread lock.

    Args:
        event: Sanitized audit string (never contains credentials or page content).
    """
    with LOG_LOCK:
        print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {event}", flush=True)


# Enforces a sliding-window per-minute cap to prevent runaway sandbox polling.
def allow_rate(limit: int = RATE_LIMIT_PER_MIN, now: Optional[float] = None) -> bool:
    """Enforce per-minute sliding-window request rate limit.

    Args:
        limit: Maximum allowed requests per 60-second window.
        now: Optional monotonic timestamp override for deterministic tests.

    Returns:
        True if within rate limit, False when exceeded.
    """
    ts = time.monotonic() if now is None else now
    cutoff = ts - 60.0
    with RATE_LOCK:
        REQUEST_TIMES[:] = [t for t in REQUEST_TIMES if t > cutoff]
        if len(REQUEST_TIMES) >= limit:
            return False
        REQUEST_TIMES.append(ts)
        return True


def new_request_ids(headers: Any) -> tuple[str, str]:
    """Generate authoritative gateway request ID and optional sanitized caller ref.

    Args:
        headers: Incoming HTTP headers mapping.

    Returns:
        Tuple of (authoritative_gateway_req_id, sanitized_caller_ref_or_empty).
    """
    gw_rid = secrets.token_hex(6)
    raw = (headers.get("X-Request-Id") or "").strip() if headers else ""
    caller_ref = raw if CALLER_REF_RE.fullmatch(raw) else ""
    return gw_rid, caller_ref


# Rejects private, loopback, link-local, CGNAT, multicast, reserved, and unspecified IPs.
def is_public_ip(ip_text: str) -> bool:
    """Return True only for globally routable public IP addresses.

    Args:
        ip_text: IPv4 or IPv6 address literal.

    Returns:
        True when globally routable and not private, loopback, link-local, or CGNAT.
    """
    try:
        addr = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    cgnat = ipaddress.ip_network("100.64.0.0/10")
    if isinstance(addr, ipaddress.IPv4Address) and addr in cgnat:
        return False
    return bool(
        addr.is_global
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
    )


# Resolves a hostname and rejects any non-public IP address.
def _resolve_public_ips(host: str, port: int, resolve_fn: Callable[[str, int], list[tuple]]) -> tuple[bool, str, list[str]]:
    """Resolve hostname and verify every returned IP is publicly routable.

    Args:
        host: Validated public hostname.
        port: Validated target port (443).
        resolve_fn: DNS resolver callable.

    Returns:
        Tuple of (ok, reason_or_ok, sorted_public_ips).
    """
    try:
        infos = resolve_fn(host, port)
    except OSError:
        return False, "dns_resolution_failed", []
    ips = sorted({str(item[4][0]) for item in infos if item and len(item) >= 5})
    if not ips:
        return False, "dns_no_records", []
    if any(not is_public_ip(ip) for ip in ips):
        return False, "ssrf_non_public_ip_blocked", []
    return True, "ok", ips


# Rejects non-HTTPS, non-443 ports, userinfo credentials, and any non-public resolved IP.
def validate_public_url(
    url: str,
    resolve_fn: Callable[[str, int], list[tuple]] = lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM),
) -> tuple[bool, str, list[str], int]:
    """Validate HTTPS scheme, port 443, URL length, and public-only DNS resolution.

    Args:
        url: Candidate URL string.
        resolve_fn: DNS resolver callable (injectable for deterministic unit tests).

    Returns:
        Tuple of (ok, reason_or_ok, resolved_public_ips, validated_port).
    """
    if not url or len(url) > MAX_URL_LEN:
        return False, "url_length_invalid", [], 0
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https":
        return False, "https_only", [], 0
    if parsed.username or parsed.password:
        return False, "url_credentials_forbidden", [], 0
    try:
        port = ALLOWED_PORT if parsed.port is None else parsed.port
    except ValueError:
        return False, "invalid_port", [], 0
    if port != ALLOWED_PORT:
        return False, "port_443_only", [], 0
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal")):
        return False, "ssrf_host_blocked", [], 0
    ok, reason, ips = _resolve_public_ips(host, port, resolve_fn)
    return (True, "ok", ips, port) if ok else (False, reason, [], 0)


# Strips script/style/noscript/iframe content and collects visible plain text.
class _TextExtractor(HTMLParser):
    """Minimal HTML-to-plain-text extractor skipping active tags."""

    SKIP = {"script", "style", "noscript", "iframe", "svg", "head"}

    def __init__(self) -> None:
        """Initialize empty buffer and tag skip depth."""
        super().__init__()
        self.depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        """Enter skip mode for active or non-content tags.

        Args:
            tag: Lowercased HTML tag name.
            attrs: Parsed HTML attribute tuples.
        """
        if tag.lower() in self.SKIP:
            self.depth += 1

    def handle_endtag(self, tag: str) -> None:
        """Leave skip mode when closing a skipped tag.

        Args:
            tag: Lowercased HTML tag name.
        """
        if tag.lower() in self.SKIP and self.depth > 0:
            self.depth -= 1

    def handle_data(self, data: str) -> None:
        """Collect visible text outside skipped tags.

        Args:
            data: Character data segment.
        """
        if self.depth == 0:
            text = data.strip()
            if text:
                self.parts.append(text)


def extract_text(raw_html: str, limit: int = MAX_TEXT_CHARS) -> str:
    """Strip scripts, styles, HTML tags, and spoofed boundary markers into bounded text.

    Args:
        raw_html: Raw HTML or text body.
        limit: Maximum character length to return.

    Returns:
        Normalized plain-text excerpt with embedded boundary markers neutralized.
    """
    parser = _TextExtractor()
    parser.feed(raw_html)
    joined = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    safe = MARKER_RE.sub("[STRIPPED_MARKER]", joined)
    return safe[:limit]


def frame_untrusted(text: str) -> tuple[str, str]:
    """Wrap sanitized text in a per-response nonce-delimited untrusted boundary.

    Args:
        text: Pre-sanitized plain text (embedded markers already neutralized).

    Returns:
        Tuple of (boundary_nonce, framed_text).
    """
    nonce = secrets.token_hex(6)
    safe = MARKER_RE.sub("[STRIPPED_MARKER]", text)
    return nonce, f"[UNTRUSTED_WEB_CONTENT id={nonce}]\n{safe}\n[/UNTRUSTED_WEB_CONTENT id={nonce}]"


# Reads response chunks while strictly enforcing both byte limit and wall-clock deadline.
def _read_bounded_with_deadline(resp: Any, max_bytes: int, deadline: float, sock: Any = None) -> bytes:
    """Read up to max_bytes while enforcing an overall wall-clock deadline.

    Args:
        resp: HTTPResponse-like object supporting read(n).
        max_bytes: Maximum allowed bytes to read.
        deadline: Monotonic timestamp deadline.
        sock: Optional underlying socket for per-chunk timeout updates.

    Returns:
        Bounded response bytes.

    Raises:
        TimeoutError: When the overall wall-clock deadline is exceeded.
    """
    chunks: list[bytes] = []
    total = 0
    while total < max_bytes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("request_deadline_exceeded")
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.settimeout(remaining)
        piece = resp.read(min(8192, max_bytes - total))
        if not piece:
            break
        chunks.append(piece)
        total += len(piece)
    return b"".join(chunks)


# Connects HTTPS directly to a pre-validated public IP and validated port with TLS SNI.
class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection pinned to a pre-validated public IP with TLS SNI verification."""

    def __init__(self, sni_host: str, pinned_ip: str, port: int, timeout: float) -> None:
        """Initialize pinned HTTPS connection to a validated port.

        Args:
            sni_host: Validated public hostname for TLS SNI and Host header.
            pinned_ip: Pre-validated public IP address string.
            port: Validated target port (443).
            timeout: Remaining wall-clock timeout in seconds.
        """
        super().__init__(pinned_ip, port, timeout=timeout, context=ssl.create_default_context())
        self._sni_host = sni_host
        self._pinned_ip = pinned_ip
        self._pinned_port = port

    def connect(self) -> None:
        """Open TCP directly to the validated public IP and wrap with TLS SNI."""
        raw = socket.create_connection((self._pinned_ip, self._pinned_port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self._sni_host)


# Extracts the JSON-RPC object from either plain JSON or SSE data: frames.
def _extract_jsonrpc_envelope(raw_body: bytes) -> tuple[bool, str, dict[str, Any]]:
    """Extract the last JSON-RPC object from plain JSON or SSE bytes.

    Args:
        raw_body: Raw response bytes (truncated to MAX_RAW_BYTES).

    Returns:
        Tuple of (ok, reason_or_ok, parsed_envelope_dict).
    """
    text = raw_body[:MAX_RAW_BYTES].decode("utf-8", errors="replace").strip()
    candidates = [text] if text.startswith("{") else [
        ln[5:].strip() for ln in re.split(r"\r\n|\r|\n", text) if ln.startswith("data:") and ln[5:].strip().startswith("{")
    ]
    if not candidates:
        return False, "search_provider_bad_payload", {}
    try:
        return True, "ok", json.loads(candidates[-1])
    except ValueError:
        return False, "search_provider_bad_json", {}


# Parses Parallel MCP JSON-RPC responses in either plain JSON or SSE data: frame format.
def parse_parallel_body(raw_body: bytes, limit: int = MAX_RESULTS) -> tuple[bool, str, list[dict[str, str]]]:
    """Parse JSON or SSE JSON-RPC response from Parallel into bounded result items.

    Args:
        raw_body: Raw UTF-8 response bytes from Parallel.
        limit: Maximum number of results to return.

    Returns:
        Tuple of (ok, reason_or_ok, sanitized_result_items).
    """
    ok, reason, envelope = _extract_jsonrpc_envelope(raw_body)
    if not ok:
        return False, reason, []
    if envelope.get("error"):
        return False, "search_provider_rpc_error", []
    result_obj = envelope.get("result") or {}
    if result_obj.get("isError"):
        return False, "search_provider_tool_error", []
    content = result_obj.get("content") or []
    inner_text = next((str(c.get("text", "")) for c in content if isinstance(c, dict) and c.get("text")), "")
    try:
        inner = json.loads(inner_text)
    except ValueError:
        return False, "search_provider_bad_inner_json", []
    items = [
        {
            "title": extract_text(str(r.get("title") or ""), 160),
            "url": str(r.get("url") or "")[:MAX_URL_LEN],
            "snippet": extract_text(" ".join(str(x) for x in (r.get("excerpts") or []) if x), MAX_SNIPPET_CHARS),
        }
        for r in (inner.get("results") or [])[:limit] if isinstance(r, dict)
    ]
    return True, "ok", items


# Executes one fixed JSON-RPC web_search call to https://mcp.parallel.ai/mcp (no redirects).
def parallel_search(
    query: str,
    session_id: str,
    deadline: Optional[float] = None,
    resolve_fn: Callable[[str, int], list[tuple]] = lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM),
    transport_fn: Optional[Callable[[str, bytes, dict[str, str], float], tuple[int, str, bytes]]] = None,
) -> tuple[bool, int, str, list[dict[str, str]]]:
    """Execute single fixed Parallel web_search JSON-RPC call with deadline and no redirects.

    Args:
        query: Validated search query string (<= MAX_QUERY_LEN).
        session_id: Random ephemeral per-process correlation ID (not persisted).
        deadline: Optional monotonic deadline (defaults to now + TOTAL_DEADLINE_SECS).
        resolve_fn: DNS resolver callable for SSRF verification.
        transport_fn: Optional transport override for deterministic unit tests.

    Returns:
        Tuple of (ok, http_status, reason_or_ok, sanitized_result_items).
    """
    end_at = (time.monotonic() + TOTAL_DEADLINE_SECS) if deadline is None else deadline
    url = f"https://{PARALLEL_HOST}{PARALLEL_PATH}"
    ok, reason, ips, port = validate_public_url(url, resolve_fn=resolve_fn)
    if not ok or not ips:
        return False, 403 if "ssrf" in reason else 502, reason, []
    payload = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "web_search", "arguments": {"objective": query, "search_queries": [query], "session_id": session_id}},
    }).encode("utf-8")
    headers = {"Host": PARALLEL_HOST, "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": USER_AGENT}
    rem = end_at - time.monotonic()
    if rem <= 0:
        return False, 504, "request_deadline_exceeded", []
    if transport_fn is not None:
        try:
            status, loc, body = transport_fn(url, payload, headers, rem)
        except TimeoutError:
            return False, 504, "request_deadline_exceeded", []
    else:
        pinned_ip = str(ipaddress.ip_address(ipaddress.ip_address(ips[0]).packed))
        conn = _PinnedHTTPSConnection(PARALLEL_HOST, pinned_ip, port, rem)
        try:
            conn.request("POST", PARALLEL_PATH, body=payload, headers=headers)
            resp = conn.getresponse()
            status, loc = resp.status, resp.getheader("Location", "")
            body = _read_bounded_with_deadline(resp, MAX_RAW_BYTES + 1, end_at, conn.sock)
        except TimeoutError:
            return False, 504, "request_deadline_exceeded", []
        except (OSError, http.client.HTTPException) as err:
            return False, 502, f"search_provider_error:{type(err).__name__}", []
        finally:
            conn.close()
    if status in (301, 302, 303, 307, 308) or loc:
        return False, 502, "search_provider_redirect_blocked", []
    if status == 429:
        return False, 429, "search_provider_rate_limited", []
    if status in (401, 403):
        return False, 502, "search_provider_auth_rejected", []
    if status != 200:
        return False, 502, f"search_provider_http_{status}", []
    parsed_ok, parse_reason, items = parse_parallel_body(body)
    return (True, 200, "ok", items) if parsed_ok else (False, 502, parse_reason, [])


# Re-validates every redirect hop against validate_public_url and enforces overall deadline.
def safe_fetch(
    url: str,
    deadline: Optional[float] = None,
    resolve_fn: Callable[[str, int], list[tuple]] = lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM),
    opener_fn: Optional[Callable[[str], tuple[int, str, bytes]]] = None,
) -> tuple[bool, int, str, bytes]:
    """Perform bounded GET-only HTTPS fetch with SSRF checks and overall deadline.

    Args:
        url: Initial target URL.
        deadline: Optional monotonic deadline (defaults to now + TOTAL_DEADLINE_SECS).
        resolve_fn: DNS resolver callable for SSRF checks.
        opener_fn: Optional transport override for deterministic unit tests.

    Returns:
        Tuple of (ok, status_or_http_code, final_url_or_reason, body_bytes).
    """
    end_at = (time.monotonic() + TOTAL_DEADLINE_SECS) if deadline is None else deadline
    current = url
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,text/plain,application/json"}
    for _ in range(MAX_REDIRECTS + 1):
        rem = end_at - time.monotonic()
        if rem <= 0:
            return False, 504, "request_deadline_exceeded", b""
        ok, reason, ips, port = validate_public_url(current, resolve_fn=resolve_fn)
        if not ok or not ips:
            return False, 403 if "ssrf" in reason else 400, reason, b""
        if opener_fn is not None:
            status, loc, body = opener_fn(current)
        else:
            parsed = urllib.parse.urlsplit(current)
            pinned_ip = str(ipaddress.ip_address(ipaddress.ip_address(ips[0]).packed))
            hostname = (parsed.hostname or "").replace("\r", "").replace("\n", "")
            raw_path = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
            req_path = "/" + raw_path.lstrip("/")
            conn = _PinnedHTTPSConnection(hostname, pinned_ip, port, rem)
            try:
                conn.request("GET", req_path, headers={**headers, "Host": hostname})
                resp = conn.getresponse()
                status, loc = resp.status, resp.getheader("Location", "")
                body = _read_bounded_with_deadline(resp, MAX_RAW_BYTES + 1, end_at, conn.sock)
            except TimeoutError:
                return False, 504, "request_deadline_exceeded", b""
            except (OSError, http.client.HTTPException) as err:
                return False, 502, f"upstream_error:{type(err).__name__}", b""
            finally:
                conn.close()
        if status in (301, 302, 303, 307, 308) and loc:
            current = urllib.parse.urljoin(current, loc)
            continue
        return True, status, current, body[:MAX_RAW_BYTES]
    return False, 400, "too_many_redirects", b""


# Handles authenticated GET /health, /search, and /fetch requests on 127.0.0.1 only.
class WebGatewayHandler(http.server.BaseHTTPRequestHandler):
    """HTTP handler for the Zone 2 restricted read-only web gateway."""

    server_version, sys_version = "web-gateway", ""

    def log_message(self, *_: Any) -> None:
        """Suppress default stderr HTTP logs."""

    # Sends a bounded JSON response tagged with the authoritative gateway request ID.
    def send_json(self, status: int, rid: str, payload: dict[str, Any]) -> None:
        """Send a JSON response with authoritative X-Web-Request-Id header.

        Args:
            status: HTTP status code.
            rid: Gateway-generated authoritative request ID.
            payload: JSON-serializable response dict.
        """
        safe_rid = rid.replace("\r", "").replace("\n", "")
        raw = json.dumps(payload).encode("utf-8")
        with contextlib.suppress(OSError):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Web-Request-Id", safe_rid)
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)
        self.close_connection = True

    # Authenticates bearer pass, enforces rate limit, and dispatches /health, /search, or /fetch.
    def do_GET(self) -> None:
        """Authenticate, rate-limit, dispatch /health, /search, or /fetch, and audit."""
        rid, caller_ref = new_request_ids(self.headers)
        ref_tag = f" caller_ref={caller_ref}" if caller_ref else ""
        shown = self.headers.get_all("Authorization") or [""]
        expected = f"Bearer {self.server.entry_pass}".encode()  # type: ignore[attr-defined]
        if len(shown) != 1 or not hmac.compare_digest(shown[0].encode("utf-8", "replace"), expected):
            say(f"req={rid}{ref_tag} REFUSED wrong_pass {self.path.split('?')[0]}")
            return self.send_json(401, rid, {"error": "wrong_pass", "request_id": rid})
        if not allow_rate(getattr(self.server, "rate_limit", RATE_LIMIT_PER_MIN)):
            say(f"req={rid}{ref_tag} REFUSED rate_limited {self.path.split('?')[0]}")
            return self.send_json(429, rid, {"error": "rate_limited", "request_id": rid})
        parsed = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/health":
            provider = getattr(self.server, "search_provider", "none")
            return self.send_json(200, rid, {"status": "ok", "search_provider": provider, "request_id": rid})
        if parsed.path == "/search":
            return self._handle_search(rid, ref_tag, (qs.get("q") or [""])[0].strip())
        if parsed.path == "/fetch":
            return self._handle_fetch(rid, ref_tag, (qs.get("url") or [""])[0].strip())
        say(f"req={rid}{ref_tag} REFUSED unknown_path {parsed.path[:40]}")
        return self.send_json(404, rid, {"error": "unknown_path", "request_id": rid})

    # Enforces thread-safe daily quota and calls Parallel keyless search (zero fallback).
    def _handle_search(self, rid: str, ref_tag: str, query: str) -> None:
        """Enforce thread-safe daily quota and invoke Parallel (no fallback).

        Args:
            rid: Gateway-generated authoritative request ID.
            ref_tag: Optional formatted caller_ref audit suffix.
            query: Search query string.
        """
        if not query or len(query) > MAX_QUERY_LEN:
            say(f"req={rid}{ref_tag} REFUSED bad_query /search")
            return self.send_json(400, rid, {"error": "bad_query", "request_id": rid})
        provider = getattr(self.server, "search_provider", "none")
        if provider != "parallel":
            say(f"req={rid}{ref_tag} REFUSED search_disabled /search")
            return self.send_json(503, rid, {"error": "search_disabled", "request_id": rid})
        with SEARCH_LOCK:
            times: list[float] = self.server.search_times  # type: ignore[attr-defined]
            times[:] = [t for t in times if t > time.monotonic() - 86400]
            if len(times) >= getattr(self.server, "max_searches", MAX_DAILY_SEARCHES):
                say(f"req={rid}{ref_tag} REFUSED search_daily_limit_reached /search")
                return self.send_json(429, rid, {"error": "search_daily_limit_reached", "request_id": rid})
            times.append(time.monotonic())
        search_fn = getattr(self.server, "parallel_fn", parallel_search)
        sid = getattr(self.server, "parallel_session_id", "ephemeral")
        ok, st, info, items = search_fn(query, sid)
        if not ok:
            say(f"req={rid}{ref_tag} REFUSED {info} {PARALLEL_HOST}:{ALLOWED_PORT}{PARALLEL_PATH}")
            return self.send_json(st, rid, {"error": info, "request_id": rid})
        nonce, framed = frame_untrusted(json.dumps(items, ensure_ascii=True))
        say(f"req={rid}{ref_tag} ALLOWED 200 {PARALLEL_HOST}:{ALLOWED_PORT}{PARALLEL_PATH} results={len(items)}")
        return self.send_json(200, rid, {
            "request_id": rid, "provider": "parallel", "boundary_id": nonce,
            "untrusted_web_results": items, "untrusted_web_content": framed,
            "framing": f"[UNTRUSTED_WEB_CONTENT id={nonce}]",
        })

    # Fetches one public HTTPS URL on port 443 and returns nonce-framed plain text.
    def _handle_fetch(self, rid: str, ref_tag: str, url: str) -> None:
        """Fetch one public HTTPS URL and return nonce-framed plain text.

        Args:
            rid: Gateway-generated authoritative request ID.
            ref_tag: Optional formatted caller_ref audit suffix.
            url: Target public HTTPS URL.
        """
        fetch_fn = getattr(self.server, "fetch_fn", safe_fetch)
        ok, st, info, body = fetch_fn(url)
        if not ok:
            say(f"req={rid}{ref_tag} REFUSED {info} /fetch")
            return self.send_json(st, rid, {"error": info, "request_id": rid})
        hp = urllib.parse.urlsplit(info)
        text = extract_text(body.decode("utf-8", errors="replace"))
        nonce, framed = frame_untrusted(text)
        say(f"req={rid}{ref_tag} ALLOWED {st} {hp.hostname}:{ALLOWED_PORT}{hp.path[:80]} bytes={len(body)}")
        return self.send_json(200, rid, {
            "request_id": rid, "url": info, "status": st, "boundary_id": nonce,
            "untrusted_web_content": framed,
        })

    def do_OTHER(self) -> None:
        """Reject all non-GET HTTP methods with 405."""
        rid, caller_ref = new_request_ids(self.headers)
        ref_tag = f" caller_ref={caller_ref}" if caller_ref else ""
        say(f"req={rid}{ref_tag} REFUSED method_not_allowed {self.command}")
        self.send_json(405, rid, {"error": "method_not_allowed", "request_id": rid})

    do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = do_OTHER


# Reads the session pass from stdin so it never appears on command lines or in ps output.
def main(argv: Optional[list[str]] = None) -> int:
    """Read session pass from stdin and listen on 127.0.0.1 only.

    Args:
        argv: Optional CLI arguments.

    Returns:
        Exit code.
    """
    parser = argparse.ArgumentParser(description="Zone 2 restricted read-only web gateway (ADR 0016 & 0017).")
    parser.add_argument("--port", type=int, default=18086, help="loopback TCP port (default 18086)")
    parser.add_argument("--search-provider", choices=("parallel", "none"), default="parallel", help="search provider (default parallel; none for offline)")
    parser.add_argument("--max-searches", type=int, default=MAX_DAILY_SEARCHES, help="max search calls in any 24 hours (default 50)")
    args = parser.parse_args(argv)
    entry_pass = sys.stdin.readline().rstrip("\r\n")
    if not entry_pass:
        print("ERROR: session pass must be supplied on stdin", file=sys.stderr)
        return 2
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), WebGatewayHandler)
    srv.entry_pass = entry_pass  # type: ignore[attr-defined]
    srv.search_provider = args.search_provider  # type: ignore[attr-defined]
    srv.max_searches = args.max_searches  # type: ignore[attr-defined]
    srv.search_times = []  # type: ignore[attr-defined]
    srv.parallel_session_id = secrets.token_hex(16)  # type: ignore[attr-defined]
    print(f"READY {args.port} search_provider={args.search_provider}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
