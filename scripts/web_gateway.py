#!/usr/bin/env python3
"""Zone 2 owner-controlled, read-only public web search and fetch gateway (ADR 0016).

  python3 scripts/web_gateway.py --port 18086 < PASS_LINE

Purpose:
    Provides controlled, owner-activated public HTTPS GET-only web search (/search?q=...)
    and webpage text extraction (/fetch?url=https://...) for the sandbox while preserving
    default-deny direct internet egress in Zone 3. Enforces per-session bearer auth (read
    from stdin, never CLI args), strict SSRF/DNS-rebinding IP checks on initial requests
    and every redirect hop, URL/query/response caps, HTML/script stripping with untrusted
    content framing, and sanitized request-ID audit logging.

Usage Examples:
    printf '%s\n' "$PASS" | python3 scripts/web_gateway.py --port 18086
    python3 tests/test_web_gateway.py

Key Input Dependencies:
    - Standard input, one line: the per-session bearer pass (distinct from relay & model keys)
    - Python standard library only (http.server, urllib, html.parser, ipaddress, socket)

Output:
    One UTC audit line per request: timestamp, req=<id>, ALLOWED/REFUSED, status/reason,
    target host/path, and byte count. Never logs credentials or page content.

Key Functions:
    say() - Write one UTC audit line under a thread lock.
    allow_rate() - Enforce per-minute sliding-window request rate limit.
    request_id() - Return a safe caller X-Request-Id or a fresh 12-char hex ID.
    is_public_ip() - Return True only for globally routable public IP addresses.
    validate_public_url() - Validate HTTPS scheme, URL length, and public-only DNS resolution.
    _TextExtractor.__init__() - Initialize empty buffer and tag skip depth.
    _TextExtractor.handle_starttag() - Enter skip mode for active or non-content tags.
    _TextExtractor.handle_endtag() - Leave skip mode when closing a skipped tag.
    _TextExtractor.handle_data() - Collect visible text outside skipped tags.
    extract_text() - Strip scripts, styles, and HTML tags into bounded plain text.
    parse_ddg_results() - Extract top search titles, URLs, and snippets from DuckDuckGo HTML.
    _PinnedHTTPSConnection.__init__() - Initialize pinned HTTPS connection to port 443.
    _PinnedHTTPSConnection.connect() - Open TCP directly to validated public IP with TLS SNI.
    safe_fetch() - Perform bounded GET-only HTTPS fetch with SSRF validation on every redirect.
    WebGatewayHandler.log_message() - Suppress default stderr HTTP logs.
    WebGatewayHandler.send_json() - Send a JSON response with X-Web-Request-Id header.
    WebGatewayHandler.do_GET() - Authenticate, validate, dispatch /search or /fetch, and audit.
    WebGatewayHandler._handle_search() - Validate query, call upstream search, and fail closed on challenges.
    WebGatewayHandler._handle_fetch() - Fetch one public HTTPS URL and return sanitized plain text.
    WebGatewayHandler.do_OTHER() - Reject all non-GET HTTP methods with 405.
    main() - Read session pass from stdin and listen on 127.0.0.1 only.
"""
from __future__ import annotations

import argparse
import contextlib
import html
import http.client
import http.server
import hmac
import ipaddress
import json
import re
import socket
import ssl
import sys
import threading
import time
import urllib.parse
import uuid
from html.parser import HTMLParser
from typing import Any, Callable, Optional

MAX_URL_LEN = 512
MAX_QUERY_LEN = 256
MAX_RAW_BYTES = 512 * 1024
MAX_TEXT_CHARS = 16 * 1024
MAX_REDIRECTS = 3
FETCH_TIMEOUT = 12
RATE_LIMIT_PER_MIN = 30
USER_AGENT = "secure-agent-host-web-gateway/1.0"
REQ_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
LOG_LOCK = threading.Lock()
RATE_LOCK = threading.Lock()
REQUEST_TIMES: list[float] = []


def say(event: str) -> None:
    """Write one UTC audit line under a thread lock.

    Args:
        event: Sanitized audit string (never contains credentials or page content).
    """
    with LOG_LOCK:
        print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {event}", flush=True)


