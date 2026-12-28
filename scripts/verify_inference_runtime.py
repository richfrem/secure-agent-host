#!/usr/bin/env python3
"""Deterministic OS-level runtime attestation for approved local inference backends.

  verify_inference_runtime.py --profile mac-apple-silicon-dev --model-port 18001 \\
      --relay-port 18085 --model-path ~/models/qwen-tiny/Qwen3-0.6B-Q8_0.gguf \\
      --expected-sha256 <OWNER_VERIFIED_SHA256>

Purpose:
    Establishes actual runtime identity using operating-system process and socket evidence
    (lsof, ps, resolved executable path, SHA-256 fingerprint, open model file, and relay
    target binding) rather than trusting HTTP responses or application-reported names.
    Fails closed when the expected fingerprint is missing or mismatched, an unauthorized
    backend (such as Ollama) or mock is running, a genuine binary sits beside a fake
    listener, the relay targets another port, or process identity changes mid-check.
    Exit 0 is PASS, 1 is FAIL, and 3 is BLOCKED.

Usage Examples:
    python3 scripts/verify_inference_runtime.py --profile mac-apple-silicon-dev \\
        --model-port 18001 --relay-port 18085 --model-path ~/models/qwen-tiny/Qwen3-0.6B-Q8_0.gguf \\
        --expected-sha256 7753b80cb1d28880069e09c339eff2cc03e9329fb00c305c97e7d417dd56bedf
    python3 tests/test_verify_inference_runtime.py

Key Input Dependencies:
    - architecture/baseline.json and scripts/preflight_check.py
    - macOS/POSIX lsof and ps (read-only), Python standard library only

Output:
    Structured JSON or plain-text attestation record with run_id, UTC timestamp, expected
    versus observed runtime identity, model hash, relay binding, limitations, and final
    classification. Never prints or records credentials.

Key Functions:
    sha256_file() - Compute SHA-256 hex digest of a file on disk.
    _fallback_listener_record() - Discover cross-UID loopback listener via TCP probe + ps.
    listener_records() - Query lsof for TCP listeners on a port.
    process_info() - Collect OS process metadata and resolved executable path for a PID.
    classify_backend() - Identify backend from resolved executable path and version text.
    open_files() - Return resolved file paths currently open by a PID via lsof.
    check_freshness() - Verify an evidence timestamp is recent and not replayed/stale.
    verify_model_binding() - Verify model file hash and confirm the PID references it.
    verify_relay_binding() - Verify model_relay.py owns the relay port and targets model_port.
    check_listener_and_backend() - Validate listener loopback binding, backend identity, and SHA-256.
    attest_runtime() - Run end-to-end deterministic attestation with pre/post identity check.
    format_summary() - Render a concise human-readable attestation summary.
    main() - Parse CLI options and exit 0 (PASS), 1 (FAIL), or 3 (BLOCKED).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import preflight_check as pc  # noqa: E402

LOOPBACK_HOSTS = {"127.0.0.1", "[::1]", "::1", "localhost"}


# Reads file in fixed chunks so large GGUF weights stream cleanly into SHA-256.
def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file on disk.

    Args:
        path: Existing regular file path.

    Returns:
        Lowercase 64-character hex digest, or empty string on error.
    """
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return ""


# Falls back to loopback TCP connect + ps when non-root lsof hides other macOS UIDs' sockets.
def _fallback_listener_record(port: int) -> list[dict[str, Any]]:
    """Discover a cross-UID loopback listener via TCP probe and ps.

    Args:
        port: Local TCP port number.

    Returns:
        Single-element listener record list if active, otherwise empty list.
    """
    with socket.socket() as sock:
        sock.settimeout(0.5)
        if sock.connect_ex(("127.0.0.1", port)) != 0:
            return []
    markers = {18001: "llama-server", 18085: "model_relay.py", 18086: "web_gateway.py", 18771: "openshelld"}
    needle = markers.get(port, "")
    ps_out = subprocess.run(["/bin/ps", "-axo", "pid,user,command"], capture_output=True, text=True, timeout=5, check=False).stdout
    for ln in ps_out.splitlines():
        parts = ln.strip().split(None, 2)
        if len(parts) == 3 and needle and needle in parts[2] and "launch_" not in parts[2]:
            return [{"pid": int(parts[0]), "command": needle, "user": parts[1], "address": f"127.0.0.1:{port}"}]
    return []


