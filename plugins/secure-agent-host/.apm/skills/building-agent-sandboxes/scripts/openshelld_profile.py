#!/usr/bin/env python3
"""Generate and validate schema v2 openshelld configs and build provenance.

Purpose:
    Keeps deployment logic shared across the Apple Silicon Podman integration trial
    profile (Option B, decision 0014) and the Linux KVM MicroVM production profile
    (Option A). Validates effective config settings before launch so unsafe defaults
    fail closed. Never modifies system security settings or creates accounts.

Usage Examples:
    python3 plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py render --profile podman-trial --output gateway.toml
    python3 plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py render --profile linux-vm --output gateway.toml
    python3 plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py check --config gateway.toml
    python3 plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py verify-provenance --manifest provenance.json --binary openshelld

Key Input Dependencies:
    - Python standard library only: argparse, hashlib, json, pathlib, sys, tomllib
    - For check: an existing schema v2 TOML file
    - For verify-provenance: a JSON provenance manifest and the compiled openshelld binary

Key Functions:
    sha256_file() - Compute the SHA-256 hex digest of a file.
    is_loopback_bind() - Return True only when a bind address targets localhost loopback.
    render_config() - Build a strict schema v2 TOML config for the selected profile.
    _check_gateway_section() - Validate the [openshell.gateway] section rules.
    _check_driver_sections() - Validate driver sub-tables for unsafe mounts, audit mode, or TLS bypass.
    check_config() - Validate an effective schema v2 TOML config and return problem messages.
    verify_provenance() - Verify required fields and binary SHA-256 in a provenance manifest.
    write_provenance() - Record source revisions, lock digests, toolchain, and binary hash.
    main() - Parse CLI arguments and dispatch render, check, or verify-provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tomllib
from pathlib import Path
from typing import Any

PROFILES = ("podman-trial", "linux-vm")
DEFAULT_BIND = "127.0.0.1:17670"
REQUIRED_PROVENANCE_KEYS = (
    "profile",
    "desktop_repo",
    "desktop_rev",
    "openshell_repo",
    "openshell_rev",
    "cargo_lock_sha256",
    "flake_lock_sha256",
    "rustc_version",
    "build_command",
    "binary_sha256",
    "microvm_equivalent",
)


def sha256_file(path: Path) -> str:
    """Compute the SHA-256 hex digest of a file.

    Args:
        path: File to hash.

    Returns:
        Lowercase 64-character SHA-256 hex digest.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


# Reject wildcard binds such as 0.0.0.0 or [::] so the gateway never listens on the LAN.
def is_loopback_bind(address: str) -> bool:
    """Return True only when a bind address targets localhost loopback.

    Args:
        address: Host:port string from gateway configuration.

    Returns:
        True for 127.0.0.1:<port> or [::1]:<port> with a valid integer port.
    """
    if address.startswith("127.0.0.1:"):
        port_text = address.removeprefix("127.0.0.1:")
    elif address.startswith("[::1]:"):
        port_text = address.removeprefix("[::1]:")
    else:
        return False
    return port_text.isdigit() and 1 <= int(port_text) <= 65535


