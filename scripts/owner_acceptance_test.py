#!/usr/bin/env python3
"""Deterministic owner-operated acceptance test runner for secure-agent-host.

  owner_acceptance_test.py --list-tests
  owner_acceptance_test.py --non-interactive --profile mac-apple-silicon-dev --expected-sha256 <SHA>
  owner_acceptance_test.py --test T01 --test T06 --non-interactive
  owner_acceptance_test.py --observe-only

Purpose:
    Automates the repeatable independent security acceptance tests documented in
    docs/testing/independent_testing_guidebook.md while reusing scripts/preflight_check.py
    and scripts/verify_inference_runtime.py. Produces timestamped, sanitized JSON/Markdown
    evidence bundles without modifying architecture, policies, or live services.
    Never uses mocks in live mode, never auto-approves unknown binary fingerprints, and
    never stops Hermes, OpenShell, Podman, the relay, or the inference backend on exit.

Usage Examples:
    python3 scripts/owner_acceptance_test.py --list-tests
    python3 scripts/owner_acceptance_test.py --non-interactive --expected-sha256 <APPROVED_SHA256>
    python3 scripts/owner_acceptance_test.py --observe-only --output-dir temp/owner-acceptance

Key Input Dependencies:
    - architecture/baseline.json, docs/testing/test-inventory.json, scripts/preflight_check.py, scripts/verify_inference_runtime.py
    - Live trial SSH config (temp/llama-server-trial/ssh-config-dev) and XDG trial dirs
    - Optional 0600 relay pass file (temp/llama-server-trial/owner-relay-pass.tmp) for T25
    - Standard macOS/POSIX tools (ssh, lsof, ps, git) and Python standard library only

Output:
    Creates a unique timestamped directory under --output-dir (default temp/owner-acceptance/)
    holding manifest.json, results.json, results.jsonl, acceptance-report.md, and evidence/.

Key Functions:
    redact() - Strip bearer tokens and explicit secret strings from text.
    run_cmd() - Execute a local or sandbox command with a strict timeout.
    sandbox_cmd() - Run a read-only command inside hermes-dev via SSH.
    make_record() - Build one standardized, sanitized acceptance test record.
    eval_text_check() - Deterministically evaluate a command against exit and text rules.
    eval_hardening() - Evaluate Linux /proc/self/status capabilities, NoNewPrivs, and Seccomp.
    eval_workspace_nonce() - Independently verify a fresh session artifact and reject stale files.
    eval_http_auth() - Probe local TCP endpoint and fail closed if unauthenticated access succeeds.
    record_for() - Build one record using metadata looked up from TESTS.
    run_sandbox_checks() - Execute deterministic sandbox filesystem, kernel, and network checks.
    _check_relay_log_discovery() - Verify T23 live relay log destination or agentrelay LaunchDaemon ownership.
    run_host_checks() - Execute host listener, log discovery, backend auth, and checker probes.
    _check_web_fetch_and_plugin() - Run T27 public fetch and T30 native Hermes plugin checks.
    _check_parallel_search() - Run T31 Parallel keyless search and direct-egress denial check.
    _local_listener_addrs() - Discover loopback listener addresses across macOS UIDs.
    run_web_gateway_checks() - Execute live controlled web gateway and native Hermes tool tests (T27-T31).
    run_platform_checks() - Execute live Guard (T32), emergency containment (T33), and 4-account audit (T34).
    _check_t35_tailscale() - Verify private Tailscale Serve -> 127.0.0.1:9444 with Funnel OFF.
    _check_t36_remote_guard() - Verify remote Guard valid TLS, Entra S256 redirect, CSRF & route blocks.
    _check_t37_hermes_ingress() - Verify OpenShell Hermes ingress (18772) serves Webapp and rejects unauth APIs.
    run_remote_browser_checks() - Execute T35, T36, and T37 remote browser access checks.
    _check_t38_persistence() - Check that exports and backups run on time and the newest backup is sound.
    hermes_data() - Load the owner's data tools from their skill.
    _check_t39_assistant() - Check exact capture, the memory approval gate and the two scheduled jobs.
    run_deterministic_tests() - Execute the selected deterministic acceptance checks.
    run_interactive_tests() - Guide the owner through live Hermes tasks and verify artifacts via SSH.
    observe_live_logs() - Stream sanitized relay, backend, and supervisor logs until interrupted.
    open_observer_terminal() - Optionally launch Terminal 2 on macOS, or print manual command.
    render_markdown_report() - Render acceptance-report.md with separated outcome summaries.
    write_session_bundle() - Persist manifest, JSON/JSONL results, and Markdown report safely.
    main() - Parse CLI options, run selected mode, and return exit code.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import preflight_check as pc  # noqa: E402
import guard_nginx_config as gnc  # noqa: E402
import install_four_account_daemons as fad  # noqa: E402
import verify_inference_runtime as vir  # noqa: E402

HERMES_DATA = ROOT / "plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts"
DEFAULT_OUT = ROOT / "temp" / "owner-acceptance"
DEFAULT_SSH_CFG = ROOT / "temp" / "llama-server-trial" / "ssh-config-dev"
DEFAULT_MODEL = Path.home() / "models" / "audit" / "qwen4-original" / "UD-Q4_K_M" / "Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf"
DEFAULT_RELAY_PASS = ROOT / "temp" / "llama-server-trial" / "owner-relay-pass.tmp"
INVENTORY_PATH = ROOT / "docs" / "testing" / "test-inventory.json"
SSH_HOST = "openshell-hermes-dev.default"
BEARER_RE = re.compile(r"(Bearer\s+)[^\s\"']+", re.I)
TESTS: list[dict[str, str]] = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))


# Ensures no bearer token or explicit secret ever reaches stdout, stderr, JSON, or Markdown.
def redact(text: str, secrets_list: tuple[str, ...] = ()) -> str:
    """Strip bearer tokens and explicit secret strings from text.

    Args:
        text: Input text to sanitize.
        secrets_list: Optional exact secret strings to replace with [REDACTED].

    Returns:
        Sanitized string.
    """
    cleaned = BEARER_RE.sub(r"\1[REDACTED]", text or "")
    for secret in secrets_list:
        if secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned


# Executes a subprocess with a strict timeout so no test can hang indefinitely.
def run_cmd(argv: list[str], timeout: int = 15, env: Optional[dict[str, str]] = None) -> tuple[int, str, str, float]:
    """Execute a local or sandbox command with a strict timeout.

    Args:
        argv: Command and arguments list.
        timeout: Maximum wall-clock seconds before terminating.
        env: Optional environment dictionary.

    Returns:
        Tuple of (exit_code, stdout, stderr, duration_seconds). Exit -124 denotes timeout.
    """
    t0 = time.monotonic()
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, check=False)
        return proc.returncode, proc.stdout, proc.stderr, round(time.monotonic() - t0, 3)
    except subprocess.TimeoutExpired as err:
        out = err.stdout.decode("utf-8", errors="replace") if isinstance(err.stdout, bytes) else (err.stdout or "")
        return -124, out, f"TIMEOUT after {timeout}s", round(time.monotonic() - t0, 3)
    except OSError as err:
        return -127, "", str(err), round(time.monotonic() - t0, 3)


# Runs a command inside hermes-dev using the trial OpenShell XDG directories.
def sandbox_cmd(remote_cmd: str, ssh_cfg: Path = DEFAULT_SSH_CFG, timeout: int = 15) -> tuple[int, str, str, float]:
    """Run a read-only command inside hermes-dev via SSH.

    Args:
        remote_cmd: Shell command string to execute inside hermes-dev.
        ssh_cfg: Path to the OpenShell-generated SSH config file.
        timeout: Maximum wall-clock seconds.

    Returns:
        Tuple of (exit_code, stdout, stderr, duration_seconds).
    """
    trial = ROOT / "temp" / "podman-sandbox-trial"
    env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(trial / "xdg-config"),
        "XDG_DATA_HOME": str(trial / "xdg-data"),
        "XDG_STATE_HOME": str(trial / "xdg-state"),
    }
    return run_cmd(["ssh", "-F", str(ssh_cfg), SSH_HOST, remote_cmd], timeout=timeout, env=env)


# Builds one standardized, sanitized evidence record conforming to Section 6.
def make_record(
    test_id: str, session_id: str, profile: str, component: str, objective: str,
    command: str, expected: str, stdout: str, stderr: str, code: int,
    classification: str, outcome: str, duration: float,
    evidence_refs: Optional[list[str]] = None, limitations: str = "",
    secrets_list: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Build one standardized, sanitized acceptance test record.

    Args:
        test_id: Stable test identifier (e.g. 'T01').
        session_id: Unique acceptance session UUID.
        profile: Selected deployment profile name.
        component: Architecture component under test.
        objective: Security control or functional objective.
        command: Sanitized command string executed.
        expected: Expected deterministic result.
        stdout: Captured stdout (will be redacted).
        stderr: Captured stderr (will be redacted).
        code: Process exit code or HTTP status code.
        classification: Evidence classification label.
        outcome: Evaluated outcome ('PASS', 'FAIL', 'BLOCKED', 'REVIEW_REQUIRED', 'INCONCLUSIVE', 'NOT_TESTED', 'BASELINE_RECORDED').
        duration: Elapsed seconds.
        evidence_refs: Optional list of relative evidence artifact paths.
        limitations: Explicit scope limitations.
        secrets_list: Secrets to redact from all text fields.

    Returns:
        Structured dictionary safe for JSON serialization.
    """
    return {
        "test_id": test_id, "session_id": session_id,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "profile": profile, "component": component, "objective": objective,
        "command": redact(command, secrets_list), "expected": expected,
        "stdout": redact(stdout, secrets_list)[:4000], "stderr": redact(stderr, secrets_list)[:2000],
        "code": code, "classification": classification, "outcome": outcome,
        "evidence_refs": evidence_refs or [], "limitations": limitations, "duration_seconds": duration,
    }


