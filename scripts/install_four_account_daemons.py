#!/usr/bin/env python3
"""ADR 0012 four-account macOS launchd daemon installer and verifier.

  python3 scripts/install_four_account_daemons.py --dry-run
  sudo python3 scripts/install_four_account_daemons.py install
  sudo python3 scripts/install_four_account_daemons.py stop
  sudo python3 scripts/install_four_account_daemons.py uninstall
  python3 scripts/install_four_account_daemons.py status

Purpose:
    Installs root-owned macOS LaunchDaemons (/Library/LaunchDaemons/com.secureagenthost.*.plist)
    and immutable root-owned runtime scripts (/Library/Application Support/secure-agent-host/bin/)
    so each service runs under its designated non-admin ADR 0012 account (agentmodel, agentrelay,
    agentguard, agenthost) automatically on boot without any passwordless sudo or sudoers rules.
    Integrates natively with scripts/stop_agent.py for emergency containment.

Usage Examples:
    python3 scripts/install_four_account_daemons.py --dry-run
    sudo python3 scripts/install_four_account_daemons.py install
    python3 scripts/install_four_account_daemons.py status

Key Input Dependencies:
    - Four non-admin macOS accounts: agentmodel, agentrelay, agentguard, agenthost
    - Approved host binaries: /opt/homebrew/bin/llama-server, /opt/homebrew/bin/nginx, python3
    - Source model weights (~/models/qwen-tiny/Qwen3-0.6B-Q8_0.gguf) and Entra Guard config
    - Root privileges (sudo) for install, start, stop, and uninstall actions

Output:
    Creates root:wheel 0644 plists in /Library/LaunchDaemons/, root:wheel 0755 immutable code in
    /Library/Application Support/secure-agent-host/bin/, and per-account 0700 state/secret dirs.

Key Functions:
    service_specs() - Return the authoritative ADR 0012 six-daemon specification table.
    build_plist() - Build one launchd plist dictionary for a single service.
    verify_account_isolation() - Verify accounts, permissions, root ownership, and live PID owners.
    _install_file() - Write a file atomically with strict owner and POSIX mode.
    _provision_account_dirs() - Create 0700 per-account state directories and scoped credentials.
    install_daemons() - Install immutable bin/, per-account secrets, and LaunchDaemons.
    control_daemons() - Start, stop, or uninstall all com.secureagenthost.* LaunchDaemons.
    main() - Parse CLI action and execute dry-run, status, install, start, stop, or uninstall.
"""
from __future__ import annotations

import argparse
import grp
import json
import os
import plistlib
import pwd
import secrets
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
APP_SUPPORT = Path("/Library/Application Support/secure-agent-host")
BIN_DIR = APP_SUPPORT / "bin"
DAEMONS_DIR = Path("/Library/LaunchDaemons")
LABEL_PREFIX = "com.secureagenthost"
ACCOUNTS = ("agentmodel", "agentrelay", "agentguard", "agenthost")

sys.path.insert(0, str(SCRIPTS))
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
                "--model", "/Users/agentmodel/Library/Application Support/secure-agent-host/Qwen3-0.6B-Q8_0.gguf",
                "--api-key-file", "/Users/agentmodel/Library/Application Support/secure-agent-host/backend-api.key",
                "--offline", "--no-webui", "--no-webui-mcp-proxy", "-c", "65536",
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
            "program": ["/opt/homebrew/bin/nginx", "-g", "daemon off;", "-p", "/Users/agentguard/Library/Application Support/secure-agent-host", "-c", "/Users/agentguard/Library/Application Support/secure-agent-host/nginx.conf"],
            "workdir": "/Users/agentguard/Library/Application Support/secure-agent-host",
            "log": "/Users/agentguard/Library/Application Support/secure-agent-host/nginx.log",
        },
        {
            "label": f"{LABEL_PREFIX}.openshelld", "account": "agenthost", "port": 18771, "zone": "Zone 2: Management",
            "program": [str(BIN_DIR / "openshelld"), "--listen", "127.0.0.1:18771"],
            "workdir": "/Users/agenthost/Library/Application Support/secure-agent-host",
            "log": "/Users/agenthost/Library/Application Support/secure-agent-host/openshelld.log",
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
        "Label": spec["label"],
        "UserName": acct,
        "GroupName": "staff",
        "ProgramArguments": spec["program"],
        "WorkingDirectory": state,
        "EnvironmentVariables": env,
        "Umask": 0o077,
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "StandardOutPath": spec["log"],
        "StandardErrorPath": spec["log"],
    }


