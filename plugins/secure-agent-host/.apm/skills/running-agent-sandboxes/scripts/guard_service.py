#!/usr/bin/env python3
"""Live Zone 2 Guard (Nginx + oauth2-proxy + Microsoft Entra) fronting live openshelld.

  python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/guard_service.py start
  python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/guard_service.py status
  python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/guard_service.py stop

Purpose:
    Uses the Guard's pieces in guard_parts.py to run Nginx (HTTPS 127.0.0.1:9443) and pinned oauth2-proxy 7.15.6 (127.0.0.1:4180)
    with real Microsoft Entra ID sign-in and Agent.Owner role enforcement in front of the
    live openshelld gateway (127.0.0.1:18771). Keeps all listeners strictly on 127.0.0.1
    so remote access travels only through Tailscale (no open LAN/router ports).

Usage Examples:
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/guard_service.py start
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/guard_service.py status
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/guard_service.py stop

Key Input Dependencies:
    - ~/.config/secure-agent-host/guard.json and guard-client-secret (0600)
    - ~/Library/Caches/secure-agent-host/oauth2-proxy-7.15.6-darwin-arm64.tar.gz (SHA-256 verified)
    - /opt/homebrew/bin/nginx (1.31.11+) and /usr/bin/openssl
    - scripts/guard_parts.py and scripts/verify_inference_runtime.py

Output:
    Manages temp/guard-live/ (0700) with oauth2-proxy.pid, nginx.pid, oauth2-proxy.log,
    and nginx.log; prints clear READY / STOPPED / BLOCKED status lines.

Key Functions:
    guard_status() - Inspect live Guard listener and PID status on 9443 and 4180.
    start_guard() - Start oauth2-proxy (4180) and Nginx (9443) fronting openshelld (18771).
    stop_guard() - Stop live Guard Nginx and oauth2-proxy processes cleanly.
    main() - Parse start, stop, or status CLI action.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import project  # noqa: E402

ROOT = project.root()
SCRIPTS = ROOT / "scripts"  # the project's own programs
GUARD_DIR = ROOT / "temp" / "guard-live"
GUARD_PORT = 9443
CHECKER_PORT = 4180
UPSTREAM_PORT = 18771

sys.path.insert(0, str(SCRIPTS))
import guard_parts  # noqa: E402
import verify_inference_runtime as vir  # noqa: E402


# Checks whether Nginx (9443) and oauth2-proxy (4180) are currently listening on loopback.
def guard_status() -> dict[str, Any]:
    """Inspect live Guard listener and PID status on 9443 and 4180.

    Returns:
        Dictionary with nginx_up, checker_up, ready, and listener details.
    """
    ng = vir.listener_records(GUARD_PORT)
    ck = vir.listener_records(CHECKER_PORT)
    return {
        "nginx_up": bool(ng),
        "checker_up": bool(ck),
        "ready": bool(ng and ck),
        "nginx_pid": ng[0]["pid"] if ng else None,
        "checker_pid": ck[0]["pid"] if ck else None,
        "url": f"https://localhost:{GUARD_PORT}/",
        "upstream": f"127.0.0.1:{UPSTREAM_PORT}",
    }


# Starts pinned oauth2-proxy (4180) and Nginx (9443) fronting live openshelld (18771).
def start_guard(upstream_port: int = UPSTREAM_PORT) -> int:
    """Start oauth2-proxy (4180) and Nginx (9443) fronting openshelld (18771).

    Args:
        upstream_port: Local openshelld TCP port (default 18771).

    Returns:
        0 on READY, 3 if prerequisites are missing, 1 on startup failure.
    """
    st = guard_status()
    if st["ready"]:
        print(f"Guard READY (reused): Nginx PID {st['nginx_pid']} (127.0.0.1:{GUARD_PORT}) -> oauth2-proxy PID {st['checker_pid']} (127.0.0.1:{CHECKER_PORT}) -> openshelld (127.0.0.1:{upstream_port})")
        return 0
    if not parts.CONFIG.is_file() or not parts.SECRET.is_file():
        print("BLOCKED: Entra Guard config missing in ~/.config/secure-agent-host/ (run check_guard_entra.py setup).")
        return 3
    if not parts.verified():
        print("BLOCKED: Pinned oauth2-proxy archive missing or checksum mismatch in ~/Library/Caches/secure-agent-host/.")
        return 3
    nginx_info = parts.find_nginx()
    if not nginx_info:
        print("BLOCKED: Nginx 1.31.11+ not found on PATH.")
        return 3
    GUARD_DIR.mkdir(parents=True, exist_ok=True)
    GUARD_DIR.chmod(0o700)
    ids = json.loads(parts.CONFIG.read_text(encoding="utf-8"))
    if not (GUARD_DIR / "oauth2-proxy").is_file() or not (GUARD_DIR / "cookie.secret").is_file():
        parts.unpack(GUARD_DIR)
    if not (GUARD_DIR / "site.crt").is_file() or not (GUARD_DIR / "site.key").is_file():
        parts.make_keys(GUARD_DIR, parts.SITE)
    (GUARD_DIR / "nginx.conf").write_text(parts.nginx_settings(GUARD_DIR, GUARD_PORT, CHECKER_PORT, upstream_port, parts.SITE))
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ}
    ck_cmd = [str(GUARD_DIR / "oauth2-proxy"), *parts.settings(GUARD_DIR, CHECKER_PORT, ids)]
    ck_proc = subprocess.Popen(ck_cmd, stdout=(GUARD_DIR / "oauth2-proxy.log").open("a"), stderr=subprocess.STDOUT, env=env, start_new_session=True)
    (GUARD_DIR / "oauth2-proxy.pid").write_text(f"{ck_proc.pid}\n")
    if not parts.wait_for(CHECKER_PORT, ck_proc):
        print(f"ERROR: oauth2-proxy failed to start on 127.0.0.1:{CHECKER_PORT}; check {GUARD_DIR / 'oauth2-proxy.log'}")
        stop_guard()
        return 1
    ng_cmd = parts.nginx_command(GUARD_DIR)
    ng_proc = subprocess.Popen(ng_cmd, stdout=(GUARD_DIR / "nginx.log").open("a"), stderr=subprocess.STDOUT, env=env, start_new_session=True)
    (GUARD_DIR / "nginx.pid").write_text(f"{ng_proc.pid}\n")
    if not parts.wait_for(GUARD_PORT, ng_proc):
        print(f"ERROR: Nginx failed to start on 127.0.0.1:{GUARD_PORT}; check {GUARD_DIR / 'nginx.log'}")
        stop_guard()
        return 1
    print(f"Guard READY: Nginx PID {ng_proc.pid} (https://localhost:{GUARD_PORT}/) -> oauth2-proxy PID {ck_proc.pid} (127.0.0.1:{CHECKER_PORT}) -> openshelld (127.0.0.1:{upstream_port})")
    return 0


# Terminates only the Guard Nginx and oauth2-proxy processes started by this script.
def stop_guard() -> int:
    """Stop live Guard Nginx and oauth2-proxy processes cleanly.

    Returns:
        0 on clean stop.
    """
    stopped: list[str] = []
    for name in ("nginx", "oauth2-proxy"):
        pfile = GUARD_DIR / f"{name}.pid"
        if not pfile.is_file():
            continue
        try:
            pid = int(pfile.read_text(encoding="utf-8").strip())
            os.killpg(pid, signal.SIGTERM)
            stopped.append(f"{name}:{pid}")
        except (ValueError, ProcessLookupError, PermissionError):
            pass
        pfile.unlink(missing_ok=True)
    print(f"Guard stopped: {', '.join(stopped)}" if stopped else "Guard was not running.")
    return 0


# CLI entry point for start, stop, and status actions on the live Guard service.
def main(argv: Optional[list[str]] = None) -> int:
    """Parse start, stop, or status CLI action.

    Args:
        argv: Optional CLI argument list.

    Returns:
        Exit code.
    """
    parser = argparse.ArgumentParser(description="Manage live Zone 2 Guard (Nginx + oauth2-proxy + Entra).")
    parser.add_argument("action", choices=("start", "stop", "status"))
    args = parser.parse_args(argv)
    if args.action == "start":
        return start_guard()
    if args.action == "stop":
        return stop_guard()
    st = guard_status()
    print(json.dumps(st, indent=2))
    return 0 if st["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