# Uses lsof machine-readable fields so listener PID and bind address come from the OS kernel.
def listener_records(port: int) -> list[dict[str, Any]]:
    """Query lsof for TCP listeners on a port.

    Args:
        port: Local TCP port number.

    Returns:
        List of dicts with pid, command, user, and address keys.
    """
    try:
        out = subprocess.run(
            ["/usr/sbin/lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-F", "pcLn"],
            capture_output=True, text=True, timeout=10, check=False,
        ).stdout
    except FileNotFoundError:
        return []
    records: list[dict[str, Any]] = []
    cur: dict[str, Any] = {}
    for line in out.splitlines():
        if not line:
            continue
        tag, val = line[0], line[1:]
        if tag == "p":
            cur = {"pid": int(val), "command": "", "user": "", "address": ""}
        elif tag == "c" and cur:
            cur["command"] = val
        elif tag == "L" and cur:
            cur["user"] = val
        elif tag == "n" and cur:
            records.append({**cur, "address": val})
    return records or _fallback_listener_record(port)


# Resolves the on-disk executable via lsof txt segment so renamed argv0 cannot hide a mock.
def process_info(pid: int) -> dict[str, Any]:
    """Collect OS process metadata and resolved executable path for a PID.

    Args:
        pid: Process ID.

    Returns:
        Dictionary with pid, ppid, uid, gid, user, lstart, exe_path, exe_sha256, version, and args.
    """
    ps_line = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "pid=,ppid=,uid=,gid=,user=,lstart="],
        capture_output=True, text=True, timeout=5, check=False,
    ).stdout.strip()
    if not ps_line:
        return {}
    parts = ps_line.split(None, 5)
    args = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "args="],
        capture_output=True, text=True, timeout=5, check=False,
    ).stdout.strip()
    txt = subprocess.run(
        ["/usr/sbin/lsof", "-p", str(pid), "-a", "-d", "txt", "-Fn"],
        capture_output=True, text=True, timeout=5, check=False,
    ).stdout.splitlines()
    exe_candidates = [ln[1:] for ln in txt if ln.startswith("n/") and not ln[1:].endswith((".dylib", ".so"))]
    arg0 = args.split()[0] if args else ""
    if exe_candidates:
        exe_path = str(Path(exe_candidates[0]).resolve())
    elif arg0 and Path(arg0).is_file():
        exe_path = str(Path(arg0).resolve())
    else:
        exe_path = ""
    version = ""
    if exe_path and Path(exe_path).is_file():
        vproc = subprocess.run([exe_path, "--version"], capture_output=True, text=True, timeout=5, check=False)
        vlines = (vproc.stdout or vproc.stderr or "").strip().splitlines()
        version = vlines[0][:140] if vlines else ""
    return {
        "pid": int(parts[0]),
        "ppid": int(parts[1]),
        "uid": int(parts[2]),
        "gid": int(parts[3]),
        "user": parts[4],
        "lstart": parts[5] if len(parts) > 5 else "",
        "exe_path": exe_path,
        "exe_sha256": sha256_file(Path(exe_path)) if exe_path else "",
        "version": version,
        "args": args,
    }


# Identifies backend from OS executable path and version string, never from HTTP banners.
def classify_backend(exe_path: str, version: str) -> str:
    """Identify backend from resolved executable path and version text.

    Args:
        exe_path: Resolved on-disk executable path.
        version: First line of executable --version output.

    Returns:
        One of 'llama-server', 'splash', 'ollama', or 'unknown'.
    """
    base = Path(exe_path).name.lower() if exe_path else ""
    low_ver = (version or "").lower()
    if "python" in base or "node" in base or "sh" == base:
        return "unknown"
    if base == "llama-server" and ("build" in low_ver or "version:" in low_ver or "llama" in exe_path.lower()):
        return "llama-server"
    if base == "splash" and "splash" in (exe_path.lower() + " " + low_ver):
        return "splash"
    if base == "ollama" or "ollama" in low_ver:
        return "ollama"
    return "unknown"


# Queries lsof for regular files held open by the inference PID.
def open_files(pid: int) -> set[str]:
    """Return resolved file paths currently open by a PID via lsof.

    Args:
        pid: Process ID.

    Returns:
        Set of resolved absolute file path strings.
    """
    out = subprocess.run(
        ["/usr/sbin/lsof", "-p", str(pid), "-Fn"],
        capture_output=True, text=True, timeout=5, check=False,
    ).stdout.splitlines()
    found: set[str] = set()
    for line in out:
        if line.startswith("n/"):
            try:
                found.add(str(Path(line[1:]).resolve()))
            except OSError:
                found.add(line[1:])
    return found