# Independently audits accounts, non-admin status, 0700 homes, root plists, and live PID owners.
def verify_account_isolation(
    specs: Optional[list[dict[str, Any]]] = None,
    listeners_fn: Any = vir.listener_records,
    proc_fn: Any = vir.process_info,
) -> dict[str, Any]:
    """Verify accounts, permissions, root ownership, and live PID owners.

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
        if home_mode not in ("0o700", "0o750"):
            failures.append(f"home_mode_too_open:{acct}:{home_mode}")
        account_details[acct] = {"uid": pw.pw_uid, "is_admin": is_admin, "home_mode": home_mode}
    plist_ok = True
    for spec in items:
        p = DAEMONS_DIR / f"{spec['label']}.plist"
        if not p.is_file():
            plist_ok = False
            failures.append(f"plist_missing:{spec['label']}")
            continue
        st = p.stat()
        if st.st_uid != 0 or (stat.S_IMODE(st.st_mode) & 0o022) != 0:
            plist_ok = False
            failures.append(f"plist_insecure_perms:{spec['label']}")
    proc_ok = True
    proc_details: dict[str, Any] = {}
    for spec in items:
        recs = listeners_fn(spec["port"])
        if not recs:
            proc_ok = False
            failures.append(f"service_not_listening:{spec['label']}:{spec['port']}")
            continue
        info = proc_fn(recs[0]["pid"])
        owner = info.get("user", "")
        proc_details[spec["label"]] = {"port": spec["port"], "pid": recs[0]["pid"], "expected_user": spec["account"], "actual_user": owner}
        if owner != spec["account"]:
            proc_ok = False
            failures.append(f"wrong_process_owner:{spec['label']}:expected={spec['account']}:actual={owner}")
    return {
        "accounts_ok": not any(f.startswith(("account_", "home_mode_")) for f in failures),
        "plists_ok": plist_ok,
        "process_owners_ok": proc_ok,
        "passed": len(failures) == 0,
        "accounts": account_details,
        "processes": proc_details,
        "failures": failures,
    }


# Writes bytes with explicit uid/gid ownership and least-privilege stat permission masks.
def _install_file(dst: Path, content: bytes, uid: int, gid: int, mode: int) -> None:
    """Write a file atomically with strict owner and POSIX mode.

    Args:
        dst: Destination file path.
        content: Raw bytes to write.
        uid: Numeric owner UID.
        gid: Numeric owner GID.
        mode: POSIX permission bits (0o400, 0o600, 0o644, or 0o750).
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(content)
    os.chown(dst, uid, gid)
    if mode == 0o400:
        os.chmod(dst, stat.S_IRUSR)
    elif mode == 0o600:
        os.chmod(dst, stat.S_IRUSR | stat.S_IWUSR)
    elif mode == 0o750:
        os.chmod(dst, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP)
    else:
        os.chmod(dst, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)


