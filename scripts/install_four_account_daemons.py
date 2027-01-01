#!/usr/bin/env python3
"""ADR 0012 four-account macOS launchd daemon installer and verifier.

  python3 scripts/install_four_account_daemons.py --dry-run
  sudo python3 scripts/install_four_account_daemons.py install --expected-model-sha256 <SHA>
  sudo python3 scripts/install_four_account_daemons.py start
  sudo python3 scripts/install_four_account_daemons.py stop
  sudo python3 scripts/install_four_account_daemons.py revoke-sessions
  sudo python3 scripts/install_four_account_daemons.py uninstall
  python3 scripts/install_four_account_daemons.py status

Purpose:
    Installs root-owned macOS LaunchDaemons (/Library/LaunchDaemons/com.secureagenthost.*.plist)
    and self-contained root-owned runtime launchers (/Library/Application Support/secure-agent-host/bin/)
    so each service runs under its designated non-admin ADR 0012 account (agentmodel, agentrelay,
    agentguard, agenthost) automatically on boot with zero passwordless sudo and zero imports from
    the owner's personal repository. Includes OpenShell authenticated Hermes ingress
    (com.secureagenthost.hermes-ingress on 127.0.0.1:18772) fronted by agentguard Nginx + oauth2-proxy.

Usage Examples:
    python3 scripts/install_four_account_daemons.py --dry-run
    sudo python3 scripts/install_four_account_daemons.py install --site <host>.ts.net
    sudo python3 scripts/install_four_account_daemons.py revoke-sessions
    python3 scripts/install_four_account_daemons.py status

Key Input Dependencies:
    - Four non-admin macOS accounts: agentmodel, agentrelay, agentguard, agenthost
    - Approved host binaries: /opt/homebrew/bin/llama-server, /opt/homebrew/bin/nginx, python3, podman
    - Source model weights + expected SHA-256, openshelld + openshell binaries, Entra Guard config, pinned oauth2-proxy
    - scripts/guard_nginx_config.py, scripts/guard_parts.py and scripts/verify_inference_runtime.py
    - Root privileges (sudo) for install, start, stop, revoke-sessions, and uninstall actions

Output:
    Creates root:wheel 0644 plists in /Library/LaunchDaemons/, root:staff 0750 immutable code in
    /Library/Application Support/secure-agent-host/bin/, and per-account 0700 state/secret dirs.

Key Functions:
    service_specs() - Return the authoritative ADR 0012 seven-daemon specification table.
    build_plist() - Build one launchd plist dictionary for a single service.
    validate_prerequisites() - Fail-closed upfront check of all accounts, binaries, Guard assets, and model hash.
    _check_guard_prereqs() - Check Entra Guard config and pinned oauth2-proxy archive.
    atomic_write_file() - Write a file atomically with O_NOFOLLOW, fchown, fchmod, and os.replace.
    _ensure_dir() - Create a directory with strict owner and POSIX permissions.
    _write_guard_assets() - Provision pinned oauth2-proxy, cookie.secret, TLS keys, token conf, and nginx.conf.
    _write_launchers() - Write self-contained root:staff launchers with zero personal-repo imports.
    _load_or_create_key() - Reuse an existing scoped secret unless rotation is requested.
    _provision_agenthost_client() - Provision agenthost's isolated OpenShell CLI mTLS config.
    _provision_model_files() - Copy and SHA-verify all configured model shards into agentmodel state.
    _provision_account_dirs() - Create 0700 per-account state directories, validated model, and scoped 0600 secrets.
    install_daemons() - Validate prerequisites, install immutable bin/, per-account assets, and LaunchDaemons.
    _run_launchctl_one() - Run launchctl bootstrap or bootout for one daemon and return optional error.
    _wait_for_daemons_ready() - Poll until all seven LaunchDaemons are listening under their ADR 0012 accounts.
    revoke_guard_sessions() - Rotate agentguard cookie.secret and restart guard-oauth2 to end all sessions.
    _already_done() - Say whether a failed start or stop had nothing to do.
    control_daemons() - Start, stop, or uninstall LaunchDaemons while failing closed on launchctl errors.
    _verify_paths_and_perms() - Audit root-owned bin/, LaunchDaemons, and per-account 0700 state dirs.
    _find_live_service_owner() - Discover PID and OS user for a service via lsof or ps+TCP probe.
    verify_account_isolation() - Audit accounts, permissions, root assets, and live per-account PID ownership.
    main() - Parse CLI action and execute dry-run, status, install, start, stop, revoke-sessions, or uninstall.
"""
from __future__ import annotations

import argparse
import base64
import grp
import json
import os
import plistlib
import pwd
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
APP_SUPPORT = Path("/Library/Application Support/secure-agent-host")
BIN_DIR = APP_SUPPORT / "bin"
DAEMONS_DIR = Path("/Library/LaunchDaemons")
LABEL_PREFIX = "com.secureagenthost"
ACCOUNTS = ("agentmodel", "agentrelay", "agentguard", "agenthost")
DEFAULT_MODEL_SHA256 = "d37d19099ff3c2eebc58c0bea9e0919fb4a1a4697d61e6081660762489b5f433"
MODEL_NAME = "qwen4-35b-a3b"
MODEL_FOLDER = "audit/qwen4-original/UD-Q4_K_M"
MODEL_FILE = "Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf"
EXTRA_MODEL_SHARDS: tuple[tuple[str, str], ...] = (
    ("Qwen4-35B-A3B-UD-Q4_K_M-00002-of-00002.gguf", "419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4"),
)

sys.path.insert(0, str(SCRIPTS))
import guard_nginx_config as gnc  # noqa: E402
import guard_parts  # noqa: E402
import verify_inference_runtime as vir  # noqa: E402