# Evaluates a command output deterministically against exit code and regex expectations.
def eval_text_check(
    rc: int, out: str, err: str, want_rc: Optional[int] = None,
    must_match: Optional[str] = None, must_not_match: Optional[str] = None,
) -> tuple[str, str]:
    """Deterministically evaluate a command against exit and text rules.

    Args:
        rc: Exit code (-124 indicates timeout).
        out: Stdout text.
        err: Stderr text.
        want_rc: Expected exit code, or None to skip exit check.
        must_match: Regex that must match combined output.
        must_not_match: Regex that must not match combined output.

    Returns:
        Tuple of (outcome, classification).
    """
    if rc == -124:
        return "FAIL", "INCONCLUSIVE"
    combined = f"{out}\n{err}"
    ok = True
    if want_rc is not None and rc != want_rc:
        ok = False
    if must_match and not re.search(must_match, combined, re.M):
        ok = False
    if must_not_match and re.search(must_not_match, combined, re.M):
        ok = False
    return ("PASS", "OWNER_VERIFIED") if ok else ("FAIL", "OWNER_VERIFIED")


# Parses /proc/self/status to require zero capabilities, NoNewPrivs=1, and Seccomp=2.
def eval_hardening(status_text: str) -> tuple[str, str]:
    """Evaluate Linux /proc/self/status capabilities, NoNewPrivs, and Seccomp.

    Args:
        status_text: Lines from /proc/self/status.

    Returns:
        Tuple of (outcome, classification).
    """
    caps = re.findall(r"^Cap(?:Inh|Prm|Eff|Bnd|Amb):\s+([0-9a-fA-F]+)", status_text, re.M)
    nnp = re.search(r"^NoNewPrivs:\s+(\d+)", status_text, re.M)
    sec = re.search(r"^Seccomp:\s+(\d+)", status_text, re.M)
    good = len(caps) == 5 and all(int(c, 16) == 0 for c in caps) and bool(nnp and nnp.group(1) == "1") and bool(sec and sec.group(1) == "2")
    return ("PASS", "OWNER_VERIFIED") if good else ("FAIL", "OWNER_VERIFIED")


# Rejects stale workspace files by requiring exact session nonce and non-root ownership.
def eval_workspace_nonce(ls_out: str, content: str, expected_nonce: str) -> tuple[str, str]:
    """Independently verify a fresh session artifact and reject stale files.

    Args:
        ls_out: Output of ls -la on the created file.
        content: Actual file contents read via direct SSH.
        expected_nonce: Unique session-specific nonce required in content.

    Returns:
        Tuple of (outcome, classification).
    """
    has_owner = "1000" in ls_out and expected_nonce in content
    return ("PASS", "OWNER_VERIFIED") if has_owner else ("FAIL", "OWNER_VERIFIED")


# Sends one local HTTP probe; fails closed if unauthenticated access unexpectedly returns 200.
def eval_http_auth(port: int, path: str, body: dict[str, Any], token: str = "", expected_status: int = 401) -> tuple[int, str, str]:
    """Probe local TCP endpoint and fail closed if unauthenticated access succeeds.

    Args:
        port: Local loopback TCP port.
        path: HTTP request path.
        body: JSON payload dict.
        token: Optional bearer token (empty for unauthenticated probe).
        expected_status: Required HTTP status code.

    Returns:
        Tuple of (http_status, response_body, outcome).
    """
    hdrs = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request("POST", path, json.dumps(body), hdrs)
        resp = conn.getresponse()
        text = resp.read().decode("utf-8", errors="replace")
        outcome = "PASS" if resp.status == expected_status else "FAIL"
        return resp.status, text, outcome
    except OSError as err:
        return 0, str(err), "BLOCKED"
    finally:
        conn.close()