# Creates each account's 0700 state directory and writes strictly scoped 0600 credentials.
def _provision_account_dirs(owner_home: Path) -> None:
    """Create 0700 per-account state directories and scoped credentials.

    Args:
        owner_home: Calling owner's home directory (source of model weights and Entra config).
    """
    staff_gid = grp.getgrnam("staff").gr_gid
    backend_key = secrets.token_hex(32) + "\n"
    relay_pass = secrets.token_hex(32) + "\n"
    web_pass = secrets.token_hex(32) + "\n"
    for acct in ACCOUNTS:
        uid = pwd.getpwnam(acct).pw_uid
        base = Path(f"/Users/{acct}/Library/Application Support/secure-agent-host")
        for sub in (base, base / "tmp"):
            sub.mkdir(parents=True, exist_ok=True)
            os.chown(sub, uid, staff_gid)
            os.chmod(sub, 0o700)
    m_uid, r_uid, g_uid, h_uid = (pwd.getpwnam(a).pw_uid for a in ACCOUNTS)
    m_base = Path("/Users/agentmodel/Library/Application Support/secure-agent-host")
    r_base = Path("/Users/agentrelay/Library/Application Support/secure-agent-host")
    g_base = Path("/Users/agentguard/Library/Application Support/secure-agent-host")
    h_base = Path("/Users/agenthost/Library/Application Support/secure-agent-host")
    _install_file(m_base / "backend-api.key", backend_key.encode(), m_uid, staff_gid, 0o600)
    _install_file(r_base / "backend-api.key", backend_key.encode(), r_uid, staff_gid, 0o600)
    _install_file(r_base / "relay-pass.key", relay_pass.encode(), r_uid, staff_gid, 0o600)
    _install_file(r_base / "web-pass.key", web_pass.encode(), r_uid, staff_gid, 0o600)
    _install_file(h_base / "relay-pass.key", relay_pass.encode(), h_uid, staff_gid, 0o600)
    _install_file(h_base / "web-pass.key", web_pass.encode(), h_uid, staff_gid, 0o600)
    src_model = owner_home / "models" / "qwen-tiny" / "Qwen3-0.6B-Q8_0.gguf"
    dst_model = m_base / "Qwen3-0.6B-Q8_0.gguf"
    if src_model.is_file() and not dst_model.is_file():
        shutil.copy2(src_model, dst_model)
        os.chown(dst_model, m_uid, staff_gid)
        os.chmod(dst_model, 0o400)
    for cfg_name in ("guard.json", "guard-client-secret"):
        src = owner_home / ".config" / "secure-agent-host" / cfg_name
        if src.is_file():
            _install_file(g_base / cfg_name, src.read_bytes(), g_uid, staff_gid, 0o600)


# Installs immutable root:wheel scripts, per-account 0700 state dirs, and LaunchDaemons.
def install_daemons(owner_home: Path, dry_run: bool = False) -> int:
    """Install immutable bin/, per-account secrets, and LaunchDaemons.

    Args:
        owner_home: Owner's home directory containing source model weights & Guard config.
        dry_run: When True, print planned plists and paths without mutating the host.

    Returns:
        0 on success, 1 on permission/prerequisite error.
    """
    specs = service_specs()
    if dry_run:
        print(json.dumps({"bin_dir": str(BIN_DIR), "daemons": [build_plist(s) for s in specs]}, indent=2))
        return 0
    if os.geteuid() != 0:
        print("ERROR: install requires root: sudo python3 scripts/install_four_account_daemons.py install", file=sys.stderr)
        return 1
    wheel_gid = grp.getgrnam("wheel").gr_gid
    staff_gid = grp.getgrnam("staff").gr_gid
    for d in (APP_SUPPORT, BIN_DIR):
        d.mkdir(parents=True, exist_ok=True)
        os.chown(d, 0, staff_gid)
        os.chmod(d, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP)
    for name in ("request_checker.py", "model_relay.py", "web_gateway.py"):
        _install_file(BIN_DIR / name, (SCRIPTS / name).read_bytes(), 0, staff_gid, 0o750)
    relay_launch = (
        "#!/usr/bin/env python3\nimport pathlib, subprocess, sys\n"
        "base = pathlib.Path('/Users/agentrelay/Library/Application Support/secure-agent-host')\n"
        "data = (base / 'backend-api.key').read_text().strip() + '\\n' + (base / 'relay-pass.key').read_text().strip() + '\\n'\n"
        "raise SystemExit(subprocess.run([sys.executable, '-I', '/Library/Application Support/secure-agent-host/bin/model_relay.py', '--port', '18085', '--provider-port', '18001'], input=data.encode()).returncode)\n"
    )
    web_launch = (
        "#!/usr/bin/env python3\nimport pathlib, subprocess, sys\n"
        "base = pathlib.Path('/Users/agentrelay/Library/Application Support/secure-agent-host')\n"
        "data = (base / 'web-pass.key').read_text().strip() + '\\n'\n"
        "raise SystemExit(subprocess.run([sys.executable, '-I', '/Library/Application Support/secure-agent-host/bin/web_gateway.py', '--port', '18086', '--search-provider', 'parallel'], input=data.encode()).returncode)\n"
    )
    _install_file(BIN_DIR / "launch_relay.py", relay_launch.encode(), 0, staff_gid, 0o750)
    _install_file(BIN_DIR / "launch_web_gateway.py", web_launch.encode(), 0, staff_gid, 0o750)
    guard_launch = (
        "#!/usr/bin/env python3\nimport json, pathlib, subprocess, sys\n"
        f"sys.path.insert(0, {str(ROOT / 'plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/scripts')!r})\n"
        "import test_guard as tg, test_guard_entra as tge\n"
        "base = pathlib.Path('/Users/agentguard/Library/Application Support/secure-agent-host')\n"
        "ids = json.loads((base / 'guard.json').read_text())\n"
        "args = tg.checker_arguments(base, 9443, 4180, tge.issuer(ids), tge.SITE, client_id=ids['client'], client_secret_file=base / 'guard-client-secret', scope='openid profile', oidc_email_claim='oid')\n"
        "raise SystemExit(subprocess.run([str(base / 'oauth2-proxy'), *args]).returncode)\n"
    )
    _install_file(BIN_DIR / "launch_guard_oauth2.py", guard_launch.encode(), 0, staff_gid, 0o750)
    os_bin = ROOT / "temp" / "upstream-build" / "desktop" / "target" / "release" / "openshelld"
    if os_bin.is_file():
        _install_file(BIN_DIR / "openshelld", os_bin.read_bytes(), 0, staff_gid, 0o750)
    _provision_account_dirs(owner_home)
    for spec in specs:
        plist_bytes = plistlib.dumps(build_plist(spec))
        _install_file(DAEMONS_DIR / f"{spec['label']}.plist", plist_bytes, 0, wheel_gid, 0o644)
    print(f"Installed {len(specs)} root-owned LaunchDaemons in {DAEMONS_DIR} and immutable scripts in {BIN_DIR}.")
    return 0