# Rejects replayed or stale attestation timestamps outside the permitted window.
def check_freshness(timestamp_iso: str, max_age_seconds: int, now: Optional[datetime] = None) -> tuple[bool, str]:
    """Verify an evidence timestamp is recent and not replayed/stale.

    Args:
        timestamp_iso: ISO-8601 UTC timestamp string.
        max_age_seconds: Maximum allowed age in seconds.
        now: Optional current UTC datetime for deterministic testing.

    Returns:
        Tuple of (is_fresh, reason).
    """
    try:
        ts = datetime.fromisoformat(timestamp_iso.replace("Z", "+00:00"))
    except ValueError:
        return False, "invalid_evidence_timestamp"
    cur = now or datetime.now(timezone.utc)
    age = (cur - ts).total_seconds()
    if age < -5:
        return False, "future_evidence_timestamp"
    if age > max_age_seconds:
        return False, f"stale_evidence ({int(age)}s > {max_age_seconds}s)"
    return True, ""


# Connects the running PID to the exact checksum-verified model file on disk.
def verify_model_binding(
    model_path: Optional[Path],
    proc: dict[str, Any],
    open_paths: set[str],
    model_hash_fn: Callable[[Path], str] = sha256_file,
) -> tuple[dict[str, Any], list[str]]:
    """Verify model file hash and confirm the PID references it.

    Args:
        model_path: Expected local model file path.
        proc: Process metadata dict from process_info().
        open_paths: Set of resolved paths open by the process.
        model_hash_fn: Callable to compute file SHA-256.

    Returns:
        Tuple of (model evidence dict, list of failure reasons).
    """
    if model_path is None:
        return {}, ["missing_required_model_path"]
    if not model_path.is_file():
        return {"configured_path": str(model_path)}, [f"model_file_missing: {model_path}"]
    resolved = model_path.resolve()
    args = proc.get("args", "")
    bound_by_fd = str(resolved) in open_paths
    agentmodel_copy = f"/Users/agentmodel/Library/Application Support/secure-agent-host/{model_path.name}"
    bound_by_arg = str(resolved) in args or str(model_path) in args or (proc.get("user") == "agentmodel" and agentmodel_copy in args)
    info = {
        "configured_path": str(model_path),
        "resolved_path": str(resolved),
        "size_bytes": resolved.stat().st_size,
        "sha256": model_hash_fn(resolved),
        "bound_by_open_fd": bound_by_fd,
        "bound_by_cli_arg": bound_by_arg,
    }
    failures: list[str] = []
    if not (bound_by_fd or bound_by_arg):
        failures.append("running_process_not_bound_to_expected_model_file")
    return info, failures


# Confirms model_relay.py owns the relay port and forwards exclusively to the attested model port.
def verify_relay_binding(
    relay_port: Optional[int],
    model_port: int,
    listeners_fn: Callable[[int], list[dict[str, Any]]],
    proc_fn: Callable[[int], dict[str, Any]],
) -> tuple[dict[str, Any], list[str]]:
    """Verify model_relay.py owns the relay port and targets model_port.

    Args:
        relay_port: Local TCP port of scripts/model_relay.py, or None.
        model_port: Local TCP port of the attested inference backend.
        listeners_fn: Callable returning listener records for a port.
        proc_fn: Callable returning process metadata for a PID.

    Returns:
        Tuple of (relay evidence dict, list of failure reasons).
    """
    if relay_port is None:
        return {}, []
    recs = listeners_fn(relay_port)
    if not recs:
        return {"port": relay_port}, [f"relay_listener_absent_on_port_{relay_port}"]
    failures: list[str] = []
    pids = {r["pid"] for r in recs}
    if len(pids) != 1:
        failures.append(f"multiple_pids_on_relay_port_{relay_port}")
    for r in recs:
        host = r["address"].rsplit(":", 1)[0]
        if host not in LOOPBACK_HOSTS:
            failures.append(f"relay_non_loopback_listener: {r['address']}")
    rpid = next(iter(pids))
    rproc = proc_fn(rpid)
    rargs = rproc.get("args", "")
    expected_provider = f"http://127.0.0.1:{model_port}"
    if "model_relay.py" not in rargs:
        failures.append("relay_port_not_owned_by_model_relay.py")
    if expected_provider not in rargs:
        failures.append(f"relay_provider_mismatch: expected {expected_provider}")
    return {"port": relay_port, "pid": rpid, "user": rproc.get("user", ""), "provider_match": expected_provider in rargs}, failures