# Enforces a simple sliding-window per-minute cap to prevent runaway sandbox polling.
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


def request_id(headers: Any) -> str:
    """Return a safe caller X-Request-Id or a fresh 12-char hex ID.

    Args:
        headers: Incoming HTTP headers mapping.

    Returns:
        Safe ASCII correlation identifier.
    """
    vals = headers.get_all("X-Request-Id") or [] if headers else []
    if len(vals) == 1 and REQ_ID_RE.fullmatch(vals[0].strip()):
        return vals[0].strip()
    return uuid.uuid4().hex[:12]


# Rejects RFC 1918, loopback, link-local/metadata, CGNAT, multicast, and reserved IPs.
def is_public_ip(ip_str: str) -> bool:
    """Return True only for globally routable public IP addresses.

    Args:
        ip_str: IPv4 or IPv6 literal string.

    Returns:
        True when the address is globally routable and not CGNAT/private/link-local.
    """
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    cgnat = ipaddress.ip_network("100.64.0.0/10")
    if isinstance(addr, ipaddress.IPv4Address) and addr in cgnat:
        return False
    return bool(addr.is_global and not (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved))


# Enforces HTTPS-only, length limits, and public-only DNS answers to prevent SSRF.
def validate_public_url(
    url: str,
    resolve_fn: Callable[[str, int], list[tuple]] = lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM),
) -> tuple[bool, str, list[str]]:
    """Validate HTTPS scheme, URL length, and public-only DNS resolution.

    Args:
        url: Candidate target URL.
        resolve_fn: DNS resolution callable (injectable for unit tests).

    Returns:
        Tuple of (is_valid, error_reason, resolved_public_ips).
    """
    if not url or len(url) > MAX_URL_LEN:
        return False, "url_length_invalid", []
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return False, "only_public_https_allowed", []
    port = parsed.port or 443
    if port not in (443, 8443):
        return False, "disallowed_port", []
    try:
        infos = resolve_fn(parsed.hostname, port)
    except OSError:
        return False, "dns_resolution_failed", []
    ips = sorted({str(info[4][0]) for info in infos if info and len(info) > 4})
    if not ips:
        return False, "no_dns_records", []
    if any(not is_public_ip(ip) for ip in ips):
        return False, "ssrf_non_public_ip_blocked", []
    return True, "", ips


# Strips active HTML, scripts, and styles so only plain text returns to the sandbox.
class _TextExtractor(HTMLParser):
    """Minimal HTML-to-plain-text extractor that drops script, style, and noscript blocks."""

    def __init__(self) -> None:
        """Initialize empty buffer and tag skip depth."""
        super().__init__()
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        """Enter skip mode for active or non-content tags.

        Args:
            tag: HTML tag name.
            attrs: HTML tag attributes list.
        """
        if tag.lower() in ("script", "style", "noscript", "svg"):
            self.skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        """Leave skip mode when closing a skipped tag.

        Args:
            tag: HTML closing tag name.
        """
        if tag.lower() in ("script", "style", "noscript", "svg") and self.skip_depth > 0:
            self.skip_depth -= 1

    def handle_data(self, data: str) -> None:
        """Collect visible text outside skipped tags.

        Args:
            data: Character data segment.
        """
        if self.skip_depth == 0:
            text = data.strip()
            if text:
                self.parts.append(text)


def extract_text(raw_html: str, limit: int = MAX_TEXT_CHARS) -> str:
    """Strip scripts, styles, and HTML tags into bounded plain text.

    Args:
        raw_html: Raw HTML or text body.
        limit: Maximum character length to return.

    Returns:
        Normalized plain-text excerpt.
    """
    parser = _TextExtractor()
    parser.feed(raw_html)
    joined = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    return joined[:limit]