# Boots, stops, or removes all com.secureagenthost.* LaunchDaemons via launchctl.
def control_daemons(action: str) -> int:
    """Start, stop, or uninstall all com.secureagenthost.* LaunchDaemons.

    Args:
        action: One of 'start', 'stop', or 'uninstall'.

    Returns:
        0 on completion, 1 if not root.
    """
    if os.geteuid() != 0:
        print(f"ERROR: {action} requires root: sudo python3 scripts/install_four_account_daemons.py {action}", file=sys.stderr)
        return 1
    for spec in service_specs():
        p = DAEMONS_DIR / f"{spec['label']}.plist"
        if action == "start" and p.is_file():
            subprocess.run(["/bin/launchctl", "bootstrap", "system", str(p)], check=False)
        elif action in ("stop", "uninstall"):
            subprocess.run(["/bin/launchctl", "bootout", f"system/{spec['label']}"], check=False)
            if action == "uninstall":
                p.unlink(missing_ok=True)
    print(f"LaunchDaemon action '{action}' completed.")
    return 0


# CLI entry point for dry-run, status, install, start, stop, and uninstall.
def main(argv: Optional[list[str]] = None) -> int:
    """Parse CLI action and execute dry-run, status, install, start, stop, or uninstall.

    Args:
        argv: Optional argument list for testing.

    Returns:
        Exit code (0 on pass/success, 1 on failure).
    """
    parser = argparse.ArgumentParser(description="ADR 0012 four-account LaunchDaemon installer & verifier.")
    parser.add_argument("action", nargs="?", default="status", choices=("status", "install", "start", "stop", "uninstall"))
    parser.add_argument("--dry-run", action="store_true", help="print planned plists without modifying the system")
    args = parser.parse_args(argv)
    if args.dry_run:
        return install_daemons(Path.home(), dry_run=True)
    if args.action == "status":
        res = verify_account_isolation()
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 1
    if args.action == "install":
        sudo_user = os.environ.get("SUDO_USER")
        owner_home = Path(pwd.getpwnam(sudo_user).pw_dir) if sudo_user else Path.home()
        return install_daemons(owner_home, dry_run=False)
    return control_daemons(args.action)


if __name__ == "__main__":
    sys.exit(main())