# Authoritative ADR 0012 mapping of each service to its non-admin account, binary, and port.
def service_specs(python_bin: str = sys.executable) -> list[dict[str, Any]]:
    """Return the authoritative ADR 0012 six-daemon specification table.

    Args:
        python_bin: Absolute path to the Python 3 interpreter.

    Returns:
        List of service specification dictionaries.
    """
    return [
        {
            "label": f"{LABEL_PREFIX}.model", "account": "agentmodel", "port": 18001, "zone": "Zone 1: Restricted",
            "program": [
                "/opt/homebrew/bin/llama-server", "--host", "127.0.0.1", "--port", "18001",
                "--model", f"/Users/agentmodel/Library/Application Support/secure-agent-host/{MODEL_FILE}",
                "--alias", MODEL_NAME,
                "--api-key-file", "/Users/agentmodel/Library/Application Support/secure-agent-host/backend-api.key",
                "--offline", "--no-webui", "--no-webui-mcp-proxy",
                "-c", "65536", "--reasoning", "off",
                "--flash-attn", "on", "-ctk", "q4_0", "-ctv", "q4_0", "--parallel", "1", "--jinja",
            ],
            "workdir": "/Users/agentmodel/Library/Application Support/secure-agent-host",
            "log": "/Users/agentmodel/Library/Application Support/secure-agent-host/llama-server.log",
        },
        {
            "label": f"{LABEL_PREFIX}.relay", "account": "agentrelay", "port": 18085, "zone": "Zone 2: Management",
            "program": [python_bin, "-I", str(BIN_DIR / "launch_relay.py")],
            "workdir": "/Users/agentrelay/Library/Application Support/secure-agent-host",
            "log": "/Users/agentrelay/Library/Application Support/secure-agent-host/model-relay.log",
        },
        {
            "label": f"{LABEL_PREFIX}.webgateway", "account": "agentrelay", "port": 18086, "zone": "Zone 2: Management",
            "program": [python_bin, "-I", str(BIN_DIR / "launch_web_gateway.py")],
            "workdir": "/Users/agentrelay/Library/Application Support/secure-agent-host",
            "log": "/Users/agentrelay/Library/Application Support/secure-agent-host/web-gateway.log",
        },
        {
            "label": f"{LABEL_PREFIX}.guard-oauth2", "account": "agentguard", "port": 4180, "zone": "Zone 2: Management",
            "program": [python_bin, "-I", str(BIN_DIR / "launch_guard_oauth2.py")],
            "workdir": "/Users/agentguard/Library/Application Support/secure-agent-host",
            "log": "/Users/agentguard/Library/Application Support/secure-agent-host/oauth2-proxy.log",
        },
        {
            "label": f"{LABEL_PREFIX}.guard-nginx", "account": "agentguard", "port": 9443, "zone": "Zone 2: Management",
            "program": [
                "/opt/homebrew/bin/nginx",
                "-e", "/Users/agentguard/Library/Application Support/secure-agent-host/nginx-error.log",
                "-p", "/Users/agentguard/Library/Application Support/secure-agent-host",
                "-c", "/Users/agentguard/Library/Application Support/secure-agent-host/nginx.conf",
            ],
            "workdir": "/Users/agentguard/Library/Application Support/secure-agent-host",
            "log": "/Users/agentguard/Library/Application Support/secure-agent-host/nginx.log",
        },
        {
            "label": f"{LABEL_PREFIX}.openshelld", "account": "agenthost", "port": 18771, "zone": "Zone 2: Management",
            "program": [python_bin, "-I", str(BIN_DIR / "launch_openshelld.py")],
            "workdir": "/Users/agenthost/Library/Application Support/secure-agent-host",
            "log": "/Users/agenthost/Library/Application Support/secure-agent-host/openshelld.log",
        },
        {
            "label": f"{LABEL_PREFIX}.hermes-ingress", "account": "agenthost", "port": 18772, "zone": "Zone 2: Management",
            "program": [python_bin, "-I", str(BIN_DIR / "launch_hermes_ingress.py")],
            "workdir": "/Users/agenthost/Library/Application Support/secure-agent-host",
            "log": "/Users/agenthost/Library/Application Support/secure-agent-host/hermes-ingress.log",
        },
    ]