# Parses DuckDuckGo HTML search result blocks into structured title/url/snippet items.
def parse_ddg_results(raw_html: str, limit: int = 5) -> list[dict[str, str]]:
    """Extract top search titles, URLs, and snippets from DuckDuckGo HTML.

    Args:
        raw_html: HTML returned by html.duckduckgo.com/html/.
        limit: Maximum number of results to return.

    Returns:
        List of dicts with title, url, and snippet keys.
    """
    results: list[dict[str, str]] = []
    links = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', raw_html, re.S)
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</(?:a|div)>', raw_html, re.S)
    for idx, (href, title_html) in enumerate(links[:limit]):
        target = html.unescape(href)
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(target).query)
        clean_url = qs.get("uddg", [target])[0]
        snip = extract_text(snippets[idx], 300) if idx < len(snippets) else ""
        results.append({"title": extract_text(title_html, 160), "url": clean_url[:MAX_URL_LEN], "snippet": snip})
    return results


# Connects HTTPS directly to a pre-validated public IP to prevent DNS-rebinding TOCTOU.
class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection pinned to a pre-validated public IP with TLS SNI verification."""

    def __init__(self, sni_host: str, pinned_ip: str, timeout: float) -> None:
        """Initialize pinned HTTPS connection to port 443.

        Args:
            sni_host: Validated public hostname for TLS SNI and Host header.
            pinned_ip: Pre-validated public IP address string.
            timeout: Socket timeout in seconds.
        """
        super().__init__(pinned_ip, 443, timeout=timeout, context=ssl.create_default_context())
        self._sni_host = sni_host
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        """Open TCP directly to the validated public IP and wrap with TLS SNI."""
        raw = socket.create_connection((self._pinned_ip, 443), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self._sni_host)


# Re-validates every redirect target against validate_public_url to stop redirect SSRF.
def safe_fetch(
    url: str,
    resolve_fn: Callable[[str, int], list[tuple]] = lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM),
    opener_fn: Optional[Callable[[str], tuple[int, str, bytes]]] = None,
) -> tuple[bool, int, str, bytes]:
    """Perform bounded GET-only HTTPS fetch with SSRF validation on every redirect.

    Args:
        url: Initial target URL.
        resolve_fn: DNS resolver callable for SSRF checks.
        opener_fn: Optional transport override for deterministic unit tests.

    Returns:
        Tuple of (ok, status_or_http_code, final_url_or_reason, body_bytes).
    """
    current = url
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,text/plain,application/json"}
    for _ in range(MAX_REDIRECTS + 1):
        ok, reason, ips = validate_public_url(current, resolve_fn=resolve_fn)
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
            conn = _PinnedHTTPSConnection(hostname, pinned_ip, FETCH_TIMEOUT)
            try:
                conn.request("GET", req_path, headers={**headers, "Host": hostname})
                resp = conn.getresponse()
                status, loc, body = resp.status, resp.getheader("Location", ""), resp.read(MAX_RAW_BYTES + 1)
            except (OSError, http.client.HTTPException) as err:
                return False, 502, f"upstream_error:{type(err).__name__}", b""
            finally:
                conn.close()
        if status in (301, 302, 303, 307, 308) and loc:
            current = urllib.parse.urljoin(current, loc)
            continue
        return True, status, current, body[:MAX_RAW_BYTES]
    return False, 400, "too_many_redirects", b""


# Handles authenticated GET /search and /fetch requests on 127.0.0.1 only.
class WebGatewayHandler(http.server.BaseHTTPRequestHandler):
    """HTTP handler for the Zone 2 restricted read-only web gateway."""

    server_version, sys_version = "web-gateway", ""

    def log_message(self, *_: Any) -> None:
        """Suppress default stderr HTTP logs."""

    # Sends a bounded JSON response tagged with the request correlation ID.
    def send_json(self, status: int, rid: str, payload: dict[str, Any]) -> None:
        """Send a JSON response with X-Web-Request-Id header.

        Args:
            status: HTTP status code.
            rid: Sanitized request correlation ID.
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

    # Authenticates bearer pass, enforces GET-only /search or /fetch, and writes an audit line.
    def do_GET(self) -> None:
        """Authenticate, validate, dispatch /search or /fetch, and audit."""
        rid = request_id(self.headers)
        shown = self.headers.get_all("Authorization") or [""]
        expected = f"Bearer {self.server.entry_pass}".encode()  # type: ignore[attr-defined]
        if len(shown) != 1 or not hmac.compare_digest(shown[0].encode("utf-8", "replace"), expected):
            say(f"req={rid} REFUSED wrong_pass {self.path.split('?')[0]}")
            return self.send_json(401, rid, {"error": "wrong_pass", "request_id": rid})
        if not allow_rate(getattr(self.server, "rate_limit", RATE_LIMIT_PER_MIN)):
            say(f"req={rid} REFUSED rate_limited {self.path.split('?')[0]}")
            return self.send_json(429, rid, {"error": "rate_limited", "request_id": rid})
        parsed = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/health":
            return self.send_json(200, rid, {"status": "ok", "request_id": rid})
        if parsed.path == "/search":
            return self._handle_search(rid, (qs.get("q") or [""])[0].strip())
        if parsed.path == "/fetch":
            return self._handle_fetch(rid, (qs.get("url") or [""])[0].strip())
        say(f"req={rid} REFUSED unknown_path {parsed.path[:40]}")
        return self.send_json(404, rid, {"error": "unknown_path", "request_id": rid})

    # Handles /search and fails closed (503) on upstream CAPTCHA/202 challenge responses.
    def _handle_search(self, rid: str, query: str) -> None:
        """Validate query, call upstream search, and fail closed on anti-bot challenges.

        Args:
            rid: Sanitized request correlation ID.
            query: Search query string.
        """
        if not query or len(query) > MAX_QUERY_LEN:
            say(f"req={rid} REFUSED bad_query /search")
            return self.send_json(400, rid, {"error": "bad_query", "request_id": rid})
        target = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(query)
        fetch_fn = getattr(self.server, "fetch_fn", safe_fetch)
        ok, st, info, body = fetch_fn(target)
        if not ok:
            say(f"req={rid} REFUSED {info} /search")
            return self.send_json(st, rid, {"error": info, "request_id": rid})
        if st != 200:
            say(f"req={rid} REFUSED search_provider_challenge_{st} html.duckduckgo.com/html/ bytes={len(body)}")
            return self.send_json(503, rid, {"error": "search_provider_challenge_or_unavailable", "upstream_status": st, "request_id": rid})
        items = parse_ddg_results(body.decode("utf-8", errors="replace"))
        say(f"req={rid} ALLOWED {st} html.duckduckgo.com/html/ bytes={len(body)} results={len(items)}")
        return self.send_json(200, rid, {"request_id": rid, "untrusted_web_results": items, "framing": "[UNTRUSTED_WEB_CONTENT]"})

    # Handles /fetch with SSRF validation, HTML stripping, and [UNTRUSTED_WEB_CONTENT] framing.
    def _handle_fetch(self, rid: str, url: str) -> None:
        """Fetch one public HTTPS URL and return sanitized plain text.

        Args:
            rid: Sanitized request correlation ID.
            url: Target public HTTPS URL.
        """
        fetch_fn = getattr(self.server, "fetch_fn", safe_fetch)
        ok, st, info, body = fetch_fn(url)
        if not ok:
            say(f"req={rid} REFUSED {info} /fetch")
            return self.send_json(st, rid, {"error": info, "request_id": rid})
        host_path = urllib.parse.urlsplit(info)
        text = extract_text(body.decode("utf-8", errors="replace"))
        say(f"req={rid} ALLOWED {st} {host_path.netloc}{host_path.path[:80]} bytes={len(body)}")
        return self.send_json(200, rid, {"request_id": rid, "url": info, "status": st, "untrusted_web_content": f"[UNTRUSTED_WEB_CONTENT]\n{text}\n[/UNTRUSTED_WEB_CONTENT]"})

    def do_OTHER(self) -> None:
        """Reject all non-GET HTTP methods with 405."""
        rid = request_id(self.headers)
        say(f"req={rid} REFUSED method_not_allowed {self.command}")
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
    parser = argparse.ArgumentParser(description="Zone 2 restricted read-only web gateway (ADR 0016).")
    parser.add_argument("--port", type=int, default=18086, help="loopback TCP port (default 18086)")
    args = parser.parse_args(argv)
    entry_pass = sys.stdin.readline().rstrip("\r\n")
    if not entry_pass:
        print("ERROR: session pass must be supplied on stdin", file=sys.stderr)
        return 2
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), WebGatewayHandler)
    srv.entry_pass = entry_pass  # type: ignore[attr-defined]
    print(f"READY {args.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
