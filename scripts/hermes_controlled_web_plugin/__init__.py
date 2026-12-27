#!/usr/bin/env python3
"""Hermes v1.1.1 native plugin exposing web_fetch and web_search via Zone 2 web_gateway.py.

  Deploy to: /sandbox/hermes-data/plugins/controlled_web/

Purpose:
    Exposes controlled, read-only public webpage retrieval (web_fetch) and search
    (web_search, overriding the unrestricted built-in tool) as native Hermes tools
    backed exclusively by the owner-activated Zone 2 web gateway (ADR 0016) at
    host.openshell.internal:18086. Keeps gateway credentials out of model prompts
    and preserves [UNTRUSTED_WEB_CONTENT] framing and request-ID audit correlation.

Usage Examples:
    Deployed inside hermes-dev at /sandbox/hermes-data/plugins/controlled_web/
    Enabled in /sandbox/hermes-data/config.yaml under plugins.entries.controlled-web.

Key Input Dependencies:
    - /sandbox/hermes-data/web-gateway.pass (0600 per-session gateway pass; never model key)
    - Zone 2 scripts/web_gateway.py listening on 127.0.0.1:18086 (host.openshell.internal:18086)
    - Python standard library only (http.client, json, pathlib, urllib.parse)

Output:
    Returns JSON strings containing request_id and [UNTRUSTED_WEB_CONTENT]-framed
    plain text, or structured error objects when the gateway is disabled or refuses a request.

Key Functions:
    gateway_configured() - Return True when the session web-gateway pass file is readable.
    call_gateway() - Send an authenticated GET request to the Zone 2 web gateway.
    handle_web_fetch() - Native Hermes handler for web_fetch(url).
    handle_web_search() - Native Hermes handler for web_search(query).
    register() - Register web_fetch and web_search in Hermes's native tool registry.
"""
from __future__ import annotations

import http.client
import json
from pathlib import Path
from typing import Any
import urllib.parse

GATEWAY_HOST = "host.openshell.internal"
GATEWAY_PORT = 18086
PASS_FILE = Path("/sandbox/hermes-data/web-gateway.pass")
TIMEOUT_SECS = 20

WEB_FETCH_SCHEMA: dict[str, Any] = {
    "name": "web_fetch",
    "description": (
        "Fetch a public HTTPS webpage through the owner-controlled read-only Zone 2 web gateway. "
        "Returns sanitized plain text framed as [UNTRUSTED_WEB_CONTENT] with an audit request_id. "
        "Blocks private IPs, localhost, metadata endpoints, and non-HTTPS URLs."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Public https:// URL to retrieve (read-only GET)."},
        },
        "required": ["url"],
    },
}

WEB_SEARCH_SCHEMA: dict[str, Any] = {
    "name": "web_search",
    "description": (
        "Search the public web through the owner-controlled read-only Zone 2 web gateway. "
        "Never connects directly from the sandbox. Returns [UNTRUSTED_WEB_CONTENT] results "
        "or an explicit error when the search provider is unavailable or throttled."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Public web search query string."},
        },
        "required": ["query"],
    },
}


def gateway_configured() -> bool:
    """Return True when the session web-gateway pass file is readable and non-empty.

    Returns:
        Boolean indicating whether the controlled web gateway pass is present.
    """
    try:
        return bool(PASS_FILE.read_text(encoding="utf-8").strip())
    except OSError:
        return False


# Calls the fixed Zone 2 gateway host/port over HTTP using the session bearer pass.
def call_gateway(endpoint: str, param_name: str, value: str, request_id: str = "") -> str:
    """Send an authenticated GET request to the Zone 2 web gateway.

    Args:
        endpoint: Fixed gateway endpoint name ('fetch' or 'search').
        param_name: Query parameter name ('url' or 'q').
        value: Caller-supplied URL or query string.
        request_id: Optional caller correlation ID.

    Returns:
        JSON string returned by the gateway or a structured error JSON string.
    """
    if endpoint not in ("fetch", "search"):
        return json.dumps({"error": "invalid_endpoint"})
    try:
        token = PASS_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return json.dumps({"error": "web_gateway_not_authorized", "detail": "Owner has not enabled web access."})
    if not token:
        return json.dumps({"error": "web_gateway_not_authorized", "detail": "Empty gateway pass."})
    path = f"/{endpoint}?{urllib.parse.urlencode({param_name: value.strip()})}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if request_id:
        headers["X-Request-Id"] = request_id.replace("\r", "").replace("\n", "")
    conn = http.client.HTTPConnection(GATEWAY_HOST, GATEWAY_PORT, timeout=TIMEOUT_SECS)
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        body = resp.read(65536).decode("utf-8", errors="replace")
        if resp.status != 200:
            return json.dumps({"error": f"gateway_http_{resp.status}", "status": resp.status, "detail": body[:500]})
        return body
    except (OSError, http.client.HTTPException) as err:
        return json.dumps({"error": "web_gateway_unreachable", "detail": f"Gateway disabled or revoked ({type(err).__name__})."})
    finally:
        conn.close()


def handle_web_fetch(args: dict[str, Any]) -> str:
    """Native Hermes handler for web_fetch(url).

    Args:
        args: Tool arguments dictionary containing 'url'.

    Returns:
        Gateway JSON response string with [UNTRUSTED_WEB_CONTENT] framing.
    """
    url = str(args.get("url", "")).strip()
    if not url:
        return json.dumps({"error": "missing_url"})
    return call_gateway("fetch", "url", url)


# Calls /search on the Zone 2 gateway and flags empty or throttled results explicitly.
def handle_web_search(args: dict[str, Any]) -> str:
    """Native Hermes handler for web_search(query).

    Args:
        args: Tool arguments dictionary containing 'query'.

    Returns:
        Gateway JSON response string, flagging empty/throttled provider responses explicitly.
    """
    query = str(args.get("query", "")).strip()
    if not query:
        return json.dumps({"error": "missing_query"})
    raw = call_gateway("search", "q", query)
    try:
        parsed = json.loads(raw)
    except ValueError:
        return raw
    if isinstance(parsed, dict) and parsed.get("untrusted_web_results") == []:
        parsed["status"] = "search_unavailable_or_empty"
        parsed["note"] = "Search provider returned 0 results (possible upstream throttling); use web_fetch(url) for direct public URLs."
        return json.dumps(parsed)
    return raw


# Registers web_fetch and overrides web_search in Hermes's native tool registry.
def register(ctx: Any) -> None:
    """Register web_fetch and web_search in Hermes's native tool registry.

    Args:
        ctx: Hermes plugin registration context.
    """
    ctx.register_tool(
        name="web_fetch",
        toolset="controlled_web",
        schema=WEB_FETCH_SCHEMA,
        handler=handle_web_fetch,
        check_fn=gateway_configured,
        description="Fetch a public HTTPS webpage through the Zone 2 read-only web gateway.",
        default_platforms=(),
    )
    ctx.register_tool(
        name="web_search",
        toolset="controlled_web",
        schema=WEB_SEARCH_SCHEMA,
        handler=handle_web_search,
        check_fn=gateway_configured,
        description="Search the public web through the Zone 2 read-only web gateway.",
        override=True,
        default_platforms=(),
    )