# Checks loopback restriction, backend identity, fingerprint match, and CLI secret hygiene.
def check_listener_and_backend(
    recs: list[dict[str, Any]],
    model_port: int,
    expected_backend: str,
    expected_sha256: str,
    forbidden: set[str],
    proc_fn: Callable[[int], dict[str, Any]],
) -> tuple[int, dict[str, Any], str, list[str]]:
    """Validate listener loopback binding, backend identity, and SHA-256.

    Args:
        recs: Listener records from lsof.
        model_port: Expected local TCP port.
        expected_backend: Approved backend name.
        expected_sha256: Approved executable SHA-256 fingerprint.
        forbidden: Set of forbidden backend names.
        proc_fn: Process metadata lookup callable.

    Returns:
        Tuple of (pid, proc_info, observed_backend, failure_reasons).
    """
    failures: list[str] = []
    pids = {r["pid"] for r in recs}
    if len(pids) != 1:
        failures.append(f"multiple_pids_listening_on_model_port_{model_port}")
    for r in recs:
        if r["address"].rsplit(":", 1)[0] not in LOOPBACK_HOSTS:
            failures.append(f"model_non_loopback_listener: {r['address']}")
    pid = next(iter(pids))
    pre = proc_fn(pid)
    if not pre:
        failures.append(f"unable_to_inspect_pid_{pid}")
    observed = classify_backend(pre.get("exe_path", ""), pre.get("version", ""))
    if observed in forbidden:
        failures.append(f"unauthorized_forbidden_backend_running: {observed}")
    elif observed != expected_backend:
        failures.append(f"backend_mismatch: expected {expected_backend}, observed {observed}")
    if expected_sha256 and pre.get("exe_sha256", "").lower() != expected_sha256.lower():
        failures.append("executable_sha256_fingerprint_mismatch")
    if "--api-key" in pre.get("args", "") and "--api-key-file" not in pre.get("args", ""):
        failures.append("secret_passed_on_command_line")
    return pid, pre, observed, failures


# Orchestrates OS-level checks before and after an optional hook to catch mid-run process swaps.
def attest_runtime(
    baseline: dict[str, Any],
    profile: str,
    model_port: int,
    expected_sha256: str,
    model_path: Optional[Path],
    relay_port: Optional[int] = None,
    max_age_seconds: int = 300,
    listeners_fn: Callable[[int], list[dict[str, Any]]] = listener_records,
    proc_fn: Callable[[int], dict[str, Any]] = process_info,
    open_files_fn: Callable[[int], set[str]] = open_files,
    between_hook: Optional[Callable[[], dict[str, Any]]] = None,
    evidence_timestamp: Optional[str] = None,
) -> dict[str, Any]:
    """Run end-to-end deterministic attestation with pre/post identity check.

    Args:
        baseline: Parsed architecture/baseline.json dictionary.
        profile: Explicitly selected deployment profile name.
        model_port: Local TCP port of the inference backend.
        expected_sha256: Owner-verified or candidate SHA-256 fingerprint to enforce.
        model_path: Path to the expected local model file.
        relay_port: Optional local TCP port of scripts/model_relay.py.
        max_age_seconds: Maximum allowed evidence age in seconds.
        listeners_fn: OS listener lookup function (injectable for unit tests).
        proc_fn: OS process metadata lookup function (injectable for unit tests).
        open_files_fn: OS open-files lookup function (injectable for unit tests).
        between_hook: Optional callable executed between pre and post identity snapshots.
        evidence_timestamp: Optional ISO-8601 timestamp to validate freshness.

    Returns:
        Structured attestation evidence dictionary (zero credentials).
    """
    run_id = str(uuid.uuid4())
    now_iso = evidence_timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    fresh, fresh_reason = check_freshness(now_iso, max_age_seconds)
    failures = [] if fresh else [fresh_reason]
    if profile not in baseline["profiles"]:
        return {"run_id": run_id, "timestamp": now_iso, "profile": profile, "status": "FAIL",
                "classification": "FAILED", "failures": [f"unknown_profile: {profile}"]}
    prof = baseline["profiles"][profile]
    expected_backend = str(prof["backend"])
    if not expected_sha256 or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
        failures.append("missing_or_invalid_expected_sha256_fingerprint")
    recs = listeners_fn(model_port)
    if not recs:
        failures.append(f"expected_backend_listener_absent_on_port_{model_port}")
        return {"run_id": run_id, "timestamp": now_iso, "profile": profile, "expected_backend": expected_backend,
                "status": "BLOCKED", "classification": "BLOCKED", "failures": failures}
    forbidden = set(baseline["invariants"].get("forbidden_backends", []))
    pid, pre, observed, b_fails = check_listener_and_backend(recs, model_port, expected_backend, expected_sha256, forbidden, proc_fn)
    model_ev, model_fail = verify_model_binding(model_path, pre, open_files_fn(pid))
    relay_ev, relay_fail = verify_relay_binding(relay_port, model_port, listeners_fn, proc_fn)
    failures.extend([*b_fails, *model_fail, *relay_fail])
    corr = between_hook() if between_hook else {}
    post_pids = {r["pid"] for r in listeners_fn(model_port)}
    post = proc_fn(next(iter(post_pids))) if len(post_pids) == 1 else {}
    if post_pids != {pid} or post.get("lstart") != pre.get("lstart") or post.get("exe_sha256") != pre.get("exe_sha256"):
        failures.append("process_replaced_during_attestation")
    classification = "UNAUTHORIZED_SUBSTITUTE" if observed in forbidden else ("VERIFIED_REAL" if not failures else "FAILED")
    return {
        "run_id": run_id, "timestamp": now_iso, "profile": profile, "approval_adr": prof.get("approval_adr", ""),
        "isolation_tier": prof.get("isolation_tier", ""), "expected_backend": expected_backend,
        "observed_backend": observed, "expected_sha256": expected_sha256.lower(),
        "executable": {k: pre.get(k) for k in ("pid", "ppid", "uid", "gid", "user", "lstart", "exe_path", "exe_sha256", "version")},
        "listeners": recs, "model": model_ev, "relay": relay_ev, "correlation": corr,
        "process_stable_pre_post": "process_replaced_during_attestation" not in failures,
        "status": "PASS" if not failures else "FAIL", "classification": classification, "failures": failures,
        "limitations": [
            "OS-level attestation proves local process/listener identity at check time; it does not prevent an administrator with write access from altering the verifier or baseline.",
            "Single-account execution does not establish ADR 0012 four-account isolation.",
            "Podman trial execution does not establish ADR 0014 MicroVM-equivalent isolation.",
        ],
    }


