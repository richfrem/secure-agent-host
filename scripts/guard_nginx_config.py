#!/usr/bin/env python3
"""Hardened Nginx configuration generator for Zone 2 Guard fronting Hermes Webapp.

  python3 scripts/guard_nginx_config.py --check

Purpose:
    Generates the Nginx configuration run by the dedicated non-admin `agentguard`
    account in Zone 2. Keeps every Nginx listener strictly on loopback (127.0.0.1:9444
    for Tailscale Serve TLS termination and 127.0.0.1:9443 TLS 1.3 for local checks),
    enforces Microsoft Entra OIDC + Agent.Owner auth via oauth2-proxy on every HTTP and
    WebSocket route, enforces strict Host/Origin/Sec-Fetch-Site CSRF defenses, explicitly
    blocks unrestricted host-terminal and management/config mutation routes (403), strips
    browser cookies and untrusted headers before proxying to OpenShell's authenticated
    Hermes ingress (127.0.0.1:18772), and injects the agentguard-only Hermes session token.

Usage Examples:
    python3 scripts/guard_nginx_config.py --check
    from guard_nginx_config import build_guard_nginx_conf, detect_tailscale_dns

Key Input Dependencies:
    - Python standard library only: json, re, shutil, subprocess, pathlib
    - Optional tailscale CLI for read-only MagicDNS detection

Output:
    Returns hardened nginx.conf text suitable for `nginx -t` and agentguard LaunchDaemon.

Key Functions:
    detect_tailscale_dns() - Read the local device's private Tailscale MagicDNS hostname.
    _security_headers() - Return standard hardening response headers preserved across locations.
    _blocked_routes_block() - Return Nginx location rules blocking terminal and admin routes.
    _oauth2_locations_block() - Return Nginx location rules for oauth2-proxy auth endpoints.
    _proxy_common_headers() - Return safe proxy headers forwarded to Hermes (no cookies).
    _server_block() - Render one Nginx server block for either Tailscale Serve or local TLS.
    build_guard_nginx_conf() - Render complete hardened nginx.conf for agentguard.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

BLOCKED_PREFIXES = (
    "/api/host-terminal",
    "/api/pty",
    "/api/webapp/access",
    "/api/pairing",
    "/api/webhooks",
    "/api/oauth",
    "/api/cloud",
    "/api/mcp",
    "/api/cron",
    "/api/transfer",
    "/api/uploads",
    "/api/peer",
    "/api/git",
    "/api/env",
    "/api/ops",
    "/api/relay",
)


# Detects this machine's private MagicDNS hostname via read-only `tailscale status --json`.
def detect_tailscale_dns() -> Optional[str]:
    """Read the local device's private Tailscale MagicDNS hostname if connected.

    Returns:
        Lowercase MagicDNS hostname without trailing dot, or None if unavailable.
    """
    ts_bin = shutil.which("tailscale") or "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    if not Path(ts_bin).is_file():
        return None
    proc = subprocess.run([ts_bin, "status", "--json"], capture_output=True, text=True, check=False, timeout=5)
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return None
    dns = ((data.get("Self") or {}).get("DNSName") or "").strip().rstrip(".").lower()
    return dns or None


# Emits standard HTTP hardening headers (repeated in locations that add Cache-Control).
def _security_headers(indent: str = "    ") -> str:
    """Return standard security response headers for Guard server and location blocks.

    Args:
        indent: Leading whitespace indentation matching the enclosing Nginx block.

    Returns:
        Nginx add_header directives.
    """
    return (
        f'{indent}add_header Strict-Transport-Security "max-age=31536000" always;\n'
        f'{indent}add_header X-Frame-Options "DENY" always;\n'
        f'{indent}add_header Content-Security-Policy "frame-ancestors \'none\'" always;\n'
        f'{indent}add_header X-Content-Type-Options "nosniff" always;\n'
        f'{indent}add_header Referrer-Policy "no-referrer" always;\n'
    )


# Explicitly blocks unrestricted host terminal and admin/config mutation APIs at Guard.
def _blocked_routes_block() -> str:
    """Return Nginx location blocks denying terminal and admin/management endpoints.

    Returns:
        Nginx configuration snippet returning 403 for disallowed routes.
    """
    lines = [f"    location ^~ {prefix} {{ return 403; }}" for prefix in BLOCKED_PREFIXES]
    return "\n".join(lines) + "\n"


# Formats the four public/internal oauth2-proxy locations behind Nginx.
def _oauth2_locations_block(host_header: str) -> str:
    """Return Nginx location blocks for oauth2-proxy authentication endpoints.

    Args:
        host_header: Public host authority (e.g. '<host>.ts.net' or 'localhost:9443').

    Returns:
        Nginx configuration snippet for /oauth2/* endpoints and @signin redirect.
    """
    hdrs = (
        "      proxy_http_version 1.1;\n"
        '      proxy_set_header Connection "";\n'
        f"      proxy_set_header Host {host_header};\n"
        "      proxy_set_header X-Real-IP $remote_addr;\n"
        "      proxy_set_header X-Forwarded-For $remote_addr;\n"
        "      proxy_set_header X-Forwarded-Proto https;\n"
        f"      proxy_set_header X-Forwarded-Host {host_header};\n"
        "      proxy_set_header X-Forwarded-Uri $request_uri;\n"
    )
    return (
        "    location = /oauth2/auth {\n"
        "      internal;\n"
        "      auth_request off;\n"
        "      proxy_pass_request_headers off;\n"
        f"{hdrs}"
        "      proxy_set_header Cookie $http_cookie;\n"
        "      proxy_set_header X-Forwarded-Method $request_method;\n"
        '      proxy_set_header Content-Length "";\n'
        "      proxy_pass_request_body off;\n"
        "      proxy_pass http://oauth2_checker;\n"
        "    }\n"
        "    location = /oauth2/start {\n"
        "      auth_request off;\n"
        f"{hdrs}"
        "      proxy_pass http://oauth2_checker;\n"
        "    }\n"
        "    location = /oauth2/callback {\n"
        "      auth_request off;\n"
        f"{hdrs}"
        "      proxy_pass http://oauth2_checker;\n"
        "    }\n"
        "    location = /oauth2/sign_out {\n"
        "      auth_request off;\n"
        f"{hdrs}"
        "      proxy_pass http://oauth2_checker;\n"
        "    }\n"
        "    location @signin { auth_request off; return 302 /oauth2/start?rd=/; }\n"
    )


# Builds the narrow set of headers forwarded to Hermes (never cookies or X-Forwarded-*).
def _proxy_common_headers(token_conf_path: Path, hermes_port: int, websocket: bool = False) -> str:
    """Return safe proxy headers forwarded to Hermes inside the sandbox.

    Strips browser cookies, Authorization, and X-Forwarded-* headers, pins Host/Origin
    to Hermes's loopback listener, and injects agentguard's 0600 session token.

    Args:
        token_conf_path: Path to agentguard's 0600 hermes-token.conf snippet.
        hermes_port: Loopback port Hermes Webapp binds inside the sandbox (9120).
        websocket: When False, clear Connection header so HTTP/1.1 keepalive pooling works.

    Returns:
        Nginx proxy header directives.
    """
    safe = ("Accept", "Accept-Language", "Content-Type", "Range", "User-Agent")
    passed = "".join(f"      proxy_set_header {n} $http_{n.lower().replace('-', '_')};\n" for n in safe)
    conn_hdr = "" if websocket else '      proxy_set_header Connection "";\n'
    return (
        "      proxy_pass_request_headers off;\n"
        "      proxy_http_version 1.1;\n"
        f"{conn_hdr}"
        f"      proxy_set_header Host 127.0.0.1:{hermes_port};\n"
        f'      proxy_set_header Origin "http://127.0.0.1:{hermes_port}";\n'
        f'      include "{token_conf_path}";\n'
        f"{passed}"
    )


# Renders one hardened Nginx server block (either Tailscale Serve HTTP loopback or local TLS).
def _server_block(
    listen_spec: str,
    server_name: str,
    host_header: str,
    hermes_port: int,
    token_conf_path: Path,
) -> str:
    """Render one hardened Nginx server block fronting Hermes Webapp via OpenShell ingress.

    Args:
        listen_spec: Nginx listen directive arguments (e.g. '127.0.0.1:9444' or '127.0.0.1:9443 ssl').
        server_name: Allowed Host name for this virtual host.
        host_header: Public host authority for OAuth redirect and CSRF checks.
        hermes_port: Sandbox loopback Hermes Webapp port (9120).
        token_conf_path: Path to agentguard's 0600 hermes-token.conf.

    Returns:
        Nginx server block text.
    """
    common = _proxy_common_headers(token_conf_path, hermes_port, websocket=False)
    ws_common = _proxy_common_headers(token_conf_path, hermes_port, websocket=True)
    sec_srv = _security_headers("    ")
    sec_loc = _security_headers("      ")
    blocked = _blocked_routes_block()
    oauth2 = _oauth2_locations_block(host_header)
    return (
        f"  server {{\n"
        f"    listen {listen_spec};\n"
        f"    server_name {server_name};\n"
        f"{sec_srv}"
        "    if ($other_website) { return 403; }\n"
        "    if ($cross_site) { return 403; }\n"
        "    auth_request /oauth2/auth;\n"
        "    error_page 401 = @signin;\n"
        f"{blocked}"
        "    location ^~ /api/config {\n"
        "      if ($request_method != GET) { return 403; }\n"
        f"{common}"
        "      proxy_pass http://hermes_ingress;\n"
        "    }\n"
        "    location ^~ /api/profiles {\n"
        "      if ($request_method != GET) { return 403; }\n"
        f"{common}"
        "      proxy_pass http://hermes_ingress;\n"
        "    }\n"
        "    location = /api/webapp/socket-ticket {\n"
        '      if ($arg_socket != "gateway") { return 403; }\n'
        f"{common}"
        "      proxy_pass http://hermes_ingress;\n"
        "    }\n"
        "    location = /api/ws {\n"
        '      if ($http_origin = "") { return 403; }\n'
        f"{ws_common}"
        "      proxy_set_header Upgrade $http_upgrade;\n"
        '      proxy_set_header Connection "upgrade";\n'
        "      proxy_set_header Sec-WebSocket-Key $http_sec_websocket_key;\n"
        "      proxy_set_header Sec-WebSocket-Version $http_sec_websocket_version;\n"
        "      proxy_set_header Sec-WebSocket-Protocol $http_sec_websocket_protocol;\n"
        "      proxy_read_timeout 3600s;\n"
        "      proxy_send_timeout 3600s;\n"
        "      proxy_pass http://hermes_ingress;\n"
        "    }\n"
        "    location ^~ /assets/ {\n"
        "      limit_req zone=hermes_assets burst=500;\n"
        "      limit_req_log_level info;\n"
        f"{common}"
        "      proxy_cache hermes_cache;\n"
        "      proxy_cache_valid 200 1h;\n"
        "      proxy_cache_lock on;\n"
        "      proxy_hide_header Cache-Control;\n"
        f"{sec_loc}"
        '      add_header Cache-Control "private, max-age=31536000, immutable" always;\n'
        "      proxy_pass http://hermes_ingress;\n"
        "    }\n"
        "    location / {\n"
        f"{common}"
        "      proxy_hide_header Cache-Control;\n"
        f"{sec_loc}"
        '      add_header Cache-Control "no-store" always;\n'
        "      proxy_pass http://hermes_ingress;\n"
        "    }\n"
        f"{oauth2}"
        "  }\n"
    )


# Builds complete hardened nginx.conf for agentguard (Tailscale Serve 9444 + local TLS 9443).
def build_guard_nginx_conf(
    folder: Path,
    site: str,
    checker_port: int = 4180,
    ingress_port: int = 18772,
    tls_port: int = 9443,
    http_port: int = 9444,
    hermes_port: int = 9120,
    token_conf_path: Optional[Path] = None,
) -> str:
    """Render complete hardened nginx.conf for agentguard.

    Args:
        folder: agentguard 0700 state directory (holds PID, temps, TLS certs, logs).
        site: Public MagicDNS site name (e.g. '<host>.ts.net') or 'localhost'.
        checker_port: Loopback oauth2-proxy port (default 4180).
        ingress_port: Loopback OpenShell forward port to Hermes (default 18772).
        tls_port: Loopback HTTPS port for local Guard checks (default 9443).
        http_port: Loopback HTTP port behind Tailscale Serve TLS (default 9444).
        hermes_port: Sandbox loopback Hermes Webapp port (default 9120).
        token_conf_path: Path to agentguard's 0600 hermes-token.conf.

    Returns:
        Full nginx.conf text.
    """
    tok = token_conf_path or (folder / "hermes-token.conf")
    public_host = site if site != "localhost" else f"localhost:{tls_port}"
    allowed_origins = [re.escape(f"https://{public_host}")]
    if site != "localhost":
        allowed_origins.append(re.escape(f"https://localhost:{tls_port}"))
    origin_rules = "\n".join(f'    "~^[A-Z]+ {pat}$" 0;' for pat in allowed_origins)
    tls_server = _server_block(
        f"127.0.0.1:{tls_port} ssl", f"localhost {site}" if site != "localhost" else "localhost",
        public_host, hermes_port, tok,
    )
    ts_server = ""
    if site != "localhost":
        ts_server = (
            f"  server {{ listen 127.0.0.1:{http_port} default_server; return 444; }}\n"
            + _server_block(f"127.0.0.1:{http_port}", site, site, hermes_port, tok)
        )
    return (
        "daemon off;\n"
        "worker_processes 1;\n"
        f'pid "{folder}/nginx.pid";\n'
        "error_log stderr warn;\n"
        "events { worker_connections 1024; }\n"
        "http {\n"
        f'  access_log "{folder}/nginx-access.log";\n'
        "  server_tokens off;\n"
        "  absolute_redirect off;\n"
        "  port_in_redirect off;\n"
        f'  client_body_temp_path "{folder}/t1"; proxy_temp_path "{folder}/t2"; '
        f'fastcgi_temp_path "{folder}/t3"; uwsgi_temp_path "{folder}/t4"; scgi_temp_path "{folder}/t5";\n'
        f'  proxy_cache_path "{folder}/cache" levels=1:2 keys_zone=hermes_cache:10m max_size=64m inactive=60m use_temp_path=off;\n'
        "  limit_req_zone $binary_remote_addr zone=hermes_assets:1m rate=50r/s;\n"
        f'  ssl_certificate "{folder}/tls.crt";\n'
        f'  ssl_certificate_key "{folder}/tls.key";\n'
        "  ssl_protocols TLSv1.3;\n"
        "  proxy_buffer_size 16k; proxy_buffers 8 16k;\n"
        f"  upstream hermes_ingress {{ server 127.0.0.1:{ingress_port}; keepalive 8; }}\n"
        f"  upstream oauth2_checker {{ server 127.0.0.1:{checker_port}; keepalive 16; }}\n"
        '  map "$request_method $http_origin" $other_website {\n'
        "    default 1;\n"
        '    "~^(GET|HEAD) $" 0;\n'
        f"{origin_rules}\n"
        "  }\n"
        '  map "$http_sec_fetch_site $http_sec_fetch_mode $http_sec_fetch_dest $request_method $uri" $cross_site {\n'
        "    default 0;\n"
        '    "~^cross-site navigate document GET /(?!oauth2/)" 0;\n'
        '    "~^cross-site [^ ]* [^ ]* [^ ]+ /oauth2/(callback|start)$" 0;\n'
        '    "~^cross-site " 1;\n'
        "  }\n"
        f"  server {{ listen 127.0.0.1:{tls_port} ssl default_server; return 444; }}\n"
        f"{tls_server}"
        f"{ts_server}"
        "}\n"
    )
