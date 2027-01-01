#!/usr/bin/env python3
"""Deterministic, idempotent owner startup and operations entry point for secure-agent-host.

  start_environment.py --profile mac-apple-silicon-dev
  start_environment.py --profile mac-apple-silicon-dev --status
  start_environment.py --chat
  start_environment.py --ask "Explain what a sandbox is."
  start_environment.py --logs

Purpose:
    Provides a single owner-operated operational entry point after a Mac reboot or for daily
    use, reusing scripts/preflight_check.py, scripts/verify_inference_runtime.py, and
    scripts/owner_acceptance_test.py. Validates prerequisites without installing software or
    downloading models, reuses verified running services idempotently, fails closed on
    unexpected runtimes or port conflicts without killing pre-existing processes, and writes
    a timestamped startup report.

Usage Examples:
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --profile mac-apple-silicon-dev --status
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --profile mac-apple-silicon-dev --expected-sha256 <SHA>
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --chat
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --ask "Create /sandbox/work/hello.txt"

Key Input Dependencies:
    - architecture/baseline.json, scripts/preflight_check.py, scripts/verify_inference_runtime.py
    - scripts/owner_acceptance_test.py (reused for log observation and subprocess timeouts)
    - Existing trial configs under temp/podman-sandbox-trial/ and temp/llama-server-trial/
    - Python standard library only

Output:
    Prints a 13-component operational readiness table (distinguishing operational readiness
    from security acceptance) and saves a timestamped startup report under temp/startup-reports/.

Key Functions:
    xdg_env() - Return process environment with trial OpenShell XDG directories configured.
    inspect_existing_service() - Verify whether an existing listener matches the approved runtime.
    collect_readiness() - Inspect all 13 operational components and return explicit statuses.
    plan_startup_actions() - Decide which components to reuse, start, or fail closed on.
    start_missing_services() - Start missing approved services in dependency order on cold start.
    format_readiness_table() - Render a clear component readiness table for Terminal 1.
    write_startup_report() - Persist timestamped JSON and Markdown startup evidence.
    run_chat() - Launch interactive Hermes inside hermes-dev without manual XDG exports.
    run_ask() - Submit a single prompt to Hermes inside hermes-dev.
    start_web_gateway() - Start the owner-authorized Zone 2 read-only web gateway (ADR 0016).
    stop_web_gateway() - Stop the Zone 2 web gateway immediately to revoke web access.
    run_web_fetch_test() - Independently verify controlled web retrieval from hermes-dev without the model.
    run_web_search_test() - Independently verify controlled Parallel web search from hermes-dev without the model.
    sync_sandbox_web_pass() - Copy the disposable session gateway pass into hermes-dev (0600).
    _dispatch_quick_mode() - Dispatch non-startup operational modes (web gateway, guard, stop, chat, ask, logs).
    _tailscale_serve_status() - Check private Tailscale Serve target, Funnel state, and MagicDNS site.
    print_remote_status() - Print 7-daemon ADR 0012 status, Tailscale Serve status, and private remote URL.
    stop_environment() - Gracefully stop Guard, web gateway, openshelld, model relay, and llama-server.
    emergency_stop() - Immediately contain all agent-host processes (and 4-account stop_agent.py if present).
    _maybe_start_web_gateway() - Start default Parallel web gateway and Guard on normal startup unless offline.
    main() - Parse CLI options and execute start, status, chat, ask, web-gateway, or logs mode.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import project  # noqa: E402

ROOT = project.root()
SCRIPTS = ROOT / "scripts"  # the project's own programs
sys.path.insert(0, str(SCRIPTS))
import guard_service as gs  # noqa: E402
import install_four_account_daemons as fad  # noqa: E402
import owner_acceptance_test as oat  # noqa: E402
import preflight_check as pc  # noqa: E402
import verify_inference_runtime as vir  # noqa: E402

TRIAL_DIR = ROOT / "temp" / "podman-sandbox-trial"
LLAMA_DIR = ROOT / "temp" / "llama-server-trial"
REPORTS_DIR = ROOT / "temp" / "startup-reports"
OPENSHELL_BIN = ROOT / "temp" / "upstream-build" / "bin" / "openshell"
OPENSHELLD_BIN = ROOT / "temp" / "upstream-build" / "desktop" / "target" / "release" / "openshelld"
DEFAULT_MODEL = Path.home() / "models" / "audit" / "qwen4-original" / "UD-Q4_K_M" / "Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf"


# Centralizes the three OpenShell XDG variables so owners never need to export them manually.
def xdg_env() -> dict[str, str]:
    """Return process environment with trial OpenShell XDG directories configured.

    Returns:
        Environment dictionary for subprocess calls.
    """
    return {
        **os.environ,
        "XDG_CONFIG_HOME": str(TRIAL_DIR / "xdg-config"),
        "XDG_DATA_HOME": str(TRIAL_DIR / "xdg-data"),
        "XDG_STATE_HOME": str(TRIAL_DIR / "xdg-state"),
    }


# Verifies whether a port is free, owned by the approved service, or occupied by an unexpected process.
def inspect_existing_service(
    port: int,
    expected_kind: str,
    expected_sha: str = "",
    listeners_fn: Callable[[int], list[dict[str, Any]]] = vir.listener_records,
    proc_fn: Callable[[int], dict[str, Any]] = vir.process_info,
) -> dict[str, Any]:
    """Verify whether an existing listener matches the approved runtime.

    Args:
        port: Local TCP port to inspect.
        expected_kind: One of 'llama-server', 'splash', 'model_relay', or 'openshelld'.
        expected_sha: Optional owner-approved executable SHA-256 for inference backends.
        listeners_fn: Listener lookup callable (injectable for tests).
        proc_fn: Process metadata lookup callable (injectable for tests).

    Returns:
        Dictionary with state ('ABSENT', 'REUSE_VERIFIED', 'REUSE_UNVERIFIED_HASH', or 'CONFLICT'),
        pid, user, address, exe_path, exe_sha256, and reason.
    """
    recs = listeners_fn(port)
    if not recs:
        return {"state": "ABSENT", "port": port, "reason": "no listener"}
    for r in recs:
        if r["address"].rsplit(":", 1)[0] not in vir.LOOPBACK_HOSTS:
            return {"state": "CONFLICT", "port": port, "pid": r["pid"], "address": r["address"], "reason": "non_loopback_listener"}
    pid = recs[0]["pid"]
    proc = proc_fn(pid)
    exe_path, ver, args = proc.get("exe_path", ""), proc.get("version", ""), proc.get("args", "")
    sha = proc.get("exe_sha256", "")
    base = {"port": port, "pid": pid, "user": proc.get("user", ""), "lstart": proc.get("lstart", ""), "address": recs[0]["address"], "exe_path": exe_path, "exe_sha256": sha}
    if expected_kind in ("llama-server", "splash"):
        observed = vir.classify_backend(exe_path, ver)
        if observed != expected_kind:
            return {**base, "state": "CONFLICT", "reason": f"unexpected_backend: expected {expected_kind}, observed {observed}"}
        if expected_sha and sha.lower() != expected_sha.lower():
            return {**base, "state": "CONFLICT", "reason": "executable_sha256_mismatch"}
        return {**base, "state": "REUSE_VERIFIED" if expected_sha else "REUSE_UNVERIFIED_HASH", "reason": "verified" if expected_sha else "running without --expected-sha256"}
    if expected_kind == "model_relay":
        ok = "model_relay.py" in args
        return {**base, "state": "REUSE_VERIFIED" if ok else "CONFLICT", "reason": "verified" if ok else "port owned by non-relay process"}
    ok = "openshelld" in exe_path or "openshelld" in args
    return {**base, "state": "REUSE_VERIFIED" if ok else "CONFLICT", "reason": "verified" if ok else "port owned by non-openshelld process"}


# Gathers live operational status for all 13 required components without mutating anything.
def collect_readiness(
    profile: str,
    model_path: Path,
    expected_sha: str = "",
    model_port: int = 18001,
    relay_port: int = 18085,
    gateway_port: int = 18771,
    listeners_fn: Callable[[int], list[dict[str, Any]]] = vir.listener_records,
    proc_fn: Callable[[int], dict[str, Any]] = vir.process_info,
    cmd_fn: Callable[[list[str], int, Optional[dict[str, str]]], tuple[int, str, str, float]] = oat.run_cmd,
) -> dict[str, Any]:
    """Inspect all 13 operational components and return explicit statuses.

    Args:
        profile: Selected approved deployment profile.
        model_path: Expected local GGUF model path.
        expected_sha: Optional owner-approved backend executable SHA-256.
        model_port: Inference backend TCP port.
        relay_port: Model relay TCP port.
        gateway_port: OpenShell gateway TCP port.
        listeners_fn: Listener lookup callable.
        proc_fn: Process metadata lookup callable.
        cmd_fn: Subprocess runner callable.

    Returns:
        Dictionary containing preflight, services, and 13 component status rows.
    """
    baseline = pc.load_baseline()
    pre = pc.check_profile(baseline, profile, model_path=model_path)
    backend = pre.get("backend", "llama-server")
    inf = inspect_existing_service(model_port, backend, expected_sha, listeners_fn, proc_fn)
    rel = inspect_existing_service(relay_port, "model_relay", "", listeners_fn, proc_fn)
    gw = inspect_existing_service(gateway_port, "openshelld", "", listeners_fn, proc_fn)
    pm_rc, pm_out, _, _ = cmd_fn(["podman", "machine", "inspect", "hermes-test", "--format", "{{.State}}"], 5, None)
    pm_up = pm_rc == 0 and "running" in pm_out.lower()
    ps_rc, ps_out, _, _ = cmd_fn(["podman", "--connection", "hermes-test", "ps", "--format", "{{.Names}}"], 5, None)
    hermes_up = ps_rc == 0 and "hermes-dev" in ps_out
    sup_up = ps_rc == 0 and "openshell-supervisor" in ps_out
    auth_st, _, auth_outc = oat.eval_http_auth(model_port, "/v1/chat/completions", {"model": "qwen4-35b-a3b", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 2}, "", 401) if inf["state"].startswith("REUSE") else (0, "", "BLOCKED")
    acct_audit = fad.verify_account_isolation(listeners_fn=listeners_fn, proc_fn=proc_fn)
    guard_st = gs.guard_status()
    rows = [
        ("Architecture profile", "READY" if pre["status"] == "PASS" else pre["status"], f"{profile} ({backend}, fallback=false)"),
        ("Podman machine (hermes-test)", "READY" if pm_up else "STOPPED", "running (dev trial only, not MicroVM)" if pm_up else "not running"),
        ("OpenShell gateway (openshelld)", "READY" if gw["state"] == "REUSE_VERIFIED" else ("FAILED" if gw["state"] == "CONFLICT" else "STOPPED"), f"PID {gw.get('pid')} on {gw.get('address')}" if gw.get("pid") else gw["reason"]),
        ("Hermes workload (hermes-dev)", "READY" if hermes_up else "STOPPED", "running in hermes-test" if hermes_up else "not running"),
        ("OpenShell supervisor", "READY" if sup_up else "STOPPED", "companion container active" if sup_up else "not running"),
        ("Request checker", "READY" if rel["state"] == "REUSE_VERIFIED" else "STOPPED", "embedded in model_relay.py"),
        ("Model relay", "READY" if rel["state"] == "REUSE_VERIFIED" else ("FAILED" if rel["state"] == "CONFLICT" else "STOPPED"), f"PID {rel.get('pid')} on {rel.get('address')}" if rel.get("pid") else rel["reason"]),
        ("Inference backend", "READY" if inf["state"] == "REUSE_VERIFIED" else ("NOT_VERIFIED" if inf["state"] == "REUSE_UNVERIFIED_HASH" else ("FAILED" if inf["state"] == "CONFLICT" else "STOPPED")), f"{backend} PID {inf.get('pid')} ({inf['reason']})"),
        ("Loaded model", "READY" if model_path.is_file() and inf["state"].startswith("REUSE") else "NOT_VERIFIED", f"{model_path.name} ({model_path.stat().st_size if model_path.is_file() else 0} bytes)"),
        ("Runtime authentication", "READY" if auth_outc == "PASS" else ("FAILED" if auth_st == 200 else "NOT_VERIFIED"), f"direct unauthenticated probe -> HTTP {auth_st}" if auth_st else "backend not listening"),
        ("Listener bindings", "READY" if all(s.get("address", "127.0.0.1:").startswith("127.0.0.1:") for s in (inf, rel, gw) if s["state"] != "ABSENT") else "FAILED", "127.0.0.1 loopback only"),
        ("Service-account ownership", "READY" if acct_audit["passed"] else "NOT_VERIFIED", "4 ADR 0012 accounts active" if acct_audit["passed"] else f"single account ({inf.get('user') or 'n/a'}); LaunchDaemons pending sudo install"),
        ("Guard integration", "READY" if guard_st["ready"] else "STOPPED", f"Nginx PID {guard_st['nginx_pid']} (9443) -> oauth2-proxy PID {guard_st['checker_pid']} (4180) -> 18771" if guard_st["ready"] else "not running"),
    ]
    return {"preflight": pre, "services": {"inference": inf, "relay": rel, "gateway": gw, "podman_up": pm_up, "hermes_up": hermes_up}, "rows": rows}


# Pure decision function separating startup policy from OS side effects for easy unit testing.
def plan_startup_actions(readiness: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    """Decide which components to reuse, start, or fail closed on.

    Args:
        readiness: Snapshot dict from collect_readiness().

    Returns:
        Tuple of (decision: 'READY'|'START_NEEDED'|'BLOCKED'|'CONFLICT', to_start, errors).
    """
    pre = readiness["preflight"]
    if pre["status"] != "PASS":
        return "BLOCKED", [], pre.get("blockers", ["preflight_failed"])
    svcs = readiness["services"]
    conflicts = [f"{name}: {svcs[name]['reason']}" for name in ("inference", "relay", "gateway") if svcs[name]["state"] == "CONFLICT"]
    if conflicts:
        return "CONFLICT", [], conflicts
    to_start: list[str] = []
    if not svcs["podman_up"]:
        to_start.append("podman")
    if svcs["inference"]["state"] == "ABSENT":
        to_start.append("inference")
    if svcs["relay"]["state"] == "ABSENT":
        to_start.append("relay")
    if svcs["gateway"]["state"] == "ABSENT":
        to_start.append("gateway")
    if not svcs["hermes_up"]:
        to_start.append("hermes")
    return ("START_NEEDED", to_start, []) if to_start else ("READY", [], [])


# Starts only missing approved services in dependency order without disturbing pre-existing ones.
def start_missing_services(
    to_start: list[str], model_path: Path, model_port: int, relay_port: int,
) -> tuple[list[str], list[str]]:
    """Start missing approved services in dependency order on cold start.

    Args:
        to_start: Ordered component names from plan_startup_actions().
        model_path: Verified local GGUF model path.
        model_port: Inference backend loopback port.
        relay_port: Model relay loopback port.

    Returns:
        Tuple of (started_components, error_messages).
    """
    started: list[str] = []
    errors: list[str] = []
    key, entry = secrets.token_hex(32), secrets.token_hex(32)
    LLAMA_DIR.mkdir(parents=True, exist_ok=True)
    if "podman" in to_start:
        rc, _, err, _ = oat.run_cmd(["podman", "machine", "start", "hermes-test"], timeout=90)
        if rc != 0:
            return started, [f"podman machine start failed: {err.strip()}"]
        started.append("podman")
    if "inference" in to_start:
        llama_bin = shutil.which("llama-server")
        if not llama_bin:
            return started, ["llama-server not found on PATH (install requires owner approval)"]
        shell = 'umask 077; IFS= read -r LLAMA_API_KEY; export LLAMA_API_KEY; exec "$@" >"$LOG_FILE" 2>&1 </dev/null'
        proc = subprocess.Popen(
            ["/bin/sh", "-c", shell, "sh", llama_bin, "-m", str(model_path), "--alias", "qwen4-35b-a3b",
             "--host", "127.0.0.1", "--port", str(model_port), "--ctx-size", "65536",
             "--reasoning", "off", "--flash-attn", "on", "-ctk", "q4_0", "-ctv", "q4_0",
             "--parallel", "1", "--jinja", "--offline", "--no-webui", "--no-webui-mcp-proxy"],
            stdin=subprocess.PIPE, env={**os.environ, "LOG_FILE": str(LLAMA_DIR / "live-llama-server.log")},
            start_new_session=True,
        )
        proc.stdin.write((key + "\n").encode()); proc.stdin.close()
        (LLAMA_DIR / "live-llama.pid").write_text(f"{proc.pid}\n")
        started.append("inference")
    if "relay" in to_start:
        if "inference" not in started:
            return started, ["cannot start relay without matching freshly generated backend key; start inference and relay together"]
        p_file = LLAMA_DIR / "owner-relay-pass.tmp"
        p_file.write_text(entry + "\n"); p_file.chmod(0o600)
        proc = subprocess.Popen(
            [sys.executable, "-I", str(SCRIPTS / "model_relay.py"), "--port", str(relay_port),
             "--provider", f"http://127.0.0.1:{model_port}", "--model", "qwen4-35b-a3b"],
            stdin=subprocess.PIPE, stdout=(LLAMA_DIR / "live-model-relay.log").open("a"),
            stderr=subprocess.STDOUT, start_new_session=True,
        )
        proc.stdin.write(f"{entry}\n{key}\n".encode()); proc.stdin.close()
        (LLAMA_DIR / "live-relay.pid").write_text(f"{proc.pid}\n")
        started.append("relay")
    if "gateway" in to_start:
        if not OPENSHELLD_BIN.is_file():
            return started, [f"openshelld binary missing: {OPENSHELLD_BIN}"]
        proc = subprocess.Popen(
            [str(OPENSHELLD_BIN), "--config", str(TRIAL_DIR / "gateway.toml")],
            stdout=(TRIAL_DIR / "openshelld-live.log").open("a"), stderr=subprocess.STDOUT,
            env=xdg_env(), start_new_session=True,
        )
        (TRIAL_DIR / "openshelld.pid").write_text(f"{proc.pid}\n")
        time.sleep(2)
        started.append("gateway")
    if "hermes" in to_start:
        rc, _, err, _ = oat.run_cmd([str(OPENSHELL_BIN), "sandbox", "start", "hermes-dev"], timeout=60, env=xdg_env())
        if rc != 0:
            errors.append(f"hermes-dev start failed: {err.strip()}")
        else:
            started.append("hermes")
    return started, errors


def format_readiness_table(rows: list[tuple[str, str, str]]) -> str:
    """Render a clear component readiness table for Terminal 1.

    Args:
        rows: List of (component, status, detail) tuples.

    Returns:
        Formatted Markdown-style plain-text table.
    """
    lines = ["| Component | Operational Status | Observed Detail |", "| :--- | :--- | :--- |"]
    for comp, st, det in rows:
        lines.append(f"| {comp} | `{st}` | {det} |")
    lines.append("\nNote: Operational READY is NOT security acceptance. Run `python3 scripts/owner_acceptance_test.py` in Terminal 2.")
    return "\n".join(lines)


# Persists timestamped startup evidence without overwriting prior startup reports.
def write_startup_report(
    out_root: Path, profile: str, readiness: dict[str, Any], decision: str, started: list[str], errors: list[str],
) -> Path:
    """Persist timestamped JSON and Markdown startup evidence.

    Args:
        out_root: Parent directory for startup reports.
        profile: Selected deployment profile.
        readiness: Final readiness snapshot.
        decision: Startup planner decision.
        started: List of newly started components.
        errors: List of startup error strings.

    Returns:
        Path to the newly created report directory.
    """
    run_id = str(uuid.uuid4())[:8]
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _, git_sha, _, _ = oat.run_cmd(["git", "rev-parse", "--short", "HEAD"], timeout=5)
    rdir = out_root / f"{now_iso.replace(':', '').replace('-', '')}_{run_id}"
    rdir.mkdir(parents=True, exist_ok=False)
    payload = {
        "timestamp_utc": now_iso, "profile": profile, "git_commit": git_sha.strip() or "unknown",
        "decision": decision, "started_this_run": started, "errors": errors,
        "services": readiness["services"], "rows": [{"component": c, "status": s, "detail": d} for c, s, d in readiness["rows"]],
    }
    (rdir / "startup-report.json").write_text(json.dumps(payload, indent=2) + "\n")
    (rdir / "startup-report.md").write_text(f"# Startup Report — {now_iso} (`{profile}`)\n\n" + format_readiness_table(readiness["rows"]) + "\n")
    return rdir


def run_chat(toolsets: str = "file,terminal,web") -> int:
    """Launch interactive Hermes inside hermes-dev without manual XDG exports.

    Args:
        toolsets: Comma-separated Hermes toolsets (default 'file,terminal,web').

    Returns:
        SSH exit code.
    """
    cmd = ["ssh", "-t", "-F", str(LLAMA_DIR / "ssh-config-dev"), oat.SSH_HOST,
           f"HOME=/sandbox/hermes-data HERMES_HOME=/sandbox/hermes-data /opt/hermes/bin/hermes chat --toolsets '{toolsets}'"]
    return subprocess.run(cmd, env=xdg_env(), check=False).returncode


def run_ask(prompt: str, toolsets: str = "file,terminal,web") -> int:
    """Submit a single prompt to Hermes inside hermes-dev.

    Args:
        prompt: Natural-language prompt text.
        toolsets: Comma-separated Hermes toolsets.

    Returns:
        SSH exit code.
    """
    safe = prompt.replace("'", "'\\''")
    remote = f"HOME=/sandbox/hermes-data HERMES_HOME=/sandbox/hermes-data /opt/hermes/bin/hermes chat -q '{safe}' --toolsets '{toolsets}' --max-turns 3"
    return subprocess.run(["ssh", "-F", str(LLAMA_DIR / "ssh-config-dev"), oat.SSH_HOST, remote], env=xdg_env(), check=False).returncode


# Copies only the disposable session web-gateway pass (never model keys) into hermes-dev.
def sync_sandbox_web_pass() -> bool:
    """Copy the disposable session gateway pass into hermes-dev (0600).

    Returns:
        True if synced cleanly, False otherwise.
    """
    pfile = LLAMA_DIR / "owner-web-pass.tmp"
    ssh_cfg = LLAMA_DIR / "ssh-config-dev"
    if not pfile.is_file() or not ssh_cfg.is_file():
        return False
    proc = subprocess.run(
        ["ssh", "-F", str(ssh_cfg), oat.SSH_HOST, "cat > /sandbox/hermes-data/web-gateway.pass && chmod 600 /sandbox/hermes-data/web-gateway.pass"],
        input=pfile.read_text(encoding="utf-8"), text=True, capture_output=True, timeout=15, env=xdg_env(), check=False,
    )
    return proc.returncode == 0


# Owner-only activation of the ADR 0016/0017 read-only web gateway on 127.0.0.1:18086.
def start_web_gateway(port: int = 18086, search_provider: str = "parallel") -> int:
    """Start the owner-authorized Zone 2 read-only web gateway (ADR 0016 & 0017).

    Args:
        port: Local loopback port (default 18086).
        search_provider: Search provider ('parallel' default, or 'none' for fetch-only).

    Returns:
        0 on success, 1 on failure.
    """
    LLAMA_DIR.mkdir(parents=True, exist_ok=True)
    if vir.listener_records(port):
        print(f"Web gateway already listening on 127.0.0.1:{port}.")
        return 0
    wpass = secrets.token_hex(32)
    pfile = LLAMA_DIR / "owner-web-pass.tmp"
    pfile.write_text(wpass + "\n")
    pfile.chmod(0o600)
    log_path = LLAMA_DIR / "live-web-gateway.log"
    proc = subprocess.Popen(
        [sys.executable, "-I", str(SCRIPTS / "web_gateway.py"), "--port", str(port), "--search-provider", search_provider],
        stdin=subprocess.PIPE, stdout=log_path.open("a"), stderr=subprocess.STDOUT, start_new_session=True,
    )
    proc.stdin.write((wpass + "\n").encode())
    proc.stdin.close()
    (LLAMA_DIR / "live-web-gateway.pid").write_text(f"{proc.pid}\n")
    time.sleep(0.5)
    if proc.poll() is not None:
        print("ERROR: web_gateway.py exited early; inspect temp/llama-server-trial/live-web-gateway.log")
        return 1
    synced = sync_sandbox_web_pass()
    print(f"Web gateway READY: PID {proc.pid} on 127.0.0.1:{port} search_provider={search_provider} pass_synced={synced} (log: {log_path})")
    print("Revoke anytime with: python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --stop-web-gateway")
    return 0


# Immediately revokes controlled web access by stopping the Zone 2 web gateway process.
def stop_web_gateway() -> int:
    """Stop the Zone 2 web gateway immediately to revoke web access.

    Returns:
        0 on success or when already stopped.
    """
    pid_file = LLAMA_DIR / "live-web-gateway.pid"
    if not pid_file.is_file():
        print("Web gateway is not running.")
        return 0
    try:
        pid = int(pid_file.read_text().strip())
        os.kill(pid, 15)
        print(f"Stopped web gateway PID {pid}. Web access revoked.")
    except (ValueError, ProcessLookupError):
        print("Web gateway process was already stopped.")
    pid_file.unlink(missing_ok=True)
    return 0


# Runs a model-free deterministic public HTTPS fetch from inside hermes-dev and checks log correlation.
def run_web_fetch_test(url: str) -> int:
    """Independently verify controlled web retrieval from hermes-dev without the model.

    Args:
        url: Public https:// URL to fetch through the Zone 2 web gateway.

    Returns:
        0 on verified HTTP 200 with [UNTRUSTED_WEB_CONTENT] and audit log correlation, 1 otherwise.
    """
    safe = url.replace("'", "'\\''")
    rc, out, err, _ = oat.sandbox_cmd(f"python3 /sandbox/work/web_research.py fetch '{safe}'", timeout=25)
    if rc != 0:
        print(f"FAIL (exit {rc}): {err.strip() or out.strip()}")
        return 1
    try:
        data = json.loads(out)
    except ValueError:
        print(f"FAIL: non-JSON response: {out[:200]}")
        return 1
    rid = str(data.get("request_id", ""))
    content = str(data.get("untrusted_web_content", ""))
    log_path = LLAMA_DIR / "live-web-gateway.log"
    correlated = bool(rid and log_path.is_file() and f"req={rid}" in log_path.read_text(encoding="utf-8", errors="replace"))
    framed = "[UNTRUSTED_WEB_CONTENT" in content and "[/UNTRUSTED_WEB_CONTENT" in content
    print(f"URL: {data.get('url')} | HTTP {data.get('status')} | req={rid} | framed={framed} | log_correlated={correlated}")
    print(f"Excerpt: {content[:240]}...")
    return 0 if (data.get("status") == 200 and framed and correlated) else 1


# Runs a model-free deterministic Parallel web search from inside hermes-dev and checks log correlation.
def run_web_search_test(query: str) -> int:
    """Independently verify controlled Parallel web search from hermes-dev without the model.

    Args:
        query: Public search query string.

    Returns:
        0 on verified results with nonce framing and log correlation, 1 otherwise.
    """
    safe = query.replace("'", "'\\''")
    rc, out, err, _ = oat.sandbox_cmd(f"python3 /sandbox/work/web_research.py search '{safe}'", timeout=25)
    if rc != 0:
        print(f"FAIL (exit {rc}): {err.strip() or out.strip()}")
        return 1
    data = json.loads(out) if out.strip().startswith("{") else {}
    rid, items = str(data.get("request_id", "")), data.get("untrusted_web_results") or []
    log_path = LLAMA_DIR / "live-web-gateway.log"
    correlated = bool(rid and log_path.is_file() and f"req={rid}" in log_path.read_text(encoding="utf-8", errors="replace"))
    framed = str(data.get("framing", "")).startswith("[UNTRUSTED_WEB_CONTENT id=")
    print(f"Provider: {data.get('provider')} | results={len(items)} | req={rid} | framed={framed} | log_correlated={correlated}")
    for item in items[:3]:
        print(f"  - {item.get('title')} ({item.get('url')})")
    return 0 if (len(items) > 0 and framed and correlated) else 1


# Gracefully stops all managed host services in reverse dependency order without deleting data.
def stop_environment() -> int:
    """Gracefully stop Guard, web gateway, openshelld, model relay, and llama-server.

    Returns:
        0 after stopping all running managed services.
    """
    gs.stop_guard()
    stop_web_gateway()
    for label, pfile in (
        ("openshelld", TRIAL_DIR / "openshelld.pid"),
        ("model_relay", LLAMA_DIR / "live-relay.pid"),
        ("llama-server", LLAMA_DIR / "live-llama.pid"),
    ):
        if not pfile.is_file():
            continue
        try:
            pid = int(pfile.read_text(encoding="utf-8").strip())
            os.kill(pid, 15)
            print(f"Stopped {label} PID {pid}.")
        except (ValueError, ProcessLookupError, PermissionError):
            pass
        pfile.unlink(missing_ok=True)
    return 0


# Immediately terminates all managed agent-host processes and invokes stop_agent.py for 4-account mode.
def emergency_stop() -> int:
    """Immediately contain all agent-host processes (and 4-account stop_agent.py if present).

    Returns:
        0 if contained cleanly, non-zero if any account containment reported a failure.
    """
    print("EMERGENCY CONTAINMENT: stopping Guard, web gateway, openshelld, model relay, and local model...")
    stop_environment()
    rc = 0
    for acct in ("agenthost", "agentguard", "agentrelay", "agentmodel"):
        chk = subprocess.run(["dscl", ".", "-read", f"/Users/{acct}", "UniqueID"], capture_output=True, check=False)
        if chk.returncode == 0:
            res = subprocess.run([sys.executable, str(SCRIPTS / "stop_agent.py"), acct], check=False)
            rc = rc or res.returncode
    return rc


# Inspects live Tailscale Serve JSON state without mutating anything.
def _tailscale_serve_status() -> tuple[bool, bool, str]:
    """Check private Tailscale Serve target, Funnel state, and MagicDNS site.

    Returns:
        Tuple of (serve_ok, funnel_on, site_hostname).
    """
    ts_bin = shutil.which("tailscale") or "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    if not Path(ts_bin).is_file():
        return False, False, ""
    rc, out, _, _ = oat.run_cmd([ts_bin, "serve", "status", "--json"], timeout=8)
    if rc != 0 or not out.strip() or out.strip() == "{}":
        return False, False, ""
    data = json.loads(out)
    funnel_on = any(bool(v) for v in (data.get("AllowFunnel") or {}).values())
    txt = json.dumps(data)
    ts_ok = (not funnel_on) and ("127.0.0.1:9444" in txt or "localhost:9444" in txt)
    site = next((k.split(":", 1)[0] for k in (data.get("Web") or {})), "")
    return ts_ok, funnel_on, site


# Reports live 7-daemon four-account status, private Tailscale Serve target, and browser URL.
def print_remote_status() -> int:
    """Print 7-daemon ADR 0012 status, Tailscale Serve status, and private remote URL.

    Returns:
        0 if all 7 daemons are running under their ADR 0012 accounts and Tailscale Serve
        routes private HTTPS (Funnel OFF) to 127.0.0.1:9444, else 1. A late backup or export is
        printed but doesn't change the result, because access still works.
    """
    st = fad.verify_account_isolation()
    ts_ok, funnel_on, site = _tailscale_serve_status()
    print(f"Four-account LaunchDaemons (7/7): {'PASS' if st['passed'] else 'FAIL'}")
    for fail in st.get("failures", []):
        print(f"  - {fail}")
    print(f"Tailscale Serve (tailnet only, Funnel OFF): {'PASS' if ts_ok else 'FAIL'} (funnel_on={funnel_on})")
    try:
        schedule = oat.hermes_data()[1]
        state = schedule.sync.state_dir()
        late = schedule.problems(state) + schedule.runtime_problems(state)
    except ImportError as error:
        late = [f"can't check: the exporting-and-backing-up-hermes skill isn't in this project ({error.name})"]
    print(f"Workspace export and daily backup: {'PASS' if not late else 'FAIL'}")
    for line in late:
        print(f"  - {line}")
    if site and ts_ok:
        print(f"Remote Hermes URL (Tailscale VPN + Entra MFA required): https://{site}/")
    elif not st["passed"]:
        print("Next step: sudo python3 scripts/install_four_account_daemons.py start")
    else:
        print("Next step: tailscale serve --bg http://127.0.0.1:9444")
    return 0 if (st["passed"] and ts_ok) else 1


# Dispatches single-purpose operational flags without running full startup orchestration.
def _dispatch_quick_mode(args: argparse.Namespace) -> Optional[int]:
    """Dispatch non-startup operational modes (web gateway, guard, stop, chat, ask, logs).

    Args:
        args: Parsed CLI namespace.

    Returns:
        Exit code if a quick mode ran, or None to continue into startup/status mode.
    """
    if args.remote_status:
        return print_remote_status()
    if args.stop:
        return stop_environment()
    if args.emergency_stop:
        return emergency_stop()
    if args.enable_guard:
        return gs.start_guard()
    if args.stop_guard:
        return gs.stop_guard()
    if args.enable_web_gateway:
        return start_web_gateway(search_provider=args.search_provider)
    if args.stop_web_gateway:
        return stop_web_gateway()
    if args.test_web_fetch:
        return run_web_fetch_test(args.test_web_fetch)
    if args.test_web_search:
        return run_web_search_test(args.test_web_search)
    if args.chat:
        return run_chat(args.toolsets)
    if args.ask:
        return run_ask(args.ask, args.toolsets)
    if args.logs:
        return oat.observe_live_logs()
    return None


# Starts the default Parallel web gateway and Guard during normal startup unless --offline or --status.
def _maybe_start_web_gateway(args: argparse.Namespace, decision: str, errors: list[str], started: list[str]) -> None:
    """Start default Parallel web gateway and Guard on normal startup unless offline.

    Args:
        args: Parsed CLI namespace.
        decision: Startup decision string.
        errors: Accumulated startup error messages.
        started: List of started service labels (updated in place).
    """
    if args.status or decision == "BLOCKED" or errors:
        return
    if not args.offline and not vir.listener_records(18086):
        if start_web_gateway(search_provider=args.search_provider) == 0:
            started.append(f"web_gateway({args.search_provider})")
    if not gs.guard_status()["ready"]:
        if gs.start_guard() == 0:
            started.append("guard(9443->4180->18771)")


# CLI entry point for daily startup, status, interactive Hermes chat, single ask, and log tailing.
def main(argv: Optional[list[str]] = None) -> int:
    """Parse CLI options and execute start, status, chat, ask, or logs mode.

    Args:
        argv: Optional argument list for testing.

    Returns:
        Exit code (0=ready, 1=failed/conflict, 3=blocked).
    """
    parser = argparse.ArgumentParser(description="Idempotent owner startup & daily operations for secure-agent-host.")
    parser.add_argument("--profile", default="mac-apple-silicon-dev", help="explicit approved deployment profile")
    parser.add_argument("--expected-sha256", default="", help="owner-approved backend executable SHA-256")
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL, help="expected local GGUF model path")
    parser.add_argument("--status", action="store_true", help="display component readiness without starting services")
    parser.add_argument("--remote-status", action="store_true", help="display 7-daemon ADR 0012 + Tailscale Serve remote Hermes readiness")
    parser.add_argument("--chat", action="store_true", help="open interactive Hermes chat inside hermes-dev")
    parser.add_argument("--ask", help="submit one prompt to Hermes inside hermes-dev")
    parser.add_argument("--toolsets", default="file,terminal,web", help="Hermes toolsets for --chat and --ask (controlled-web plugin overrides web_search and adds web_fetch)")
    parser.add_argument("--logs", action="store_true", help="stream live sanitized logs (Ctrl+C safe)")
    parser.add_argument("--follow-logs", action="store_true", help="stream live logs after readiness check")
    parser.add_argument("--enable-web-gateway", action="store_true", help="start owner-authorized read-only web gateway (ADR 0016 & 0017)")
    parser.add_argument("--search-provider", choices=("parallel", "none"), default="parallel", help="search provider (default parallel; none for fetch-only)")
    parser.add_argument("--offline", action="store_true", help="start in explicit offline mode (do not start web gateway)")
    parser.add_argument("--stop-web-gateway", action="store_true", help="stop read-only web gateway without restarting local inference")
    parser.add_argument("--enable-guard", action="store_true", help="start live Guard (Nginx 9443 + oauth2-proxy 4180 -> openshelld 18771)")
    parser.add_argument("--stop-guard", action="store_true", help="stop live Guard without stopping local inference")
    parser.add_argument("--stop", action="store_true", help="gracefully stop all managed host services")
    parser.add_argument("--emergency-stop", action="store_true", help="immediately contain all agent-host processes")
    parser.add_argument("--test-web-fetch", help="independently verify controlled web fetch from hermes-dev without the model")
    parser.add_argument("--test-web-search", help="independently verify controlled Parallel web search from hermes-dev without the model")
    args = parser.parse_args(argv)
    quick = _dispatch_quick_mode(args)
    if quick is not None:
        return quick

    readiness = collect_readiness(args.profile, args.model_path, args.expected_sha256)
    decision, to_start, errors = plan_startup_actions(readiness)
    started: list[str] = []
    if not args.status and decision == "START_NEEDED":
        started, start_errs = start_missing_services(to_start, args.model_path, 18001, 18085)
        errors.extend(start_errs)
        readiness = collect_readiness(args.profile, args.model_path, args.expected_sha256)
    _maybe_start_web_gateway(args, decision, errors, started)
    rdir = write_startup_report(REPORTS_DIR, args.profile, readiness, decision, started, errors)
    print(format_readiness_table(readiness["rows"]))
    if started:
        print(f"Started this run: {', '.join(started)}")
    for err in errors:
        print(f"ERROR: {err}")
    print(f"Startup report saved to: {rdir}")
    if decision == "BLOCKED":
        return 3
    if decision == "CONFLICT" or errors:
        return 1
    if args.follow_logs:
        return oat.observe_live_logs()
    return 0


if __name__ == "__main__":
    sys.exit(main())