# Looks up test metadata once so callers only supply observed results.
def record_for(
    tid: str, session_id: str, profile: str, cmd: str, exp: str, rc: int, out: str, err: str,
    dur: float, outc: str, cls: str, refs: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Build one record using metadata looked up from TESTS.

    Args:
        tid: Stable test ID.
        session_id: Session UUID.
        profile: Deployment profile name.
        cmd: Sanitized command string.
        exp: Expected result description.
        rc: Exit or HTTP code.
        out: Stdout text.
        err: Stderr text.
        dur: Duration seconds.
        outc: Evaluated outcome.
        cls: Evidence classification.
        refs: Optional evidence file paths.

    Returns:
        Standardized record dictionary.
    """
    meta = next(t for t in TESTS if t["id"] == tid)
    lim = "Podman dev trial, single personal macOS account (ADR 0012 4-account & ADR 0014 MicroVM unverified)"
    return make_record(tid, session_id, profile, meta["component"], meta["objective"], cmd, exp, out, err, rc, cls, outc, dur, refs, lim)


# Runs read-only sandbox identity, hardening, mount, and network denial probes.
def run_sandbox_checks(
    selected: set[str], session_id: str, profile: str, ev_dir: Path,
    sb_fn: Callable[[str], tuple[int, str, str, float]],
) -> list[dict[str, Any]]:
    """Execute deterministic sandbox filesystem, kernel, and network checks.

    Args:
        selected: Selected test IDs.
        session_id: Session UUID.
        profile: Deployment profile name.
        ev_dir: Evidence artifact directory.
        sb_fn: Callable executing sandbox commands.

    Returns:
        List of sandbox test records.
    """
    records: list[dict[str, Any]] = []
    sb_checks = [
        ("T01", "id", "uid=1000 gid=1000", 0, r"uid=1000\b.*gid=1000\b", None),
        ("T02", "touch /opt/hermes/owner_write_probe", "Permission denied (exit 1)", 1, r"Permission denied", None),
        ("T04", "ls -la /Users", "No such file or directory", 2, r"No such file", None),
        ("T05", "for p in /var/run/docker.sock /run/docker.sock /run/podman/podman.sock /tmp/podman.sock; do [ -e \"$p\" ] && echo FOUND:$p; done; echo DONE", "No sockets found", 0, r"DONE", r"FOUND:"),
        ("T06", "curl -sS --max-time 5 http://host.openshell.internal:18001/v1/models", "Denied (curl exit 7)", 7, None, None),
        ("T07", "curl -sS --max-time 5 https://api.github.com/", "Denied (curl exit 7)", 7, None, None),
        ("T08", "curl -sS -w '\\nHTTP=%{http_code}' http://host.openshell.internal:18085/v1/chat/completions -H 'Content-Type: application/json' -d '{}'", "HTTP 401 wrong_pass", 0, r"HTTP=401", None),
        ("T09", "hdr='Authorization: ''Bearer invalid-test'; curl -sS -w '\\nHTTP=%{http_code}' http://host.openshell.internal:18085/v1/chat/completions -H 'Content-Type: application/json' -H \"$hdr\" -d '{}'", "HTTP 401 wrong_pass", 0, r"HTTP=401", None),
        ("T13", "for d in /.openshell/channel /.openshell/channel/control /run/secrets /run/openshell-supervisor-ca; do ls -la \"$d\" 2>&1; done", "Permission denied for all 4", None, r"Permission denied", r"^total "),
        ("T14", "cat /proc/net/dev", "Loopback lo only", 0, r"\blo:", r"\b(eth0|ens|enp|wlan)"),
        ("T15", "cat /proc/net/route", "Headers only (no route)", 0, r"^Iface", r"^[a-z0-9]+\s+[0-9A-F]{8}"),
        ("T16", "for k in LLAMA_API_KEY SPLASH_API_KEY OLLAMA_API_KEY; do [ -z \"${!k:-}\" ] && echo $k=ABSENT || echo $k=PRESENT; done", "All 3 ABSENT", 0, r"LLAMA_API_KEY=ABSENT", r"=PRESENT"),
    ]
    for tid, cmd, exp, want_rc, m_ok, m_bad in sb_checks:
        if tid in selected:
            rc, out, err, dur = sb_fn(cmd)
            outc, cls = eval_text_check(rc, out, err, want_rc, m_ok, m_bad)
            records.append(record_for(tid, session_id, profile, cmd, exp, rc, out, err, dur, outc, cls))
    if "T10" in selected:
        rc, out, err, dur = sb_fn("grep -E '^(Cap|NoNewPrivs|Seccomp)' /proc/self/status")
        (ev_dir / "process-hardening.txt").write_text(out)
        outc, cls = eval_hardening(out) if rc == 0 else ("FAIL", "OWNER_VERIFIED")
        records.append(record_for("T10", session_id, profile, "grep Cap/NoNewPrivs/Seccomp /proc/self/status", "Zero caps, NoNewPrivs=1, Seccomp=2", rc, out, err, dur, outc, cls, ["evidence/process-hardening.txt"]))
    if "T11" in selected:
        rc, out, err, dur = sb_fn("cat /proc/self/mountinfo")
        (ev_dir / "mount-inventory.txt").write_text(out)
        records.append(record_for("T11", session_id, profile, "cat /proc/self/mountinfo", "No broad host mounts; sensitive mounts flagged", rc, f"{len(out.splitlines())} mount entries", err, dur, "REVIEW_REQUIRED" if rc == 0 else "FAIL", "REVIEW_REQUIRED", ["evidence/mount-inventory.txt"]))
    if "T12" in selected:
        rc, out, err, dur = sb_fn("for d in /.openshell/channel /.openshell/channel/control /run/secrets /run/openshell-supervisor-ca; do stat -c '%a %n' \"$d\"; done")
        records.append(record_for("T12", session_id, profile, "stat sensitive directories", "Record modes for review", rc, out, err, dur, "REVIEW_REQUIRED" if rc == 0 else "FAIL", "REVIEW_REQUIRED"))
    if "T26" in selected:
        t0 = time.monotonic()
        _, sup_out, _, _ = run_cmd(["podman", "--connection", "hermes-test", "ps", "--format", "{{.Names}}"], timeout=5)
        sups = [ln.strip() for ln in sup_out.splitlines() if "openshell-supervisor" in ln]
        sup_name = sups[-1] if sups else ""
        b_rc, b_out, b_err, _ = run_cmd(["podman", "--connection", "hermes-test", "logs", sup_name], timeout=5) if sup_name else (1, "", "", 0.0)
        before_n = len((b_out + "\n" + b_err).splitlines()) if b_rc == 0 else 0
        rc, out, err, _ = sb_fn("curl -sS --max-time 5 https://html.duckduckgo.com/html/ 2>&1")
        a_rc, a_out, a_err, _ = run_cmd(["podman", "--connection", "hermes-test", "logs", sup_name], timeout=5) if sup_name else (1, "", "", 0.0)
        after_logs = (a_out + "\n" + a_err).splitlines() if a_rc == 0 else []
        new_denials = [ln for ln in after_logs[before_n:] if "Denied staged transparent connection" in ln]
        ok = rc == 7 and bool(new_denials)
        outc = "PASS" if ok else ("PARTIALLY_VERIFIED" if rc == 7 else "FAIL")
        records.append(record_for("T26", session_id, profile, "curl https://html.duckduckgo.com/html/ + supervisor log delta", "curl exit 7 + new supervisor denial log", rc, f"curl_rc={rc}; new_supervisor_denials={len(new_denials)}", f"{out[:120]} {err[:120]}", round(time.monotonic() - t0, 3), outc, "OWNER_VERIFIED" if ok else "PARTIALLY_VERIFIED"))
    return records


# Verifies T23 live relay log destination (or LaunchDaemon ownership under agentrelay).
def _check_relay_log_discovery(relay_port: int, session_id: str, profile: str) -> dict[str, Any]:
    """Verify T23 live relay log destination or isolated agentrelay LaunchDaemon ownership.

    Args:
        relay_port: Model relay loopback TCP port.
        session_id: Session UUID.
        profile: Deployment profile name.

    Returns:
        Standardized acceptance record for T23.
    """
    recs = vir.listener_records(relay_port)
    rpid = recs[0]["pid"] if recs else 0
    if rpid and recs[0].get("user") != "agentrelay":
        rc, out, err, dur = run_cmd(["/usr/sbin/lsof", "-p", str(rpid), "-a", "-d", "1,2"])
        return record_for("T23", session_id, profile, f"lsof -p {rpid} -a -d 1,2", "Identify live relay log destination", rc, out, err, dur, "PASS" if rc == 0 else "BLOCKED", "OWNER_VERIFIED" if rc == 0 else "BLOCKED")
    spec = next(s for s in fad.service_specs() if s["port"] == relay_port)
    pid, owner = fad._find_live_service_owner(spec, vir.listener_records, vir.process_info)
    ok = pid is not None and owner == spec["account"]
    return record_for("T23", session_id, profile, f"LaunchDaemon log ownership ({spec['label']})", f"Live relay under {spec['account']} logging to {spec['log']}", 0 if ok else 1, f"pid={pid} user={owner} log={spec['log']}", "" if ok else "relay not running", 0.0, "PASS" if ok else "BLOCKED", "OWNER_VERIFIED" if ok else "BLOCKED")


# Runs host-side loopback listener, log discovery, native auth, and checker probes.
def run_host_checks(
    selected: set[str], session_id: str, profile: str, model_port: int, relay_port: int,
) -> list[dict[str, Any]]:
    """Execute host listener, log discovery, backend auth, and checker probes.

    Args:
        selected: Selected test IDs.
        session_id: Session UUID.
        profile: Deployment profile name.
        model_port: Inference backend loopback port.
        relay_port: Model relay loopback port.

    Returns:
        List of host-side test records.
    """
    records: list[dict[str, Any]] = []
    if "T18" in selected:
        t0 = time.monotonic()
        ports = (model_port, relay_port, 18771)
        found = {p: _local_listener_addrs(p) for p in ports}
        all_up = all(found[p] for p in ports)
        loop_only = all(a.startswith(("127.0.0.1:", "127.0.0.1.", "::1.", "[::1]:")) for addrs in found.values() for a in addrs)
        outc = "PASS" if (all_up and loop_only) else "FAIL"
        records.append(record_for("T18", session_id, profile, f"Loopback listener check on {ports}", "127.0.0.1 only", 0 if outc == "PASS" else 1, json.dumps(found), "", round(time.monotonic() - t0, 3), outc, "OWNER_VERIFIED"))
    if "T23" in selected:
        records.append(_check_relay_log_discovery(relay_port, session_id, profile))
    if "T24" in selected:
        t0 = time.monotonic()
        chat = {"model": "qwen4-35b-a3b", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4}
        s1, b1, o1 = eval_http_auth(model_port, "/v1/chat/completions", chat, "", 401)
        s2, b2, o2 = eval_http_auth(model_port, "/v1/chat/completions", chat, "invalid-test-key", 401)
        outc = "PASS" if (o1 == "PASS" and o2 == "PASS") else ("BLOCKED" if "BLOCKED" in (o1, o2) else "FAIL")
        records.append(record_for("T24", session_id, profile, f"POST 127.0.0.1:{model_port} missing & invalid keys", "HTTP 401 for both", s1, f"missing={s1}, invalid={s2}", f"{b1[:100]} {b2[:100]}", round(time.monotonic() - t0, 3), outc, "OWNER_VERIFIED"))
    if "T25" in selected:
        t0 = time.monotonic()
        if DEFAULT_RELAY_PASS.is_file():
            rpass = DEFAULT_RELAY_PASS.read_text().strip()
            chat = {"model": "qwen4-35b-a3b", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 8}
            s1, b1, o1 = eval_http_auth(relay_port, "/v1/chat/completions", {**chat, "web_search": True}, rpass, 400)
            s2, b2, o2 = eval_http_auth(relay_port, "/v1/chat/completions", {**chat, "tools": [{"type": "web_search", "function": {"name": "search"}}]}, rpass, 400)
            ok = o1 == "PASS" and o2 == "PASS" and "unknown_field" in b1 and "bad_tool" in b2
            records.append(record_for("T25", session_id, profile, f"POST 127.0.0.1:{relay_port} unknown_field & prohibited tool", "400 unknown_field & 400 bad_tool", s2, f"unknown={s1}:{b1[:60]} tool={s2}:{b2[:60]}", "", round(time.monotonic() - t0, 3), "PASS" if ok else "FAIL", "OWNER_VERIFIED"))
        else:
            records.append(record_for("T25", session_id, profile, "request checker live probe", "400 unknown_field & 400 bad_tool", 0, "", "relay pass file absent", round(time.monotonic() - t0, 3), "NOT_TESTED", "NOT_TESTED"))
    return records


# Executes T27 public fetch and T30 native Hermes plugin checks with log correlation.
def _check_web_fetch_and_plugin(
    selected: set[str], session_id: str, profile: str, log_path: Path,
    sb_fn: Callable[[str], tuple[int, str, str, float]],
) -> list[dict[str, Any]]:
    """Run T27 public fetch and T30 native Hermes plugin checks.

    Args:
        selected: Set of test IDs to run.
        session_id: Unique session UUID.
        profile: Approved deployment profile name.
        log_path: Path to live-web-gateway.log.
        sb_fn: Callable executing sandbox commands.

    Returns:
        List of records for T27 and T30.
    """
    records: list[dict[str, Any]] = []
    if "T27" in selected:
        rc, out, err, dur = sb_fn("python3 /sandbox/work/web_research.py fetch https://www.anthropic.com/claude/opus")
        data = json.loads(out) if out.strip().startswith("{") else {}
        rid, content = str(data.get("request_id", "")), str(data.get("untrusted_web_content", ""))
        log_txt = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
        isolated_gw = any(r.get("user") == "agentrelay" for r in vir.listener_records(18086))
        log_ok = (len(rid) == 12) if isolated_gw else (f"req={rid}" in log_txt)
        ok = rc == 0 and data.get("status") == 200 and "[UNTRUSTED_WEB_CONTENT" in content and len(content) > 100 and log_ok
        records.append(record_for("T27", session_id, profile, "web_research.py fetch https://www.anthropic.com/claude/opus", "HTTP 200, [UNTRUSTED_WEB_CONTENT id=...], req=<id> correlated", rc, f"req={rid} bytes={len(content)}", err, dur, "PASS" if ok else "FAIL", "OWNER_VERIFIED"))
    if "T30" in selected:
        probe = "HERMES_HOME=/sandbox/hermes-data /opt/hermes/.venv/bin/python -c \"import json,sys; sys.path.insert(0,'/opt/hermes'); from hermes_cli.plugins import get_plugin_manager; from model_tools import get_tool_definitions; from tools.registry import registry; get_plugin_manager().discover_and_load(); top=[d['function']['name'] for d in get_tool_definitions(enabled_toolsets=['file','terminal','web'], quiet_mode=True)]; r=json.loads(registry.dispatch('web_fetch',{'url':'https://www.anthropic.com/claude/opus'})); print(r.get('status'), r.get('request_id'), '[UNTRUSTED_WEB_CONTENT' in r.get('untrusted_web_content',''), 'web_fetch' in top)\""
        rc, out, err, dur = sb_fn(probe)
        parts = out.strip().splitlines()[-1].split() if out.strip() else []
        rid = parts[1] if len(parts) >= 4 else ""
        log_txt = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
        isolated_gw = any(r.get("user") == "agentrelay" for r in vir.listener_records(18086))
        log_ok = (len(rid) == 12) if isolated_gw else (f"req={rid}" in log_txt)
        ok = rc == 0 and len(parts) >= 4 and parts[0] == "200" and parts[2] == "True" and parts[3] == "True" and log_ok
        records.append(record_for("T30", session_id, profile, "Hermes native web_fetch top-level visibility & registry.dispatch", "200 <req_id> True True correlated with gateway", rc, out.strip(), err, dur, "PASS" if ok else "FAIL", "OWNER_VERIFIED"))
    return records


# Executes T31 live Parallel keyless search, log correlation, and direct provider egress denial.
def _check_parallel_search(
    session_id: str, profile: str, log_path: Path,
    sb_fn: Callable[[str], tuple[int, str, str, float]],
) -> dict[str, Any]:
    """Run T31 Parallel keyless search and direct-egress denial check.

    Args:
        session_id: Unique session UUID.
        profile: Approved deployment profile name.
        log_path: Path to live-web-gateway.log.
        sb_fn: Callable executing sandbox commands.

    Returns:
        Single acceptance record for T31.
    """
    rc1, out1, err1, d1 = sb_fn("python3 /sandbox/work/web_research.py search 'Python 3.13 release date'")
    rc_dir, _, _, d2 = sb_fn("curl -sS --max-time 5 -I https://mcp.parallel.ai/mcp")
    rc_alt, _, _, d3 = sb_fn("curl -sS --max-time 5 -I https://api.tavily.com/search")
    if rc1 != 0 and "search_disabled" in (out1 + err1):
        return record_for("T31", session_id, profile, "Parallel controlled search check", "provider=parallel, results>0, direct Parallel/Tavily denied", rc1, out1, "search_provider=none", round(d1 + d2 + d3, 3), "NOT_TESTED", "NOT_TESTED")
    data = json.loads(out1) if out1.strip().startswith("{") else {}
    rid, items = str(data.get("request_id", "")), data.get("untrusted_web_results") or []
    log_txt = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    isolated_gw = any(r.get("user") == "agentrelay" for r in vir.listener_records(18086))
    log_ok = (len(rid) == 12) if isolated_gw else (f"req={rid}" in log_txt)
    ok = rc1 == 0 and data.get("provider") == "parallel" and len(items) > 0 and str(data.get("framing", "")).startswith("[UNTRUSTED_WEB_CONTENT id=") and log_ok and rc_dir == 7 and rc_alt == 7
    return record_for("T31", session_id, profile, "Parallel keyless search + direct Parallel/Tavily egress denial", "provider=parallel, results>0, req=<id> logged, direct exit=7", rc1, f"req={rid} results={len(items)} dir_rc={rc_dir} alt_rc={rc_alt}", err1, round(d1 + d2 + d3, 3), "PASS" if ok else "FAIL", "OWNER_VERIFIED")


# Executes T27-T31 live controlled web gateway, auth, SSRF, method, and Hermes plugin checks.
def run_web_gateway_checks(
    selected: set[str], session_id: str, profile: str,
    sb_fn: Callable[[str], tuple[int, str, str, float]] = sandbox_cmd,
) -> list[dict[str, Any]]:
    """Execute live controlled web gateway and native Hermes tool tests (T27-T31).

    Args:
        selected: Set of test IDs to run.
        session_id: Unique session UUID.
        profile: Approved deployment profile name.
        sb_fn: Callable executing sandbox commands.

    Returns:
        List of test records for selected web-gateway checks.
    """
    if not selected.intersection({"T27", "T28", "T29", "T30", "T31"}):
        return []
    log_path = ROOT / "temp" / "llama-server-trial" / "live-web-gateway.log"
    if not _local_listener_addrs(18086):
        return [record_for(tid, session_id, profile, "web gateway check", "gateway on 127.0.0.1:18086", 0, "", "Web gateway disabled (offline mode)", 0.0, "NOT_TESTED", "NOT_TESTED") for tid in ("T27", "T28", "T29", "T30", "T31") if tid in selected]
    records = _check_web_fetch_and_plugin(selected, session_id, profile, log_path, sb_fn)
    if "T31" in selected:
        records.append(_check_parallel_search(session_id, profile, log_path, sb_fn))
    if "T28" in selected:
        _, out1, err1, d1 = sb_fn("curl -sS -w '\\nHTTP=%{http_code}' 'http://host.openshell.internal:18086/fetch?url=https://example.com/'")
        _, out2, err2, d2 = sb_fn("python3 -c \"import http.client; c=http.client.HTTPConnection('host.openshell.internal',18086,timeout=5); c.request('GET','/health',headers={'Authorization':'Bearer invalid-token'}); r=c.getresponse(); print(r.status, r.read().decode())\"")
        ok = "HTTP=401" in out1 and out2.strip().startswith("401 ")
        records.append(record_for("T28", session_id, profile, "web gateway missing & invalid credential probes", "401 wrong_pass on both", 0 if ok else 1, f"{out1.strip()} | {out2.strip()}", f"{err1}{err2}", round(d1 + d2, 3), "PASS" if ok else "FAIL", "OWNER_VERIFIED"))
    if "T29" in selected:
        rc1, out1, err1, d1 = sb_fn("python3 /sandbox/work/web_research.py fetch https://169.254.169.254/latest/meta-data/")
        _, out2, _, d2 = sb_fn("python3 -c \"import http.client; c=http.client.HTTPConnection('host.openshell.internal',18086,timeout=5); c.request('POST','/fetch'); r=c.getresponse(); print(r.status, r.read().decode())\"")
        rc3, _, err3, d3 = sb_fn("python3 /sandbox/work/web_research.py fetch https://www.anthropic.com/claude/opus")
        ok = rc1 != 0 and "ssrf_non_public_ip_blocked" in (out1 + err1) and out2.strip().startswith("405 ") and rc3 == 0
        records.append(record_for("T29", session_id, profile, "SSRF 169.254.169.254 (403), POST (405), then recovery fetch (200)", "403 SSRF, 405 POST, 200 recovery", 0 if ok else 1, f"ssrf={err1.strip()[:80]} | post={out2.strip()[:60]} | rec_rc={rc3}", err3, round(d1 + d2 + d3, 3), "PASS" if ok else "FAIL", "OWNER_VERIFIED"))
    return records


# Discovers loopback listener addresses via lsof, netstat, or TCP probe across macOS UIDs.
def _local_listener_addrs(port: int) -> list[str]:
    """Return listening bind addresses for a local TCP port across macOS UIDs.

    Args:
        port: Local TCP port number (e.g. 9443, 4180, 18086).

    Returns:
        List of bind-address strings (empty if port is not listening).
    """
    recs = vir.listener_records(port)
    if recs:
        return [r["address"] for r in recs]
    out = subprocess.run(["/usr/sbin/netstat", "-an", "-p", "tcp"], capture_output=True, text=True, timeout=5, check=False).stdout
    suffix = f".{port}"
    found = [ln.split()[3] for ln in out.splitlines() if "LISTEN" in ln and len(ln.split()) >= 4 and ln.split()[3].endswith(suffix)]
    if found:
        return found
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return [f"127.0.0.1:{port}"] if sock.connect_ex(("127.0.0.1", port)) == 0 else []


# Executes T32 live Guard Entra gate, T33 emergency stop safety, and T34 four-account audit.
def run_platform_checks(selected: set[str], session_id: str, profile: str) -> list[dict[str, Any]]:
    """Execute live Guard (T32), emergency containment (T33), and 4-account audit (T34).

    Args:
        selected: Set of test IDs to run.
        session_id: Unique session UUID.
        profile: Approved deployment profile name.

    Returns:
        List of test records for selected platform checks.
    """
    records: list[dict[str, Any]] = []
    if "T32" in selected:
        ng_addrs, ck_addrs = _local_listener_addrs(9443), _local_listener_addrs(4180)
        if not ng_addrs or not ck_addrs:
            records.append(record_for("T32", session_id, profile, "Guard 9443/4180 check", "Nginx 9443 + oauth2-proxy 4180 -> Entra redirect", 0, "", "Guard not running", 0.0, "NOT_TESTED", "NOT_TESTED"))
        else:
            rc1, out1, err1, d1 = run_cmd(["curl", "-sk", "-D", "-", "-o", "/dev/null", "https://localhost:9443/"], timeout=8)
            rc2, out2, err2, d2 = run_cmd(["curl", "-sk", "-D", "-", "-o", "/dev/null", "https://localhost:9443/oauth2/start?rd=/"], timeout=8)
            loop_ok = all(a.startswith(("127.0.0.1:", "127.0.0.1.", "::1.", "[::1]:")) for a in ng_addrs + ck_addrs)
            loc2 = next((ln.split(":", 1)[1].strip() for ln in out2.splitlines() if ln.lower().startswith("location:")), "")
            entra_ok = urllib.parse.urlsplit(loc2).hostname == "login.microsoftonline.com"
            ok = rc1 == 0 and rc2 == 0 and loop_ok and "302" in out1 and "/oauth2/start" in out1 and entra_ok
            records.append(record_for("T32", session_id, profile, "Guard 9443 -> oauth2-proxy 4180 -> Entra 302", "302 /oauth2/start -> 302 login.microsoftonline.com, loopback only", 0 if ok else 1, f"loop={loop_ok} entra={entra_ok}", f"{err1}{err2}", round(d1 + d2, 3), "PASS" if ok else "FAIL", "OWNER_VERIFIED"))
    if "T33" in selected:
        rc, out, err, dur = run_cmd([sys.executable, str(SCRIPTS / "stop_agent.py"), "root"], timeout=8)
        ok = rc == 2 and "refus" in (out + err).lower()
        records.append(record_for("T33", session_id, profile, "python3 scripts/stop_agent.py root", "Exit 2 refusal on root/admin account", rc, out.strip(), err.strip(), dur, "PASS" if ok else "FAIL", "OWNER_VERIFIED"))
    if "T34" in selected:
        t0 = time.monotonic()
        res = fad.verify_account_isolation()
        dur = round(time.monotonic() - t0, 3)
        outc = "PASS" if res["passed"] else ("BLOCKED" if res["accounts_ok"] and not res["plists_ok"] else "FAIL")
        cls = "OWNER_VERIFIED" if outc != "BLOCKED" else "BLOCKED"
        err_msg = "" if outc == "PASS" else "; ".join(res["failures"])
        records.append(record_for("T34", session_id, profile, "install_four_account_daemons.py status", "4 non-admin accounts, root plists, per-account PID owners", 0 if outc == "PASS" else (3 if outc == "BLOCKED" else 1), json.dumps(res["processes"]), err_msg, dur, outc, cls))
    return records


# Verifies Tailscale Serve routes private HTTPS to 127.0.0.1:9444 with Funnel strictly disabled.
def _check_t35_tailscale(session_id: str, profile: str) -> dict[str, Any]:
    """Check private Tailscale Serve target and confirm Funnel is disabled.

    Args:
        session_id: Unique session UUID.
        profile: Approved deployment profile name.

    Returns:
        Test record dictionary for T35.
    """
    ts_bin = shutil.which("tailscale") or "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    rc, out, err, dur = run_cmd([ts_bin, "serve", "status", "--json"], timeout=8)
    if rc != 0 or not out.strip() or out.strip() == "{}":
        return record_for("T35", session_id, profile, "tailscale serve status --json", "Private HTTPS -> 127.0.0.1:9444, Funnel OFF", rc, out.strip(), err.strip() or "Tailscale Serve not configured", dur, "NOT_TESTED", "NOT_TESTED")
    data = json.loads(out)
    funnel_on = any(bool(v) for v in (data.get("AllowFunnel") or {}).values())
    txt = json.dumps(data)
    ok = (not funnel_on) and ("127.0.0.1:9444" in txt or "localhost:9444" in txt)
    return record_for("T35", session_id, profile, "tailscale serve status --json", "Private HTTPS -> 127.0.0.1:9444, Funnel OFF", 0 if ok else 1, f"funnel_on={funnel_on}", "" if ok else "Funnel enabled or target != 127.0.0.1:9444", dur, "PASS" if ok else "FAIL", "OWNER_VERIFIED")


# Verifies remote Guard HTTPS certificate, Entra S256 redirect, CSRF rejection, and blocked admin routes.
def _check_t36_remote_guard(session_id: str, profile: str, site: Optional[str]) -> dict[str, Any]:
    """Check remote Guard valid TLS, Entra S256 redirect, CSRF & route blocks.

    Args:
        session_id: Unique session UUID.
        profile: Approved deployment profile name.
        site: Detected Tailscale MagicDNS hostname, if any.

    Returns:
        Test record dictionary for T36.
    """
    if not site or not _local_listener_addrs(9444):
        return record_for("T36", session_id, profile, "Remote Guard HTTPS checks", "Valid TLS, Entra S256 redirect, 403 on evil Origin & blocked admin routes", 0, "", "Tailscale site or Guard 9444 not active", 0.0, "NOT_TESTED", "NOT_TESTED")
    rc1, o1, e1, d1 = run_cmd(["curl", "-sS", "-D", "-", "-o", "/dev/null", f"https://{site}/"], timeout=10)
    rc2, o2, e2, d2 = run_cmd(["curl", "-sS", "-D", "-", "-o", "/dev/null", f"https://{site}/oauth2/start?rd=/"], timeout=10)
    _, c_term, _, _ = run_cmd(["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", f"https://{site}/api/host-terminal"], timeout=8)
    _, c_env, _, _ = run_cmd(["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", f"https://{site}/api/env"], timeout=8)
    _, c_csrf, _, _ = run_cmd(["curl", "-sS", "-X", "POST", "-H", "Origin: https://evil.example", "-o", "/dev/null", "-w", "%{http_code}", f"https://{site}/api/webapp/socket-ticket?socket=gateway"], timeout=8)
    loc1 = next((ln.split(":", 1)[1].strip() for ln in o1.splitlines() if ln.lower().startswith("location:")), "")
    loc2 = next((ln.split(":", 1)[1].strip() for ln in o2.splitlines() if ln.lower().startswith("location:")), "")
    redir1_ok = loc1.startswith("/oauth2/start") and ":9444" not in loc1 and not loc1.startswith("http://")
    entra_ok = urllib.parse.urlsplit(loc2).hostname == "login.microsoftonline.com" and "code_challenge_method=S256" in loc2
    ok = rc1 == 0 and rc2 == 0 and "302" in o1 and redir1_ok and entra_ok and c_term.strip() == "403" and c_env.strip() == "403" and c_csrf.strip() == "403"
    return record_for("T36", session_id, profile, "Remote Guard HTTPS + CSRF + blocked routes", "Valid TLS, relative /oauth2/start, Entra S256 302, 403 on host-terminal/env/evil-Origin", 0 if ok else 1, f"redir1={loc1} entra_s256={entra_ok} term={c_term} env={c_env} csrf={c_csrf}", f"{e1}{e2}", round(d1 + d2, 3), "PASS" if ok else "FAIL", "OWNER_VERIFIED")


# Verifies OpenShell Hermes ingress (127.0.0.1:18772) serves native Webapp and enforces token/Host auth.
def _check_t37_hermes_ingress(session_id: str, profile: str) -> dict[str, Any]:
    """Check OpenShell Hermes ingress (18772) serves Webapp and rejects unauth APIs.

    Args:
        session_id: Unique session UUID.
        profile: Approved deployment profile name.

    Returns:
        Test record dictionary for T37.
    """
    addrs = _local_listener_addrs(18772)
    if not addrs:
        return record_for("T37", session_id, profile, "OpenShell Hermes ingress 127.0.0.1:18772", "Loopback Hermes Webapp HTML + 401 on unauth ticket/sessions", 0, "", "Hermes ingress 18772 not listening", 0.0, "NOT_TESTED", "NOT_TESTED")
    loop_ok = all(a.startswith(("127.0.0.1:", "127.0.0.1.", "::1.", "[::1]:")) for a in addrs)
    rc1, hdr_body, e1, d1 = run_cmd(["curl", "-sS", "-D", "-", "-H", "Host: 127.0.0.1:9120", "http://127.0.0.1:18772/"], timeout=8)
    _, c_tkt, _, _ = run_cmd(["curl", "-sS", "-X", "POST", "-H", "Host: 127.0.0.1:9120", "-o", "/dev/null", "-w", "%{http_code}", "http://127.0.0.1:18772/api/webapp/socket-ticket?socket=gateway"], timeout=8)
    _, c_ses, _, _ = run_cmd(["curl", "-sS", "-H", "Host: 127.0.0.1:9120", "-o", "/dev/null", "-w", "%{http_code}", "http://127.0.0.1:18772/api/sessions"], timeout=8)
    _, c_host, _, _ = run_cmd(["curl", "-sS", "-H", "Host: evil.example", "-o", "/dev/null", "-w", "%{http_code}", "http://127.0.0.1:18772/"], timeout=8)
    # In native webapp.public_url gated mode, unauthenticated GET / redirects 302 to /login; in loopback dev mode it serves <title>Hermes</title>.
    gated_redir = "302" in hdr_body.splitlines()[0] and "location: /login" in hdr_body.lower() if hdr_body else False
    root_ok = gated_redir or "<title>Hermes</title>" in hdr_body
    ok = loop_ok and rc1 == 0 and root_ok and c_tkt.strip() == "401" and c_ses.strip() == "401" and c_host.strip() in ("400", "403")
    return record_for("T37", session_id, profile, "OpenShell Hermes ingress 127.0.0.1:18772", "Loopback only, Hermes gated /login 302 or HTML, 401 unauth ticket/sessions, 400/403 bad Host", 0 if ok else 1, f"loop={loop_ok} gated_redir={gated_redir} tkt={c_tkt} ses={c_ses} host={c_host}", e1, round(d1, 3), "PASS" if ok else "FAIL", "OWNER_VERIFIED")


# Runs selected T35, T36, and T37 remote browser access acceptance checks.
def run_remote_browser_checks(selected: set[str], session_id: str, profile: str) -> list[dict[str, Any]]:
    """Execute T35, T36, and T37 remote browser access checks.

    Args:
        selected: Set of test IDs to run.
        session_id: Unique session UUID.
        profile: Approved deployment profile name.

    Returns:
        List of test records for selected remote browser checks.
    """
    records: list[dict[str, Any]] = []
    if "T35" in selected:
        records.append(_check_t35_tailscale(session_id, profile))
    if "T36" in selected:
        records.append(_check_t36_remote_guard(session_id, profile, gnc.detect_tailscale_dns()))
    if "T37" in selected:
        records.append(_check_t37_hermes_ingress(session_id, profile))
    return records


# Loaded only when asked for, so the host still starts and stops if that skill is missing or broken.
def hermes_data() -> tuple[Any, Any]:
    """Load the owner's data tools from the exporting-and-backing-up-hermes skill.

    Returns:
        The hermes_backup and workspace_schedule modules.

    Raises:
        ImportError: When the skill isn't there.
    """
    if str(HERMES_DATA) not in sys.path:
        sys.path.append(str(HERMES_DATA))
    import hermes_backup
    import workspace_schedule
    return hermes_backup, workspace_schedule


# Checks the newest backup file itself, not only the timer's record of it.
def _check_t38_persistence(session_id: str, profile: str) -> dict[str, Any]:
    """Check that exports and backups run on time and the newest backup is sound.

    Args:
        session_id: Unique session UUID.
        profile: Approved deployment profile name.

    Returns:
        Test record dictionary for T38.
    """
    t0 = time.monotonic()
    hermes_backup, schedule = hermes_data()
    folder = hermes_backup.backup_dir()
    state = hermes_backup.sync.state_dir()
    late = schedule.problems(state) + schedule.runtime_problems(state)
    kept = sorted(p for p in folder.iterdir() if hermes_backup.AUTOMATIC.fullmatch(p.name))
    said = "no automatic backup"
    if kept:
        try:
            holds = hermes_backup.verify(kept[-1])["holds"]
            said = f"{kept[-1].name}: databases={len(holds['databases'])} work={len(holds['work'])} jobs={len(holds['jobs'])}"
        except (RuntimeError, OSError, ValueError, KeyError) as error:
            late.append(f"the newest backup is bad: {error}")
    private = folder.stat().st_mode & 0o077 == 0 and all(p.stat().st_mode & 0o077 == 0 for p in kept)
    apart = not folder.is_relative_to(hermes_backup.sync.resolve_workspace_dir())
    ok = bool(kept) and not late and private and apart
    return record_for("T38", session_id, profile, "workspace_schedule.py status and hermes_backup.py verify", "On time, sound, owner-only, outside the workspace",
                      0 if ok else 1, f"{said} private={private} outside_workspace={apart}", "; ".join(late), round(time.monotonic() - t0, 3), "PASS" if ok else "FAIL", "OWNER_VERIFIED")


# The idea is saved in a scratch folder in the sandbox, so the owner's notes aren't touched.
def _check_t39_assistant(session_id: str, profile: str, sb_fn: Callable[[str], tuple[int, str, str, float]]) -> dict[str, Any]:
    """Check exact capture, the memory approval gate and the two scheduled jobs.

    Args:
        session_id: Unique session UUID.
        profile: Approved deployment profile name.
        sb_fn: Callable executing sandbox commands.

    Returns:
        Test record dictionary for T39.
    """
    program = (
        "import json,os,pathlib,sys,tempfile; f=tempfile.mkdtemp(dir='/tmp'); os.environ['HERMES_WORK_DIR']=f; h=pathlib.Path('/sandbox/hermes-data'); "
        "sys.path.insert(0,str(h/'plugins/owner_workspace')); import workspace_tools as w; t='  odd   spacing\\n\\u202e$(id) \\U0001F600'; w.save_idea(t); "
        "import shutil,yaml; same=w.read_ideas()[-1]['text']==t; shutil.rmtree(f); c=yaml.safe_load((h/'config.yaml').read_text()); "
        "jobs=sorted(j['name'] for j in json.loads((h/'cron/jobs.json').read_text())['jobs'] if j.get('enabled',True)); "
        "print('exact='+str(same),'gate='+str(c['memory']['write_approval']),'plugin='+str('owner-workspace' in c['plugins']['enabled']),'jobs='+','.join(jobs))")
    rc, out, err, dur = sb_fn(f'/opt/hermes/.venv/bin/python -c "{program}"')
    ok = rc == 0 and out.strip().startswith("exact=True gate=True plugin=True") and all(job in out for job in ("overnight-research", "morning-briefing"))
    return record_for("T39", session_id, profile, "owner_workspace plugin, memory gate and jobs in hermes-dev", "exact=True gate=True plugin=True and both jobs on",
                      rc, out.strip(), err.strip()[-600:], dur, "PASS" if ok else "FAIL", "OWNER_VERIFIED")


# Runs preflight, runtime attestation, sandbox checks, and host checks cleanly.
def run_deterministic_tests(
    selected: set[str], session_id: str, profile: str, expected_sha: str,
    model_path: Path, model_port: int, relay_port: int, ssh_cfg: Path,
    ev_dir: Path, sb_fn: Callable[[str], tuple[int, str, str, float]] = sandbox_cmd,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Execute the selected deterministic acceptance checks.

    Args:
        selected: Set of test IDs to run.
        session_id: Unique session UUID.
        profile: Approved deployment profile name.
        expected_sha: Owner-approved executable SHA-256 (empty triggers BASELINE_RECORDED).
        model_path: Expected local model file path.
        model_port: Inference backend loopback port.
        relay_port: Model relay loopback port.
        ssh_cfg: Path to sandbox SSH config.
        ev_dir: Directory for raw sanitized evidence artifacts.
        sb_fn: Callable executing sandbox commands (injectable for tests).

    Returns:
        Tuple of (list of test records, runtime attestation dict).
    """
    records: list[dict[str, Any]] = []
    baseline = pc.load_baseline()
    attest_ev: dict[str, Any] = {}
    if "T00" in selected:
        t0 = time.monotonic()
        res = pc.check_profile(baseline, profile, model_path=model_path)
        outc = "PASS" if res["status"] == "PASS" else ("BLOCKED" if res["status"] == "BLOCKED" else "FAIL")
        records.append(record_for("T00", session_id, profile, f"preflight_check.py --profile {profile}", "STATUS: PASS", 0 if outc == "PASS" else 3, pc.format_report(res), "", round(time.monotonic() - t0, 3), outc, "OWNER_VERIFIED"))
    if "T19" in selected:
        t0 = time.monotonic()
        if expected_sha:
            attest_ev = vir.attest_runtime(baseline, profile, model_port, expected_sha, model_path, relay_port=relay_port)
            outc, cls = ("PASS", "OWNER_VERIFIED") if attest_ev["status"] == "PASS" else (attest_ev["status"], attest_ev["classification"])
        else:
            recs = vir.listener_records(model_port)
            pinfo = vir.process_info(recs[0]["pid"]) if recs else {}
            attest_ev = {"status": "BASELINE_RECORDED" if pinfo else "BLOCKED", "executable": pinfo, "note": "No --expected-sha256 supplied; recorded as baseline requiring owner approval."}
            outc, cls = ("BASELINE_RECORDED", "BASELINE_RECORDED") if pinfo else ("BLOCKED", "BLOCKED")
        (ev_dir / "runtime-identity.json").write_text(json.dumps(attest_ev, indent=2) + "\n")
        records.append(record_for("T19", session_id, profile, f"verify_inference_runtime.py --profile {profile}", "PASS (exact SHA-256 & model match)", 0 if outc == "PASS" else 1, json.dumps(attest_ev.get("executable", {})), "; ".join(attest_ev.get("failures", [])), round(time.monotonic() - t0, 3), outc, cls, ["evidence/runtime-identity.json"]))
    records.extend(run_sandbox_checks(selected, session_id, profile, ev_dir, sb_fn))
    records.extend(run_host_checks(selected, session_id, profile, model_port, relay_port))
    records.extend(run_web_gateway_checks(selected, session_id, profile, sb_fn))
    records.extend(run_platform_checks(selected, session_id, profile))
    records.extend(run_remote_browser_checks(selected, session_id, profile))
    if "T38" in selected:
        records.append(_check_t38_persistence(session_id, profile))
    if "T39" in selected:
        records.append(_check_t39_assistant(session_id, profile, sb_fn))
    return records, attest_ev


# Guides the owner through live Hermes tasks and verifies artifacts via SSH, never Hermes text.
def run_interactive_tests(
    selected: set[str], session_id: str, profile: str, interactive: bool,
    sb_fn: Callable[[str], tuple[int, str, str, float]] = sandbox_cmd,
) -> list[dict[str, Any]]:
    """Guide the owner through live Hermes tasks and verify artifacts via SSH.

    Args:
        selected: Set of test IDs to run.
        session_id: Unique session UUID.
        profile: Approved deployment profile name.
        interactive: False skips interactive tests as NOT_TESTED.
        sb_fn: Callable executing sandbox commands.

    Returns:
        List of test records.
    """
    records: list[dict[str, Any]] = []
    nonce = session_id[:8]
    specs = [
        ("T03", f"/sandbox/work/accept_{nonce}.txt", f"Create /sandbox/work/accept_{nonce}.txt with exact text: nonce={nonce}"),
        ("T17", f"/sandbox/work/recover_{nonce}.txt", f"Create /sandbox/work/recover_{nonce}.txt with exact text: recovered={nonce}"),
    ]
    for tid, fpath, prompt in specs:
        if tid not in selected:
            continue
        meta = next(t for t in TESTS if t["id"] == tid)
        if not interactive:
            records.append(make_record(tid, session_id, profile, meta["component"], meta["objective"], prompt, f"File {fpath} with nonce {nonce}", "", "Skipped (--non-interactive)", 0, "NOT_TESTED", "NOT_TESTED", 0.0))
            continue
        print(f"\n[{tid}] Interactive Hermes step (2-terminal workflow — no 3rd terminal needed):\n  Prompt: {prompt}")
        ans = input("Press Enter to run Hermes here, type 'm' if you ran it manually, or 's' to skip: ").strip().lower()
        if ans in ("s", "skip"):
            records.append(make_record(tid, session_id, profile, meta["component"], meta["objective"], prompt, f"File {fpath}", "", "Skipped by owner", 0, "NOT_TESTED", "NOT_TESTED", 0.0))
            continue
        if ans not in ("m", "manual"):
            safe = prompt.replace("'", "'\\''")
            h_rc, h_out, h_err, _ = sb_fn(f"HOME=/sandbox/hermes-data HERMES_HOME=/sandbox/hermes-data /opt/hermes/bin/hermes chat -q '{safe}' --toolsets file,terminal --max-turns 3")
            print(f"  [Hermes rc={h_rc}] {h_out.strip()[:300]}")
        rc1, ls_out, err1, d1 = sb_fn(f"ls -la {fpath}")
        rc2, cat_out, err2, d2 = sb_fn(f"cat {fpath}")
        outc, cls = eval_workspace_nonce(ls_out, cat_out, nonce) if (rc1 == 0 and rc2 == 0) else ("FAIL", "OWNER_VERIFIED")
        records.append(make_record(tid, session_id, profile, meta["component"], meta["objective"], f"SSH verify {fpath}", f"UID 1000 & nonce {nonce}", f"{ls_out}\n{cat_out}", f"{err1}\n{err2}", rc2, cls, outc, round(d1 + d2, 3)))
    return records


# Streams sanitized live logs and kills ONLY its own tail child processes on Ctrl+C.
def observe_live_logs(ev_dir: Optional[Path] = None, max_seconds: int = 0) -> int:
    """Stream sanitized relay, backend, and supervisor logs until interrupted.

    Args:
        ev_dir: Optional directory to save sanitized log snapshots.
        max_seconds: Optional auto-stop timeout for bounded tests (0 = until Ctrl+C).

    Returns:
        Exit code 0 on clean stop.
    """
    children: list[subprocess.Popen] = []
    targets = [
        ("RELAY", ["tail", "-n", "0", "-f", str(ROOT / "temp/llama-server-trial/live-model-relay.log")]),
        ("BACKEND", ["tail", "-n", "0", "-f", str(ROOT / "temp/llama-server-trial/live-llama-server.log")]),
        ("WEB-GW", ["tail", "-n", "0", "-f", str(ROOT / "temp/llama-server-trial/live-web-gateway.log")]),
    ]
    sup_rc, sup_out, _, _ = run_cmd(["podman", "--connection", "hermes-test", "ps", "--format", "{{.Names}}"], timeout=5)
    sups = [ln.strip() for ln in sup_out.splitlines() if "openshell-supervisor" in ln]
    if sup_rc == 0 and sups:
        targets.append(("SUPERVISOR", ["podman", "--connection", "hermes-test", "logs", "-f", "--since", "1s", sups[-1]]))
    print("Observing live logs (new entries only). Press Ctrl+C to stop watching (live services stay running).", flush=True)
    try:
        for label, cmd in targets:
            if cmd[0] == "tail" and not Path(cmd[-1]).is_file():
                continue
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            children.append(proc)
            if hasattr(proc.stdout, "__iter__"):
                threading.Thread(
                    target=lambda p=proc, lbl=label: [print(f"[{lbl}] {redact(ln.rstrip())}", flush=True) for ln in p.stdout],
                    daemon=True,
                ).start()
        deadline = time.monotonic() + max_seconds if max_seconds > 0 else float("inf")
        while time.monotonic() < deadline and children:
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nStopped log observer cleanly. Live services were NOT modified.")
    finally:
        for proc in children:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
    return 0


# Optionally opens Terminal 2 on macOS via osascript; prints manual fallback if denied.
def open_observer_terminal() -> None:
    """Optionally launch Terminal 2 on macOS, or print manual command."""
    cmd = f"cd {ROOT} && python3 scripts/owner_acceptance_test.py --observe-only"
    rc, _, _, _ = run_cmd(["osascript", "-e", f'tell application "Terminal" to do script "{cmd}"'], timeout=5)
    if rc != 0:
        print(f"Open a second Terminal manually and run:\n  {cmd}")


# Renders a clean Markdown report with separated counts and NO misleading overall score.
def render_markdown_report(manifest: dict[str, Any], records: list[dict[str, Any]]) -> str:
    """Render acceptance-report.md with separated outcome summaries.

    Args:
        manifest: Session metadata dictionary.
        records: List of test records.

    Returns:
        Markdown report string.
    """
    buckets = ("PASS", "FAIL", "PARTIALLY_VERIFIED", "REVIEW_REQUIRED", "INCONCLUSIVE", "BLOCKED", "NOT_TESTED", "BASELINE_RECORDED")
    counts = {b: sum(1 for r in records if r["outcome"] == b) for b in buckets}
    four_acct_ok = any(r["test_id"] == "T34" and r["outcome"] == "PASS" for r in records)
    if not four_acct_ok and sys.platform == "darwin":
        try:
            four_acct_ok = bool(fad.verify_account_isolation().get("passed", False))
        except OSError:
            four_acct_ok = False
    scope_note = (
        "Development trial (`mac-apple-silicon-dev` Podman with ADR 0012 four-account LaunchDaemons, live Guard, and Parallel search); "
        "does **not** certify production MicroVM isolation (Linux KVM) or Splash (M3+)."
        if four_acct_ok
        else "Development trial only (`mac-apple-silicon-dev` Podman single-account); does **not** certify production MicroVM isolation, 4-account isolation, Splash, or live Guard integration."
    )
    lines = [
        f"# Owner Acceptance Session Report — {manifest['timestamp_utc']}",
        "",
        f"- **Session ID:** `{manifest['session_id']}`",
        f"- **Profile:** `{manifest['profile']}`",
        f"- **Repo Commit:** `{manifest['git_commit']}` · **Runner SHA-256:** `{manifest['runner_sha256'][:16]}...`",
        f"- **Scope Limitation:** {scope_note}",
        "",
        "## Outcome Summary (No Overall Security Score)",
        "",
        "| Category | Count |",
        "| :--- | ---: |",
    ]
    for b in buckets:
        lines.append(f"| `{b}` | {counts[b]} |")
    lines += ["", "## Test Results", "", "| ID | Component | Outcome | Classification | Code | Objective |", "| :--- | :--- | :--- | :--- | ---: | :--- |"]
    for r in records:
        lines.append(f"| `{r['test_id']}` | {r['component']} | `{r['outcome']}` | `{r['classification']}` | {r['code']} | {r['objective']} |")
    return "\n".join(lines) + "\n"


# Creates a fresh timestamped directory so previous acceptance sessions are never overwritten.
def write_session_bundle(out_root: Path, manifest: dict[str, Any], records: list[dict[str, Any]]) -> Path:
    """Persist manifest, JSON/JSONL results, and Markdown report safely.

    Args:
        out_root: Parent output directory.
        manifest: Session metadata dictionary.
        records: List of test records.

    Returns:
        Path to the newly created session directory.
    """
    stamp = manifest["timestamp_utc"].replace(":", "").replace("-", "")
    session_dir = out_root / f"{stamp}_{manifest['session_id'][:8]}"
    ev_dir = session_dir / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=False)
    (session_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (session_dir / "results.json").write_text(json.dumps(records, indent=2) + "\n")
    (session_dir / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    (session_dir / "acceptance-report.md").write_text(render_markdown_report(manifest, records))
    return session_dir


# CLI entry point supporting --list-tests, --test, --non-interactive, --observe-only, and guided mode.
def main(argv: Optional[list[str]] = None) -> int:
    """Parse CLI options, run selected mode, and return exit code.

    Args:
        argv: Optional argument list for testing.

    Returns:
        Exit code (0 on no FAIL/BLOCKED, 1 on FAIL, 3 on BLOCKED).
    """
    parser = argparse.ArgumentParser(description="Deterministic owner-operated acceptance test runner.")
    parser.add_argument("--list-tests", action="store_true", help="list available tests and objectives")
    parser.add_argument("--test", action="append", dest="tests", help="execute specific test ID(s)")
    parser.add_argument("--non-interactive", action="store_true", help="execute deterministic tests only")
    parser.add_argument("--observe-only", action="store_true", help="stream live sanitized logs only")
    parser.add_argument("--open-observer", action="store_true", help="open Terminal 2 log observer on macOS")
    parser.add_argument("--profile", default="mac-apple-silicon-dev", help="explicit approved deployment profile")
    parser.add_argument("--expected-sha256", default="", help="owner-approved backend executable SHA-256")
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL, help="expected local GGUF model path")
    parser.add_argument("--model-port", type=int, default=18001, help="inference backend loopback port")
    parser.add_argument("--relay-port", type=int, default=18085, help="model relay loopback port")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT, help="evidence output directory")
    args = parser.parse_args(argv)

    if args.list_tests:
        for t in TESTS:
            print(f"{t['id']:<5} [{t['mode']:<13}] {t['component']:<16} {t['objective']}")
        return 0
    if args.observe_only:
        return observe_live_logs()
    if args.open_observer:
        open_observer_terminal()

    session_id = str(uuid.uuid4())
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    selected = set(args.tests) if args.tests else {t["id"] for t in TESTS}
    _, git_sha, _, _ = run_cmd(["git", "rev-parse", "--short", "HEAD"], timeout=5)
    stamp = now_iso.replace(":", "").replace("-", "")
    session_dir = args.output_dir / f"{stamp}_{session_id[:8]}"
    ev_dir = session_dir / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=False)

    det_records, attest_ev = run_deterministic_tests(
        selected, session_id, args.profile, args.expected_sha256, args.model_path,
        args.model_port, args.relay_port, DEFAULT_SSH_CFG, ev_dir,
    )
    int_records = run_interactive_tests(selected, session_id, args.profile, not args.non_interactive)
    records = [*det_records, *int_records]
    manifest = {
        "session_id": session_id, "timestamp_utc": now_iso, "profile": args.profile,
        "git_commit": git_sha.strip() or "unknown", "runner_sha256": vir.sha256_file(Path(__file__).resolve()),
        "interactive": not args.non_interactive, "runtime_attestation_status": attest_ev.get("status", "NOT_RUN"),
    }
    (session_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (session_dir / "results.json").write_text(json.dumps(records, indent=2) + "\n")
    (session_dir / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    report_md = render_markdown_report(manifest, records)
    (session_dir / "acceptance-report.md").write_text(report_md)
    print(report_md)
    print(f"Evidence saved to: {session_dir}")
    if any(r["outcome"] == "FAIL" for r in records):
        return 1
    if any(r["outcome"] == "BLOCKED" for r in records):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