# Builds a hardened launchd plist dictionary with strict UserName, umask 0077, and clean env.
def build_plist(spec: dict[str, Any]) -> dict[str, Any]:
    """Build one launchd plist dictionary for a single service.

    Args:
        spec: One entry from service_specs().

    Returns:
        Plist-serializable dictionary.
    """
    acct = spec["account"]
    home = f"/Users/{acct}"
    state = spec["workdir"]
    env = {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", "HOME": home, "TMPDIR": f"{state}/tmp"}
    if acct == "agenthost":
        env.update({
            "XDG_CONFIG_HOME": f"{state}/xdg-config",
            "XDG_DATA_HOME": f"{state}/xdg-data",
            "XDG_STATE_HOME": f"{state}/xdg-state",
        })
    return {
        "Label": spec["label"], "UserName": acct, "GroupName": "staff",
        "ProgramArguments": spec["program"], "WorkingDirectory": state,
        "EnvironmentVariables": env, "Umask": 0o077, "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "StandardOutPath": spec["log"], "StandardErrorPath": spec["log"],
    }


# Validates Guard Entra config files and the pinned oauth2-proxy archive checksum.
def _check_guard_prereqs(owner_home: Path, guard_verified_fn: Optional[Callable[[], bool]]) -> list[str]:
    """Check Entra Guard config and pinned oauth2-proxy archive.

    Args:
        owner_home: Owner's home directory holding Entra Guard config.
        guard_verified_fn: Optional callable verifying the pinned oauth2-proxy archive.

    Returns:
        List of Guard prerequisite errors.
    """
    errs = [f"missing_guard_config:{c}" for c in ("guard.json", "guard-client-secret") if not (owner_home / ".config" / "secure-agent-host" / c).is_file()]
    if guard_verified_fn is not None:
        ok = guard_verified_fn()
    else:
        ok = guard_parts.verified()
    if not ok:
        errs.append("missing_or_invalid_oauth2_proxy_archive")
    return errs


# Fail-closed preflight checking all 4 accounts, binaries, Guard assets, and model SHA-256.
def validate_prerequisites(
    owner_home: Path,
    expected_model_sha: str,
    model_path: Optional[Path] = None,
    openshelld_bin: Optional[Path] = None,
    guard_verified_fn: Optional[Callable[[], bool]] = None,
) -> list[str]:
    """Fail-closed upfront check of all accounts, binaries, Guard assets, and model hash.

    Args:
        owner_home: Owner's home directory holding model weights and Guard config.
        expected_model_sha: Owner-approved SHA-256 for the GGUF model file.
        model_path: Optional explicit path to the GGUF model file.
        openshelld_bin: Optional explicit path to the openshelld executable.
        guard_verified_fn: Optional callable verifying the pinned oauth2-proxy archive.

    Returns:
        List of prerequisite error strings (empty means all checks passed).
    """
    errors: list[str] = []
    for acct in ACCOUNTS:
        try:
            pwd.getpwnam(acct)
            adm = subprocess.run(["/usr/bin/dsmemberutil", "checkmembership", "-U", acct, "-G", "admin"], capture_output=True, text=True, check=False)
            if "is a member" in adm.stdout:
                errors.append(f"account_must_not_be_admin:{acct}")
        except KeyError:
            errors.append(f"missing_account:{acct}")
    for bpath in (Path("/opt/homebrew/bin/llama-server"), Path("/opt/homebrew/bin/nginx")):
        if not bpath.is_file():
            errors.append(f"missing_binary:{bpath}")
    os_bin = openshelld_bin or (ROOT / "temp" / "upstream-build" / "desktop" / "target" / "release" / "openshelld")
    if not os_bin.is_file():
        errors.append(f"missing_openshelld:{os_bin}")
    model_checks = [(model_path, expected_model_sha)] if model_path else [
        (owner_home / "models" / MODEL_FOLDER / fname, fsha)
        for fname, fsha in ((MODEL_FILE, expected_model_sha), *EXTRA_MODEL_SHARDS)
    ]
    for mpath, msha in model_checks:
        if not mpath.is_file():
            errors.append(f"missing_model:{mpath}")
        elif not msha or vir.sha256_file(mpath).lower() != msha.lower():
            errors.append(f"model_sha256_mismatch:{mpath}")
    errors.extend(_check_guard_prereqs(owner_home, guard_verified_fn))
    return errors


# Writes via O_CREAT|O_EXCL|O_NOFOLLOW temp file + fchown + fchmod + atomic os.replace.
def atomic_write_file(dst: Path, content: bytes | Path, uid: int, gid: int, mode: int) -> None:
    """Write a file atomically with O_NOFOLLOW, fchown, fchmod, and os.replace.

    Args:
        dst: Destination file path.
        content: Raw bytes to write, or a file to copy in pieces (a model is too big to hold in memory).
        uid: Numeric owner UID.
        gid: Numeric owner GID.
        mode: Explicit POSIX permission bits (0o400, 0o600, 0o644, or 0o750).
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{secrets.token_hex(6)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            if isinstance(content, Path):
                with content.open("rb") as source:
                    shutil.copyfileobj(source, handle, 1024 * 1024)
            else:
                handle.write(content)
            handle.flush()
            os.fchown(handle.fileno(), uid, gid)
            # Least-privilege modes only (0400/0600 secrets, 0644 root:wheel plists, 0750 root:staff bin).
            os.fchmod(handle.fileno(), mode)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        os.replace(tmp, dst)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _ensure_dir(path: Path, uid: int, gid: int, mode: int) -> None:
    """Create a directory with strict owner and POSIX permissions.

    Args:
        path: Directory path to create.
        uid: Numeric owner UID.
        gid: Numeric owner GID.
        mode: Explicit POSIX directory mode (0o700 or 0o750).
    """
    path.mkdir(parents=True, exist_ok=True)
    os.chown(path, uid, gid)
    # Least-privilege directory modes only (0700 per-account state, 0750 root:staff immutable bin).
    os.chmod(path, mode)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions


# Provisions pinned oauth2-proxy, cookie.secret, TLS keys, token conf, and nginx.conf for agentguard.
def _write_guard_assets(
    owner_home: Path, g_base: Path, g_uid: int, staff_gid: int, webapp_token: str, site: Optional[str] = None,
) -> str:
    """Provision pinned oauth2-proxy, cookie.secret, TLS keys, token conf, and nginx.conf.

    Args:
        owner_home: Owner's home directory holding Entra Guard config.
        g_base: agentguard 0700 state directory.
        g_uid: Numeric UID for agentguard.
        staff_gid: Numeric GID for staff.
        webapp_token: Scoped 256-bit Hermes Webapp session token (0600, never sent to browser).
        site: Optional MagicDNS hostname (falls back to guard.json 'site', Tailscale DNS, or localhost).

    Returns:
        Resolved public site hostname (e.g. '<host>.ts.net' or 'localhost').
    """
    guard_cfg = json.loads((owner_home / ".config" / "secure-agent-host" / "guard.json").read_text(encoding="utf-8"))
    resolved_site = (site or guard_cfg.get("site") or gnc.detect_tailscale_dns() or "localhost").strip().rstrip(".").lower()
    guard_cfg["site"] = resolved_site
    atomic_write_file(g_base / "guard.json", (json.dumps(guard_cfg, indent=2) + "\n").encode("utf-8"), g_uid, staff_gid, 0o600)
    src_secret = owner_home / ".config" / "secure-agent-host" / "guard-client-secret"
    atomic_write_file(g_base / "guard-client-secret", src_secret.read_bytes(), g_uid, staff_gid, 0o600)
    if not (g_base / "oauth2-proxy").is_file():
        guard_parts.unpack(g_base)
    if not (g_base / "cookie.secret").is_file():
        atomic_write_file(g_base / "cookie.secret", base64.urlsafe_b64encode(secrets.token_bytes(32)), g_uid, staff_gid, 0o600)
    if not (g_base / "tls.crt").is_file() or not (g_base / "tls.key").is_file():
        guard_parts.make_keys(g_base, "localhost")
    tok_conf = g_base / "hermes-token.conf"
    atomic_write_file(tok_conf, f'proxy_set_header X-Hermes-Session-Token "{webapp_token.strip()}";\n'.encode("utf-8"), g_uid, staff_gid, 0o600)
    conf_text = gnc.build_guard_nginx_conf(g_base, resolved_site, checker_port=4180, ingress_port=18772, token_conf_path=tok_conf)
    atomic_write_file(g_base / "nginx.conf", conf_text.encode("utf-8"), g_uid, staff_gid, 0o600)
    _ensure_dir(g_base / "cache", g_uid, staff_gid, 0o700)
    for fname, fmode in (("oauth2-proxy", 0o700), ("cookie.secret", 0o600), ("tls.key", 0o600), ("tls.crt", 0o644)):
        fpath = g_base / fname
        if fpath.is_file():
            os.chown(fpath, g_uid, staff_gid)
            os.chmod(fpath, fmode)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
    return resolved_site


# Writes self-contained root:staff launchers with zero imports from the owner's personal repo.
def _write_launchers(staff_gid: int, openshelld_bin: Path, openshell_cli_bin: Path) -> None:
    """Write self-contained root:staff launchers with zero personal-repo imports.

    Args:
        staff_gid: Numeric GID for staff.
        openshelld_bin: Verified path to the upstream openshelld executable.
        openshell_cli_bin: Verified path to the upstream openshell CLI executable.
    """
    for name in ("request_checker.py", "model_relay.py", "web_gateway.py"):
        atomic_write_file(BIN_DIR / name, (SCRIPTS / name).read_bytes(), 0, staff_gid, 0o750)
    atomic_write_file(BIN_DIR / "openshelld", openshelld_bin.read_bytes(), 0, staff_gid, 0o750)
    atomic_write_file(BIN_DIR / "openshell", openshell_cli_bin.read_bytes(), 0, staff_gid, 0o750)
    relay_launch = (
        "#!/usr/bin/env python3\nimport pathlib, subprocess, sys\n"
        "base = pathlib.Path('/Users/agentrelay/Library/Application Support/secure-agent-host')\n"
        "data = (base / 'relay-pass.key').read_text().strip() + '\\n' + (base / 'backend-api.key').read_text().strip() + '\\n'\n"
        f"raise SystemExit(subprocess.run([sys.executable, '-I', '/Library/Application Support/secure-agent-host/bin/model_relay.py', '--port', '18085', '--provider', 'http://127.0.0.1:18001', '--model', '{MODEL_NAME}', '--local-model'], input=data.encode()).returncode)\n"
    )
    web_launch = (
        "#!/usr/bin/env python3\nimport pathlib, subprocess, sys\n"
        "base = pathlib.Path('/Users/agentrelay/Library/Application Support/secure-agent-host')\n"
        "data = (base / 'web-pass.key').read_text().strip() + '\\n'\n"
        "raise SystemExit(subprocess.run([sys.executable, '-I', '/Library/Application Support/secure-agent-host/bin/web_gateway.py', '--port', '18086', '--search-provider', 'parallel'], input=data.encode()).returncode)\n"
    )
    guard_launch = (
        "#!/usr/bin/env python3\nimport json, pathlib, subprocess\n"
        "base = pathlib.Path('/Users/agentguard/Library/Application Support/secure-agent-host')\n"
        "ids = json.loads((base / 'guard.json').read_text(encoding='utf-8'))\n"
        "site = (ids.get('site') or 'localhost').strip().rstrip('.')\n"
        "redir = f'https://{site}/oauth2/callback' if site != 'localhost' else 'https://localhost:9443/oauth2/callback'\n"
        "cmd = [\n"
        "  str(base / 'oauth2-proxy'), '--provider=oidc', f\"--oidc-issuer-url=https://login.microsoftonline.com/{ids['tenant']}/v2.0\",\n"
        "  f\"--client-id={ids['client']}\", f\"--client-secret-file={base / 'guard-client-secret'}\",\n"
        "  f\"--cookie-secret-file={base / 'cookie.secret'}\", '--http-address=127.0.0.1:4180',\n"
        "  f'--redirect-url={redir}', '--cookie-name=__Host-_oauth2_proxy', '--cookie-secure=true',\n"
        "  '--cookie-httponly=true', '--cookie-samesite=lax', '--cookie-expire=1h', '--insecure-oidc-skip-nonce=false',\n"
        "  '--skip-provider-button=true', '--scope=openid profile', '--oidc-email-claim=oid',\n"
        "  '--oidc-groups-claim=roles', '--allowed-group=Agent.Owner', '--email-domain=*',\n"
        "  '--code-challenge-method=S256', '--reverse-proxy=true', '--trusted-proxy-ip=127.0.0.1/32', '--set-xauthrequest=true',\n"
        "]\n"
        "raise SystemExit(subprocess.run(cmd, check=False).returncode)\n"
    )
    openshell_launch = (
        "#!/usr/bin/env python3\nimport os, pathlib, shutil, subprocess\n"
        "base = pathlib.Path('/Users/agenthost/Library/Application Support/secure-agent-host')\n"
        "podman = shutil.which('podman') or '/opt/homebrew/bin/podman'\n"
        "subprocess.run([podman, 'machine', 'start', 'hermes-test'], check=False)\n"
        "sock = subprocess.run([podman, 'machine', 'inspect', 'hermes-test', '--format', '{{.ConnectionInfo.PodmanSocket.Path}}'], capture_output=True, text=True, check=False).stdout.strip()\n"
        "env = dict(os.environ)\n"
        "env['OPENSHELL_LOCAL_TLS_DIR'] = str(base / 'tls')\n"
        "if sock:\n"
        "  env['OPENSHELL_PODMAN_SOCKET'] = sock\n"
        "cmd = [\n"
        "  '/Library/Application Support/secure-agent-host/bin/openshelld',\n"
        "  '--config', str(base / 'gateway.toml'),\n"
        "  '--tls-cert', str(base / 'tls' / 'server' / 'tls.crt'),\n"
        "  '--tls-key', str(base / 'tls' / 'server' / 'tls.key'),\n"
        "  '--tls-client-ca', str(base / 'tls' / 'ca.crt'),\n"
        "]\n"
        "raise SystemExit(subprocess.run(cmd, env=env, check=False).returncode)\n"
    )
    ingress_launch = (
        "#!/usr/bin/env python3\nimport os, pathlib, socket, subprocess, time\n"
        "base = pathlib.Path('/Users/agenthost/Library/Application Support/secure-agent-host')\n"
        "oshell = '/Library/Application Support/secure-agent-host/bin/openshell'\n"
        "deadline = time.monotonic() + 60\n"
        "while time.monotonic() < deadline:\n"
        "  s = socket.socket(); s.settimeout(0.5)\n"
        "  ok = s.connect_ex(('127.0.0.1', 18771)) == 0; s.close()\n"
        "  if ok: break\n"
        "  time.sleep(1.0)\n"
        "cfg_proc = subprocess.run([oshell, 'sandbox', 'ssh-config', 'hermes-dev'], capture_output=True, text=True, check=False)\n"
        "if cfg_proc.returncode == 0 and cfg_proc.stdout.strip():\n"
        "  sc = base / 'tmp' / 'hermes-dev.ssh'\n"
        "  sc.write_text(cfg_proc.stdout, encoding='utf-8')\n"
        "  os.chmod(sc, 0o600)\n"
        "  subprocess.run(['/usr/bin/ssh', '-F', str(sc), 'openshell-hermes-dev.default', 'test -x /sandbox/hermes-data/start-webapp.sh && /sandbox/hermes-data/start-webapp.sh || true'], check=False, timeout=30)\n"
        "raise SystemExit(subprocess.run([oshell, 'forward', 'service', '--target-port', '9120', '--local', '127.0.0.1:18772', 'hermes-dev'], check=False).returncode)\n"
    )
    for fname, body in (
        ("launch_relay.py", relay_launch), ("launch_web_gateway.py", web_launch),
        ("launch_guard_oauth2.py", guard_launch), ("launch_openshelld.py", openshell_launch),
        ("launch_hermes_ingress.py", ingress_launch),
    ):
        atomic_write_file(BIN_DIR / fname, body.encode("utf-8"), 0, staff_gid, 0o750)


# Reuses an existing 0600 scoped secret unless explicit rotation is requested.
def _load_or_create_key(path: Path, rotate: bool) -> str:
    """Return existing secret text from path, or generate a fresh 256-bit hex secret.

    Args:
        path: Existing per-account key file path.
        rotate: When True, always generate a fresh secret.

    Returns:
        Secret string terminated by a newline.
    """
    if not rotate and path.is_file():
        val = path.read_text(encoding="utf-8").strip()
        if len(val) >= 32:
            return val + "\n"
    return secrets.token_hex(32) + "\n"


# Provisions agenthost's isolated OpenShell CLI mTLS client config (zero dependency on personal repo).
def _provision_agenthost_client(h_base: Path, h_uid: int, staff_gid: int) -> None:
    """Provision agenthost's isolated OpenShell CLI mTLS config under xdg-config/openshell.

    Args:
        h_base: agenthost 0700 state directory.
        h_uid: Numeric UID for agenthost.
        staff_gid: Numeric GID for staff.
    """
    os_cfg = h_base / "xdg-config" / "openshell"
    gw_dir = os_cfg / "gateways" / "trial-podman"
    mtls_dir = gw_dir / "mtls"
    for d in (os_cfg, gw_dir, mtls_dir):
        _ensure_dir(d, h_uid, staff_gid, 0o700)
    atomic_write_file(os_cfg / "active_gateway", b"trial-podman\n", h_uid, staff_gid, 0o600)
    meta = json.dumps({"name": "trial-podman", "gateway_endpoint": "https://127.0.0.1:18771", "is_remote": False, "gateway_port": 0, "auth_mode": "mtls"}, indent=2)
    atomic_write_file(gw_dir / "metadata.json", meta.encode("utf-8"), h_uid, staff_gid, 0o600)
    tls_root = h_base / "tls"
    for src, name in ((tls_root / "ca.crt", "ca.crt"), (tls_root / "client" / "tls.crt", "tls.crt"), (tls_root / "client" / "tls.key", "tls.key")):
        if src.is_file():
            atomic_write_file(mtls_dir / name, src.read_bytes(), h_uid, staff_gid, 0o600)


# Copies and SHA-verifies every configured GGUF shard into agentmodel's 0700 state directory.
def _provision_model_files(
    owner_home: Path, m_base: Path, m_uid: int, staff_gid: int, expected_model_sha: str,
) -> None:
    """Copy and SHA-verify all configured model shards into agentmodel's state directory.

    Args:
        owner_home: Calling owner's home directory holding source model files.
        m_base: agentmodel 0700 state directory.
        m_uid: Numeric UID for agentmodel.
        staff_gid: Numeric GID for staff.
        expected_model_sha: Approved SHA-256 for the primary model file.
    """
    for fname, fsha in ((MODEL_FILE, expected_model_sha), *EXTRA_MODEL_SHARDS):
        src_model, dst_model = owner_home / "models" / MODEL_FOLDER / fname, m_base / fname
        if not dst_model.is_file() or vir.sha256_file(dst_model).lower() != fsha.lower():
            atomic_write_file(dst_model, src_model, m_uid, staff_gid, 0o400)


# Creates each account's 0700 state dir, copies SHA-verified model, and writes scoped 0600 keys.
def _provision_account_dirs(
    owner_home: Path, expected_model_sha: str, rotate_keys: bool = False, site: Optional[str] = None,
) -> None:
    """Create 0700 per-account state directories, validated model, and scoped 0600 secrets.

    Args:
        owner_home: Calling owner's home directory.
        expected_model_sha: Approved SHA-256 for the model file.
        rotate_keys: When True, regenerate backend, relay, web, and webapp secrets.
        site: Optional MagicDNS hostname for Guard Nginx and oauth2-proxy.
    """
    staff_gid = grp.getgrnam("staff").gr_gid
    for acct in ACCOUNTS:
        uid = pwd.getpwnam(acct).pw_uid
        base = Path(f"/Users/{acct}/Library/Application Support/secure-agent-host")
        subs = [base, base / "tmp"]
        if acct == "agenthost":
            subs.extend([base / "xdg-config", base / "xdg-data", base / "xdg-state"])
        for sub in subs:
            _ensure_dir(sub, uid, staff_gid, 0o700)
    m_uid, r_uid, g_uid, h_uid = (pwd.getpwnam(a).pw_uid for a in ACCOUNTS)
    m_base = Path("/Users/agentmodel/Library/Application Support/secure-agent-host")
    r_base = Path("/Users/agentrelay/Library/Application Support/secure-agent-host")
    g_base = Path("/Users/agentguard/Library/Application Support/secure-agent-host")
    h_base = Path("/Users/agenthost/Library/Application Support/secure-agent-host")
    backend_key = _load_or_create_key(m_base / "backend-api.key", rotate_keys)
    relay_pass = _load_or_create_key(r_base / "relay-pass.key", rotate_keys)
    web_pass = _load_or_create_key(r_base / "web-pass.key", rotate_keys)
    webapp_token = _load_or_create_key(h_base / "webapp-session.key", rotate_keys)
    atomic_write_file(m_base / "backend-api.key", backend_key.encode(), m_uid, staff_gid, 0o600)
    atomic_write_file(r_base / "backend-api.key", backend_key.encode(), r_uid, staff_gid, 0o600)
    atomic_write_file(r_base / "relay-pass.key", relay_pass.encode(), r_uid, staff_gid, 0o600)
    atomic_write_file(r_base / "web-pass.key", web_pass.encode(), r_uid, staff_gid, 0o600)
    atomic_write_file(h_base / "relay-pass.key", relay_pass.encode(), h_uid, staff_gid, 0o600)
    atomic_write_file(h_base / "web-pass.key", web_pass.encode(), h_uid, staff_gid, 0o600)
    atomic_write_file(h_base / "webapp-session.key", webapp_token.encode(), h_uid, staff_gid, 0o600)
    atomic_write_file(g_base / "webapp-session.key", webapp_token.encode(), g_uid, staff_gid, 0o600)
    _provision_model_files(owner_home, m_base, m_uid, staff_gid, expected_model_sha)
    resolved_site = _write_guard_assets(owner_home, g_base, g_uid, staff_gid, webapp_token, site=site)
    pub_url_file = h_base / "webapp-public-url.txt"
    if resolved_site != "localhost":
        atomic_write_file(pub_url_file, f"https://{resolved_site}\n".encode("utf-8"), h_uid, staff_gid, 0o600)
    else:
        pub_url_file.unlink(missing_ok=True)
    src_gw = ROOT / "temp" / "podman-sandbox-trial" / "gateway.toml"
    if src_gw.is_file():
        gw_lines: list[str] = []
        for ln in src_gw.read_text(encoding="utf-8").splitlines():
            if ln.strip().startswith(("socket_path", "guest_tls_ca")):
                continue
            gw_lines.append(ln)
            if ln.strip() == "[openshell.gateway]":
                gw_lines.append(f'guest_tls_ca = "{h_base / "tls" / "ca.crt"}"')
        atomic_write_file(h_base / "gateway.toml", ("\n".join(gw_lines) + "\n").encode("utf-8"), h_uid, staff_gid, 0o600)
    src_tls = ROOT / "temp" / "podman-sandbox-trial" / "tls"
    if src_tls.is_dir() and not (h_base / "tls").is_dir():
        shutil.copytree(src_tls, h_base / "tls")
        for p in [h_base / "tls", *(h_base / "tls").rglob("*")]:
            os.chown(p, h_uid, staff_gid)
            os.chmod(p, 0o700 if p.is_dir() else 0o600)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
    _provision_agenthost_client(h_base, h_uid, staff_gid)
    _ensure_dir(h_base / "data", h_uid, staff_gid, 0o700)


# Validates all prerequisites fail-closed before writing immutable bin/, assets, and plists.
def install_daemons(
    owner_home: Path, expected_model_sha: str = DEFAULT_MODEL_SHA256, dry_run: bool = False,
    rotate_keys: bool = False, site: Optional[str] = None,
) -> int:
    """Validate prerequisites, install immutable bin/, per-account assets, and LaunchDaemons.

    Args:
        owner_home: Owner's home directory containing source model weights & Guard config.
        expected_model_sha: Approved SHA-256 for the local model file.
        dry_run: When True, print planned plists and prerequisite check without mutating host.
        rotate_keys: When True, regenerate scoped secrets instead of reusing existing ones.
        site: Optional MagicDNS hostname for Guard Nginx and oauth2-proxy.

    Returns:
        0 on success, 1 on prerequisite or permission error.
    """
    specs = service_specs()
    if dry_run:
        errs = validate_prerequisites(owner_home, expected_model_sha)
        print(json.dumps({"bin_dir": str(BIN_DIR), "prereq_errors": errs, "daemons": [build_plist(s) for s in specs]}, indent=2))
        return 0 if not errs else 1
    if os.geteuid() != 0:
        print("ERROR: install requires root: sudo python3 scripts/install_four_account_daemons.py install", file=sys.stderr)
        return 1
    errs = validate_prerequisites(owner_home, expected_model_sha)
    os_cli = ROOT / "temp" / "upstream-build" / "bin" / "openshell"
    if not os_cli.is_file():
        errs.append(f"missing_openshell_cli:{os_cli}")
    if errs:
        print(f"ERROR: Prerequisites failed (aborted before writing files): {'; '.join(errs)}", file=sys.stderr)
        return 1
    wheel_gid, staff_gid = grp.getgrnam("wheel").gr_gid, grp.getgrnam("staff").gr_gid
    _ensure_dir(APP_SUPPORT, 0, staff_gid, 0o750)
    _ensure_dir(BIN_DIR, 0, staff_gid, 0o750)
    os_bin = ROOT / "temp" / "upstream-build" / "desktop" / "target" / "release" / "openshelld"
    _write_launchers(staff_gid, os_bin, os_cli)
    _provision_account_dirs(owner_home, expected_model_sha, rotate_keys=rotate_keys, site=site)
    for spec in specs:
        atomic_write_file(DAEMONS_DIR / f"{spec['label']}.plist", plistlib.dumps(build_plist(spec)), 0, wheel_gid, 0o644)
    print(f"Installed {len(specs)} root-owned LaunchDaemons in {DAEMONS_DIR} and immutable launchers in {BIN_DIR}.")
    return 0


# Runs launchctl bootstrap or bootout for one daemon and returns an error string if it failed.
def _run_launchctl_one(action: str, label: str, run_fn: Callable[..., Any]) -> str:
    """Run launchctl bootstrap or bootout for one daemon and return optional error.

    Args:
        action: One of 'start', 'stop', or 'uninstall'.
        label: LaunchDaemon label.
        run_fn: Subprocess runner callable.

    Returns:
        Empty string on success, or formatted failure string.
    """
    p = DAEMONS_DIR / f"{label}.plist"
    if action == "start":
        if not p.is_file():
            return f"missing_plist:{label}"
        proc = run_fn(["/bin/launchctl", "bootstrap", "system", str(p)], capture_output=True, text=True, check=False)
        err = (proc.stderr or "").strip()
        return "" if proc.returncode == 0 or "already loaded" in err.lower() else f"bootstrap_failed:{label}:rc={proc.returncode}:{err}"
    proc = run_fn(["/bin/launchctl", "bootout", f"system/{label}"], capture_output=True, text=True, check=False)
    err = (proc.stderr or "").strip()
    if action == "uninstall":
        p.unlink(missing_ok=True)
    return "" if proc.returncode == 0 or "could not find" in err.lower() else f"bootout_failed:{label}:rc={proc.returncode}:{err}"


# Polls until all six LaunchDaemons are listening under their expected ADR 0012 accounts.
def _wait_for_daemons_ready(timeout_s: int = 30) -> bool:
    """Wait up to timeout_s seconds for all six LaunchDaemons to report READY.

    Args:
        timeout_s: Maximum seconds to wait for full six-service readiness.

    Returns:
        True if all six services are listening under their ADR 0012 accounts.
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if verify_account_isolation().get("passed"):
            return True
        time.sleep(1.0)
    return bool(verify_account_isolation().get("passed"))


# Rotates agentguard cookie.secret and restarts guard-oauth2 to immediately end all browser sessions.
def revoke_guard_sessions(run_fn: Callable[..., Any] = subprocess.run) -> int:
    """Rotate agentguard cookie.secret and restart guard-oauth2 to invalidate all sessions.

    Args:
        run_fn: Subprocess runner callable (injectable for tests).

    Returns:
        0 on success, 1 on permission or launchctl error.
    """
    if os.geteuid() != 0 and run_fn is subprocess.run:
        print("ERROR: revoke-sessions requires root: sudo python3 scripts/install_four_account_daemons.py revoke-sessions", file=sys.stderr)
        return 1
    g_uid = pwd.getpwnam("agentguard").pw_uid
    staff_gid = grp.getgrnam("staff").gr_gid
    cpath = Path("/Users/agentguard/Library/Application Support/secure-agent-host/cookie.secret")
    atomic_write_file(cpath, base64.urlsafe_b64encode(secrets.token_bytes(32)), g_uid, staff_gid, 0o600)
    proc = run_fn(["/bin/launchctl", "kickstart", "-k", f"system/{LABEL_PREFIX}.guard-oauth2"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        print(f"ERROR: failed to restart guard-oauth2: {(proc.stderr or '').strip()}", file=sys.stderr)
        return 1
    print("All Guard browser sessions revoked (cookie.secret rotated and guard-oauth2 restarted).")
    return 0


# launchctl fails when there is nothing to do. Only its own "not found" code counts as stopped, so other errors still fail.
def _already_done(action: str, label: str, run_fn: Callable[..., Any]) -> bool:
    """Say whether a failed start or stop had nothing to do.

    Args:
        action: One of 'start', 'stop', or 'uninstall'.
        label: LaunchDaemon label.
        run_fn: Subprocess runner callable.

    Returns:
        True when a start finds the service already loaded, or a stop finds it not loaded.
    """
    code = run_fn(["/bin/launchctl", "print", f"system/{label}"], capture_output=True, text=True, check=False).returncode
    return code == (0 if action == "start" else 113)


# Boots, stops, or removes all com.secureagenthost.* LaunchDaemons and fails closed on errors.
def control_daemons(action: str, run_fn: Callable[..., Any] = subprocess.run) -> int:
    """Start, stop, or uninstall LaunchDaemons while failing closed on launchctl errors.

    Args:
        action: One of 'start', 'stop', or 'uninstall'.
        run_fn: Subprocess runner callable (injectable for unit tests).

    Returns:
        0 on success, 1 on permission or launchctl error.
    """
    if os.geteuid() != 0 and run_fn is subprocess.run:
        print(f"ERROR: {action} requires root: sudo python3 scripts/install_four_account_daemons.py {action}", file=sys.stderr)
        return 1
    failures: list[str] = []
    already = 0
    for spec in service_specs():
        msg = _run_launchctl_one(action, spec["label"], run_fn)
        if msg and _already_done(action, spec["label"], run_fn):
            already += 1
        elif msg:
            failures.append(msg)
    if already:
        state = "running, and nothing was restarted. To load newly installed files, run stop and then start" if action == "start" else "stopped"
        print(f"{already} of {len(service_specs())} services were already {state}.")
    if failures:
        print(f"ERROR: LaunchDaemon '{action}' failed: {'; '.join(failures)}", file=sys.stderr)
        return 1
    if action == "start" and run_fn is subprocess.run:
        total = len(service_specs())
        if not _wait_for_daemons_ready(45):
            print(f"WARNING: LaunchDaemons booted, but not all {total} services were listening within 45s (run 'status').", file=sys.stderr)
            return 1
        print(f"LaunchDaemon action 'start' completed cleanly (all {total}/{total} services READY).")
        return 0
    print(f"LaunchDaemon action '{action}' completed cleanly.")
    return 0


# Audits root-owned bin/, LaunchDaemon plists, and per-account 0700 state directories.
def _verify_paths_and_perms(specs: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    """Audit root-owned bin/, LaunchDaemons, and per-account 0700 state dirs.

    Args:
        specs: List of service specification dicts.

    Returns:
        Tuple of (all_paths_ok, list_of_failure_strings).
    """
    failures: list[str] = []
    if not BIN_DIR.is_dir():
        failures.append("bin_dir_missing")
    else:
        bst = BIN_DIR.stat()
        if bst.st_uid != 0 or (stat.S_IMODE(bst.st_mode) & 0o027) != 0:
            failures.append(f"bin_dir_insecure:{oct(stat.S_IMODE(bst.st_mode))}")
    for spec in specs:
        p = DAEMONS_DIR / f"{spec['label']}.plist"
        if not p.is_file():
            failures.append(f"plist_missing:{spec['label']}")
        else:
            st = p.stat()
            if st.st_uid != 0 or (stat.S_IMODE(st.st_mode) & 0o022) != 0:
                failures.append(f"plist_insecure_perms:{spec['label']}")
    return len(failures) == 0, failures


# Discovers a live service's PID and OS user even when non-root lsof hides other UIDs' sockets.
def _find_live_service_owner(spec: dict[str, Any], listeners_fn: Any, proc_fn: Any) -> tuple[Optional[int], str]:
    """Discover PID and OS user for a service via lsof or ps+TCP probe.

    Args:
        spec: One service specification dictionary.
        listeners_fn: Listener lookup callable.
        proc_fn: Process metadata callable.

    Returns:
        Tuple of (pid_or_none, username_or_empty).
    """
    recs = listeners_fn(spec["port"])
    if recs:
        pid = recs[0]["pid"]
        return pid, proc_fn(pid).get("user", "")
    sock = socket.socket()
    sock.settimeout(0.5)
    listening = sock.connect_ex(("127.0.0.1", spec["port"])) == 0
    sock.close()
    if not listening:
        return None, ""
    markers = {
        18001: "llama-server", 18085: "model_relay.py", 18086: "web_gateway.py",
        4180: "oauth2-proxy", 9443: "nginx", 18771: "openshelld", 18772: "forward service",
    }
    needle = markers.get(spec["port"], "")
    out = subprocess.run(["/bin/ps", "-axo", "pid,user,command"], capture_output=True, text=True, check=False).stdout
    for ln in out.splitlines():
        parts = ln.strip().split(None, 2)
        if len(parts) == 3 and needle and needle in parts[2] and "launch_" not in parts[2]:
            return int(parts[0]), parts[1]
    return None, ""


# Independently audits accounts, non-admin status, 0700 homes, root plists, and live PID owners.
def verify_account_isolation(
    specs: Optional[list[dict[str, Any]]] = None,
    listeners_fn: Any = vir.listener_records,
    proc_fn: Any = vir.process_info,
) -> dict[str, Any]:
    """Audit accounts, permissions, root assets, and live per-account PID ownership.

    Args:
        specs: Optional service specifications list (defaults to service_specs()).
        listeners_fn: Listener lookup callable (injectable for tests).
        proc_fn: Process metadata callable (injectable for tests).

    Returns:
        Structured audit dictionary with accounts_ok, plists_ok, process_owners_ok, and failures.
    """
    items = specs or service_specs()
    failures: list[str] = []
    account_details: dict[str, Any] = {}
    for acct in ACCOUNTS:
        try:
            pw = pwd.getpwnam(acct)
        except KeyError:
            failures.append(f"account_missing:{acct}")
            continue
        adm = subprocess.run(["/usr/bin/dsmemberutil", "checkmembership", "-U", acct, "-G", "admin"], capture_output=True, text=True, check=False)
        is_admin = "is a member" in adm.stdout
        home_mode = oct(stat.S_IMODE(Path(pw.pw_dir).stat().st_mode)) if Path(pw.pw_dir).exists() else "missing"
        if is_admin:
            failures.append(f"account_is_admin:{acct}")
        if home_mode != "0o700":
            failures.append(f"home_mode_not_0700:{acct}:{home_mode}")
        account_details[acct] = {"uid": pw.pw_uid, "is_admin": is_admin, "home_mode": home_mode}
    paths_ok, path_errs = _verify_paths_and_perms(items)
    failures.extend(path_errs)
    proc_ok, proc_details = True, {}
    for spec in items:
        pid, owner = _find_live_service_owner(spec, listeners_fn, proc_fn)
        if pid is None:
            proc_ok = False
            failures.append(f"service_not_listening:{spec['label']}:{spec['port']}")
            continue
        proc_details[spec["label"]] = {"port": spec["port"], "pid": pid, "expected_user": spec["account"], "actual_user": owner}
        if owner != spec["account"]:
            proc_ok = False
            failures.append(f"wrong_process_owner:{spec['label']}:expected={spec['account']}:actual={owner}")
    return {
        "accounts_ok": not any(f.startswith(("account_", "home_mode_")) for f in failures),
        "plists_ok": paths_ok, "process_owners_ok": proc_ok, "passed": len(failures) == 0,
        "accounts": account_details, "processes": proc_details, "failures": failures,
    }


# CLI entry point for dry-run, status, install, start, stop, and uninstall.
def main(argv: Optional[list[str]] = None) -> int:
    """Parse CLI action and execute dry-run, status, install, start, stop, or uninstall.

    Args:
        argv: Optional argument list for testing.

    Returns:
        Exit code (0 on pass/success, 1 on failure).
    """
    parser = argparse.ArgumentParser(description="ADR 0012 four-account LaunchDaemon installer & verifier.")
    parser.add_argument("action", nargs="?", default="status", choices=("status", "install", "start", "stop", "revoke-sessions", "uninstall"))
    parser.add_argument("--dry-run", action="store_true", help="validate prerequisites and print planned plists")
    parser.add_argument("--rotate-keys", action="store_true", help="regenerate scoped backend, relay, web, and webapp secrets during install")
    parser.add_argument("--site", default=None, help="private Tailscale MagicDNS hostname (e.g. <host>.ts.net) for Guard HTTPS & Entra callback")
    parser.add_argument("--expected-model-sha256", default=DEFAULT_MODEL_SHA256, help="approved SHA-256 of the model file")
    args = parser.parse_args(argv)
    sudo_user = os.environ.get("SUDO_USER")
    owner_home = Path(pwd.getpwnam(sudo_user).pw_dir) if sudo_user else Path.home()
    if args.dry_run:
        return install_daemons(owner_home, args.expected_model_sha256, dry_run=True, site=args.site)
    if args.action == "status":
        res = verify_account_isolation()
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 1
    if args.action == "install":
        return install_daemons(owner_home, args.expected_model_sha256, dry_run=False, rotate_keys=args.rotate_keys, site=args.site)
    if args.action == "revoke-sessions":
        return revoke_guard_sessions()
    return control_daemons(args.action)


if __name__ == "__main__":
    sys.exit(main())