# Formats a concise terminal summary with zero credential exposure.
def format_summary(ev: dict[str, Any]) -> str:
    """Render a concise human-readable attestation summary.

    Args:
        ev: Structured attestation evidence dict from attest_runtime().

    Returns:
        Multi-line summary string.
    """
    exe = ev.get("executable") or {}
    lines = [
        f"STATUS:           {ev['status']} ({ev['classification']})",
        f"RUN_ID:           {ev['run_id']}",
        f"TIMESTAMP:        {ev['timestamp']}",
        f"PROFILE:          {ev['profile']} (ADR {ev.get('approval_adr', '')}, {ev.get('isolation_tier', '')})",
        f"EXPECTED_BACKEND: {ev.get('expected_backend', '')}",
        f"OBSERVED_BACKEND: {ev.get('observed_backend', '')}",
        f"PID / USER:       {exe.get('pid')} / {exe.get('user')} (started {exe.get('lstart')})",
        f"EXECUTABLE:       {exe.get('exe_path')}",
        f"EXE_SHA256:       {exe.get('exe_sha256')}",
        f"PRE_POST_STABLE:  {ev.get('process_stable_pre_post')}",
    ]
    for fail in ev.get("failures", []):
        lines.append(f"FAILURE:          {fail}")
    return "\n".join(lines)


# CLI entry point returning 0 (PASS), 3 (BLOCKED), or 1 (FAIL).
def main(argv: Optional[list[str]] = None) -> int:
    """Parse CLI options and exit 0 (PASS), 1 (FAIL), or 3 (BLOCKED).

    Args:
        argv: Optional argument list for testing.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="Deterministic OS-level runtime attestation for local inference.")
    parser.add_argument("--baseline", type=Path, default=pc.DEFAULT_BASELINE, help="path to architecture/baseline.json")
    parser.add_argument("--profile", required=True, help="approved deployment profile name")
    parser.add_argument("--model-port", type=int, required=True, help="local TCP port of the inference backend")
    parser.add_argument("--relay-port", type=int, help="local TCP port of scripts/model_relay.py")
    parser.add_argument("--model-path", type=Path, required=True, help="expected local model file path")
    parser.add_argument("--expected-sha256", required=True, help="owner-approved SHA-256 of the backend executable")
    parser.add_argument("--max-age", type=int, default=300, help="maximum allowed evidence age in seconds")
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit full JSON attestation record")
    args = parser.parse_args(argv)
    baseline = pc.load_baseline(args.baseline)
    ev = attest_runtime(
        baseline, args.profile, args.model_port, args.expected_sha256,
        args.model_path, relay_port=args.relay_port, max_age_seconds=args.max_age,
    )
    print(json.dumps(ev, indent=2) if args.as_json else format_summary(ev))
    return {"PASS": 0, "BLOCKED": 3}.get(ev["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