# Shared strict schema v2 template verified against upstream openshelld config preflight.
def render_config(profile: str, bind_address: str = DEFAULT_BIND,
                  allow_driver_config: bool = False,
                  socket_path: str | None = None,
                  sandbox_pids_limit: int = 256,
                  vcpus: int = 2, mem_mib: int = 4096, overlay_disk_mib: int = 8192) -> str:
    """Build a strict schema v2 TOML config for the selected profile.

    Args:
        profile: Either "podman-trial" (Option B) or "linux-vm" (Option A).
        bind_address: Loopback host:port address for openshelld.
        allow_driver_config: Opt-in flag for caller driver config; defaults to False.
        socket_path: Optional Podman API Unix socket path for podman-trial.
        sandbox_pids_limit: Maximum PIDs per sandbox container in podman-trial.
        vcpus: CPU limit for the linux-vm profile.
        mem_mib: Memory limit in MiB for the linux-vm profile.
        overlay_disk_mib: Overlay disk limit in MiB for the linux-vm profile.

    Returns:
        TOML text accepted by upstream openshelld schema v2 preflight.
    """
    if profile not in PROFILES:
        raise ValueError(f"Unsupported profile: {profile}")
    if not is_loopback_bind(bind_address):
        raise ValueError(f"Refusing non-loopback bind address: {bind_address}")
    driver = "podman" if profile == "podman-trial" else "vm"
    allow_text = "true" if allow_driver_config else "false"
    lines = [
        "[openshell]",
        "version = 2",
        "",
        "[openshell.gateway]",
        f'bind_address = "{bind_address}"',
        f'compute_driver = "{driver}"',
        "",
    ]
    if profile == "podman-trial":
        lines += [
            "[openshell.drivers.podman]",
            f"allow_driver_config = {allow_text}",
            "enable_bind_mounts = false",
            f"sandbox_pids_limit = {sandbox_pids_limit}",
        ]
        if socket_path:
            lines.append(f'socket_path = "{socket_path}"')
    else:
        lines += [
            "[openshell.drivers.vm]",
            f"vcpus = {vcpus}",
            f"mem_mib = {mem_mib}",
            f"overlay_disk_mib = {overlay_disk_mib}",
            f"allow_driver_config = {allow_text}",
        ]
    return "\n".join(lines) + "\n"


# Enforce loopback bind, explicit driver, and reject unknown/insecure opt-outs.
def _check_gateway_section(gateway: dict[str, Any], allow_driver_config: bool) -> list[str]:
    """Validate the [openshell.gateway] section rules.

    Args:
        gateway: Parsed [openshell.gateway] mapping.
        allow_driver_config: True only when caller driver config is explicitly approved.

    Returns:
        List of validation problem messages.
    """
    problems: list[str] = []
    bind_address = gateway.get("bind_address", "")
    if not isinstance(bind_address, str) or not is_loopback_bind(bind_address):
        problems.append("bind_address must target loopback (127.0.0.1 or [::1])")
    if gateway.get("compute_driver") not in ("podman", "vm"):
        problems.append("compute_driver must be explicitly set to 'podman' or 'vm'")
    if gateway.get("disable_tls") is True:
        problems.append("disable_tls must not be true")
    if gateway.get("auto_approve") is True:
        problems.append("auto_approve must not be true")
    if gateway.get("telemetry_enabled") is True:
        problems.append("telemetry_enabled must not be true")
    if not allow_driver_config and gateway.get("allow_driver_config") is True:
        problems.append("allow_driver_config must remain false unless explicitly approved")
    return problems


# Reject bind mounts, audit-mode policy, TLS bypass, and unapproved caller driver config.
def _check_driver_sections(openshell: dict[str, Any], allow_driver_config: bool) -> list[str]:
    """Validate driver sub-tables for unsafe mounts, audit mode, or TLS bypass.

    Args:
        openshell: Parsed [openshell] mapping.
        allow_driver_config: True only when caller driver config is explicitly approved.

    Returns:
        List of validation problem messages.
    """
    problems: list[str] = []
    drivers = openshell.get("drivers", {})
    if not isinstance(drivers, dict):
        return ["openshell.drivers must be a table"]
    for name, table in drivers.items():
        if not isinstance(table, dict):
            problems.append(f"openshell.drivers.{name} must be a table")
            continue
        if not allow_driver_config and table.get("allow_driver_config") is True:
            problems.append(f"drivers.{name}.allow_driver_config must be false unless approved")
        if table.get("enable_bind_mounts") is True or table.get("host_mounts") or table.get("bind_mounts"):
            problems.append(f"drivers.{name} must not enable or define host/bind mounts")
        if table.get("policy_mode") == "audit":
            problems.append(f"drivers.{name}.policy_mode must not be 'audit'")
        if table.get("tls") == "skip":
            problems.append(f"drivers.{name}.tls must not be 'skip'")
    return problems


# Fails closed if the config cannot be parsed or violates any required invariant.
def check_config(config_path: Path, allow_driver_config: bool = False) -> list[str]:
    """Validate an effective schema v2 TOML config and return problem messages.

    Args:
        config_path: Path to the TOML config file.
        allow_driver_config: Set True only when caller driver config is explicitly approved.

    Returns:
        List of problem strings; empty when every check passes.
    """
    try:
        parsed = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        return [f"Could not read config: {error}"]
    openshell = parsed.get("openshell")
    if not isinstance(openshell, dict):
        return ["Missing [openshell] table"]
    problems: list[str] = []
    if openshell.get("version") != 2:
        problems.append("openshell.version must be 2")
    gateway = openshell.get("gateway")
    if not isinstance(gateway, dict):
        problems.append("Missing [openshell.gateway] table")
    else:
        problems.extend(_check_gateway_section(gateway, allow_driver_config))
    problems.extend(_check_driver_sections(openshell, allow_driver_config))
    return problems


# Never trust a binary whose hash differs from the recorded build manifest.
def verify_provenance(manifest_path: Path, binary_path: Path) -> list[str]:
    """Verify required fields and binary SHA-256 in a provenance manifest.

    Args:
        manifest_path: Path to provenance JSON file.
        binary_path: Path to compiled openshelld binary.

    Returns:
        List of problem strings; empty when provenance matches.
    """
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return [f"Could not read provenance manifest: {error}"]
    if not isinstance(data, dict):
        return ["Provenance manifest must be a JSON object"]
    problems = [f"Missing provenance key: {key}" for key in REQUIRED_PROVENANCE_KEYS if key not in data]
    if data.get("profile") == "podman-trial" and data.get("microvm_equivalent") is not False:
        problems.append("podman-trial provenance must mark microvm_equivalent as false")
    if not binary_path.is_file():
        problems.append(f"Binary not found: {binary_path}")
        return problems
    actual = sha256_file(binary_path)
    expected = data.get("binary_sha256")
    if actual != expected:
        problems.append(f"Binary SHA-256 mismatch: expected {expected}, got {actual}")
    return problems


def write_provenance(output_path: Path, manifest: dict[str, Any]) -> None:
    """Write a formatted JSON provenance manifest.

    Args:
        output_path: Destination JSON file path.
        manifest: Provenance mapping containing all required keys.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


# CLI entry point keeping render, check, and verify-provenance deterministic and side-effect free.
def main(argv: list[str] | None = None) -> int:
    """Parse CLI arguments and dispatch render, check, or verify-provenance.

    Args:
        argv: Optional argument list for testing.

    Returns:
        0 on success, 1 when validation fails.
    """
    parser = argparse.ArgumentParser(description="Render and validate openshelld schema v2 profiles.")
    sub = parser.add_subparsers(dest="command", required=True)
    render_p = sub.add_parser("render", help="Render a schema v2 TOML config.")
    render_p.add_argument("--profile", choices=PROFILES, required=True)
    render_p.add_argument("--output", type=Path, required=True)
    render_p.add_argument("--bind", default=DEFAULT_BIND)
    render_p.add_argument("--socket-path", default=None)
    render_p.add_argument("--allow-driver-config", action="store_true")
    check_p = sub.add_parser("check", help="Validate an effective schema v2 TOML config.")
    check_p.add_argument("--config", type=Path, required=True)
    check_p.add_argument("--allow-driver-config", action="store_true")
    verify_p = sub.add_parser("verify-provenance", help="Verify openshelld binary against provenance JSON.")
    verify_p.add_argument("--manifest", type=Path, required=True)
    verify_p.add_argument("--binary", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "render":
        text = render_config(args.profile, args.bind, args.allow_driver_config, socket_path=args.socket_path)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        return 0
    if args.command == "check":
        problems = check_config(args.config, args.allow_driver_config)
    else:
        problems = verify_provenance(args.manifest, args.binary)
    for item in problems:
        print(f"FAIL: {item}", file=sys.stderr)
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
