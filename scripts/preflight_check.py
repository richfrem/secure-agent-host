#!/usr/bin/env python3
"""Validate host capabilities and active inference profile against architecture/baseline.json.

  preflight_check.py --profile mac-apple-silicon-dev
  preflight_check.py --profile mac-m3plus-splash --json
  preflight_check.py --recommend

Purpose:
    Deterministic control-plane preflight check for local inference profiles (ADR 0015).
    Detects host OS, macOS version, Apple Silicon generation, and installed inference binaries,
    then checks whether the requested profile satisfies architecture/baseline.json.
    Never automatically switches backends or bypasses missing security controls.
    Exit 0 is PASS, 1 is INVALID/FORBIDDEN config, and 3 is BLOCKED.

Usage Examples:
    python3 scripts/preflight_check.py --profile mac-apple-silicon-dev
    python3 scripts/preflight_check.py --profile mac-apple-silicon-dev --model-path ~/models/qwen-tiny/Qwen3-0.6B-Q8_0.gguf
    python3 scripts/preflight_check.py --recommend

Key Input Dependencies:
    - architecture/baseline.json: approved profiles, backends, and non-negotiable invariants
    - sysctl, sw_vers (macOS), shutil.which, and Python standard library only

Output:
    Human-readable report or JSON summary naming the requested profile, configured backend,
    detected host capability, binary path/SHA-256, blockers, and optional recommendation.

Key Functions:
    load_baseline() - Load and structurally validate architecture/baseline.json.
    parse_version() - Parse a dotted version string into an integer tuple.
    detect_host() - Collect host OS, macOS version, and Apple Silicon generation.
    binary_info() - Locate a backend binary and compute its SHA-256 and version line.
    recommend_profile() - Recommend a compatible approved profile without activating it.
    _check_chip() - Check Apple Silicon generation requirement on Darwin hosts.
    _check_macos_version() - Check minimum macOS version requirement on Darwin hosts.
    _check_hardware() - Check OS, Apple Silicon generation, and macOS version requirements.
    check_profile() - Validate a named profile against host capabilities and baseline invariants.
    format_report() - Render a concise plain-text preflight report.
    main() - Parse arguments and exit 0 (PASS), 1 (INVALID), or 3 (BLOCKED).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

DEFAULT_BASELINE = Path(__file__).resolve().parents[1] / "architecture" / "baseline.json"


# Reads the machine-readable baseline without mutating it.
def load_baseline(path: Path = DEFAULT_BASELINE) -> dict[str, Any]:
    """Load and structurally validate architecture/baseline.json.

    Args:
        path: Path to the baseline JSON file.

    Returns:
        Parsed baseline dictionary.

    Raises:
        ValueError: When required top-level keys are missing or invariants are weakened.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("invariants", "backends", "profiles"):
        if key not in data or not isinstance(data[key], dict):
            raise ValueError(f"baseline missing required mapping: {key}")
    inv = data["invariants"]
    if inv.get("allow_automatic_fallback") is not False:
        raise ValueError("baseline invariant violation: allow_automatic_fallback must be false")
    if inv.get("require_authentication") is not True:
        raise ValueError("baseline invariant violation: require_authentication must be true")
    return data


def parse_version(text: str) -> tuple[int, ...]:
    """Parse a dotted numeric version string into an integer tuple.

    Args:
        text: Version string such as '26.4' or '15.3.1'.

    Returns:
        Tuple of integer components, or empty tuple when unparseable.
    """
    parts = re.findall(r"\d+", text)
    return tuple(int(p) for p in parts)


# Host detection only inspects local OS and CPU generation; it never changes configuration.
def detect_host() -> dict[str, Any]:
    """Collect host OS, macOS version, and Apple Silicon generation.

    Returns:
        Dictionary with keys: os, machine, macos_version, apple_silicon_gen.
    """
    sys_os = platform.system()
    info: dict[str, Any] = {
        "os": sys_os,
        "machine": platform.machine(),
        "macos_version": "",
        "apple_silicon_gen": None,
    }
    if sys_os != "Darwin":
        return info
    try:
        brand = subprocess.run(
            ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
            capture_output=True, text=True, timeout=5, check=False,
        ).stdout.strip()
        match = re.search(r"\bM(\d+)\b", brand)
        if match:
            info["apple_silicon_gen"] = int(match.group(1))
    except OSError:
        pass
    try:
        ver = subprocess.run(
            ["/usr/bin/sw_vers", "-productVersion"],
            capture_output=True, text=True, timeout=5, check=False,
        ).stdout.strip()
        info["macos_version"] = ver
    except OSError:
        pass
    return info


# Proves which actual executable is on PATH rather than trusting a name.
def binary_info(binary_name: str) -> dict[str, str]:
    """Locate a backend binary and compute its SHA-256 and version line.

    Args:
        binary_name: Executable name to look up on PATH.

    Returns:
        Dictionary with path, sha256, and version (empty strings when absent).
    """
    found = shutil.which(binary_name)
    if not found:
        return {"path": "", "sha256": "", "version": ""}
    resolved = Path(found).resolve()
    digest = hashlib.sha256()
    try:
        with resolved.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        sha = digest.hexdigest()
    except OSError:
        sha = ""
    version = ""
    try:
        proc = subprocess.run(
            [str(resolved), "--version"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        version = out[0][:120] if out else ""
    except (OSError, subprocess.SubprocessError):
        pass
    return {"path": str(resolved), "sha256": sha, "version": version}


# Recommendations are advisory only; callers must explicitly pass --profile.
def recommend_profile(baseline: dict[str, Any], host: dict[str, Any]) -> Optional[str]:
    """Recommend an approved profile matching the detected host without activating it.

    Args:
        baseline: Parsed baseline dictionary.
        host: Host capability dictionary from detect_host().

    Returns:
        Profile name, or None when no approved profile fits the host.
    """
    sys_os = host.get("os")
    gen = host.get("apple_silicon_gen")
    macos_ver = parse_version(str(host.get("macos_version") or ""))
    if sys_os == "Darwin":
        if gen is not None and gen >= 3 and macos_ver >= (26, 4) and "mac-m3plus-splash" in baseline["profiles"]:
            return "mac-m3plus-splash"
        if gen is not None and gen >= 1 and "mac-apple-silicon-dev" in baseline["profiles"]:
            return "mac-apple-silicon-dev"
    if sys_os == "Linux" and "linux-kvm-prod" in baseline["profiles"]:
        return "linux-kvm-prod"
    return None


# Enforces Apple Silicon generation bounds (e.g. M3+ for Splash) without silent fallback.
def _check_chip(min_gen: Optional[int], host: dict[str, Any]) -> list[str]:
    """Check Apple Silicon generation requirement on Darwin hosts.

    Args:
        min_gen: Minimum Apple Silicon generation, or None.
        host: Host capability dictionary.

    Returns:
        List of blocker strings.
    """
    if min_gen is None:
        return []
    gen = host.get("apple_silicon_gen")
    if gen is None:
        return [f"profile requires Apple Silicon M{min_gen}+, but Apple Silicon generation was not detected"]
    return [f"backend requires Apple Silicon M{min_gen}+, host is Apple M{gen}"] if gen < int(min_gen) else []


# Enforces macOS version bounds (e.g. macOS 26.4+ for Splash).
def _check_macos_version(min_macos: str, host: dict[str, Any]) -> list[str]:
    """Check minimum macOS version requirement on Darwin hosts.

    Args:
        min_macos: Minimum dotted macOS version string, or empty.
        host: Host capability dictionary.

    Returns:
        List of blocker strings.
    """
    if not min_macos:
        return []
    cur = parse_version(str(host.get("macos_version") or ""))
    if not cur or cur < parse_version(min_macos):
        return [f"backend requires macOS {min_macos}+, host is macOS {host.get('macos_version') or 'unknown'}"]
    return []


# Combines OS, chip generation, and macOS version checks into a single blocker list.
def _check_hardware(profile_cfg: dict[str, Any], backend_cfg: dict[str, Any], host: dict[str, Any]) -> list[str]:
    """Check OS, Apple Silicon generation, and macOS version requirements.

    Args:
        profile_cfg: Profile definition from baseline.json.
        backend_cfg: Backend definition from baseline.json.
        host: Host capability dictionary.

    Returns:
        List of blocker descriptions (empty when hardware is compatible).
    """
    blockers: list[str] = []
    req_os = profile_cfg.get("os")
    if req_os and host.get("os") != req_os:
        blockers.append(f"profile requires OS {req_os}, host is {host.get('os')}")
    if req_os == "Darwin":
        min_gen = profile_cfg.get("min_apple_silicon_gen") or backend_cfg.get("min_apple_silicon_gen")
        min_macos = str(profile_cfg.get("min_macos_version") or backend_cfg.get("min_macos_version") or "")
        blockers.extend(_check_chip(min_gen, host))
        blockers.extend(_check_macos_version(min_macos, host))
    return blockers


# Fails closed on forbidden backends, disabled auth, enabled fallback, or missing binaries.
def check_profile(
    baseline: dict[str, Any],
    profile_name: str,
    host: Optional[dict[str, Any]] = None,
    bin_lookup: Any = binary_info,
    model_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Validate a named profile against host capabilities and baseline invariants.

    Args:
        baseline: Parsed baseline dictionary.
        profile_name: Name of the profile in baseline['profiles'].
        host: Optional host capability dictionary (defaults to detect_host()).
        bin_lookup: Callable returning binary_info dict for a binary name.
        model_path: Optional local model file or directory path to verify exists.

    Returns:
        Result dictionary with status ('PASS', 'BLOCKED', or 'INVALID'), blockers, and evidence.
    """
    host_info = host if host is not None else detect_host()
    profiles = baseline["profiles"]
    if profile_name not in profiles:
        return {
            "status": "INVALID",
            "profile": profile_name,
            "backend": "",
            "blockers": [f"unknown profile: {profile_name}"],
            "recommended_profile": recommend_profile(baseline, host_info),
        }
    prof = profiles[profile_name]
    backend_name = str(prof.get("backend", ""))
    forbidden = set(baseline["invariants"].get("forbidden_backends", []))
    errors: list[str] = []
    if backend_name in forbidden:
        errors.append(f"backend '{backend_name}' is forbidden by baseline invariants")
    if backend_name not in baseline["backends"]:
        errors.append(f"backend '{backend_name}' is not in approved baseline backends")
    if prof.get("require_authentication") is not True:
        errors.append("profile violates mandatory require_authentication=true invariant")
    if prof.get("allow_automatic_fallback") is not False:
        errors.append("profile violates mandatory allow_automatic_fallback=false invariant")
    if errors:
        return {
            "status": "INVALID",
            "profile": profile_name,
            "backend": backend_name,
            "blockers": errors,
            "recommended_profile": recommend_profile(baseline, host_info),
        }
    backend_cfg = baseline["backends"][backend_name]
    blockers = _check_hardware(prof, backend_cfg, host_info)
    if prof.get("approval_status") == "candidate-unapproved":
        blockers.append(f"profile '{profile_name}' is candidate-unapproved and requires explicit owner approval")
    binfo = bin_lookup(backend_cfg["binary"])
    if not binfo.get("path"):
        blockers.append(f"required backend binary '{backend_cfg['binary']}' is not installed on PATH")
    if model_path is not None and not model_path.exists():
        blockers.append(f"model path does not exist: {model_path}")
    return {
        "status": "PASS" if not blockers else "BLOCKED",
        "profile": profile_name,
        "backend": backend_name,
        "approval_adr": prof.get("approval_adr", ""),
        "isolation_tier": prof.get("isolation_tier", ""),
        "require_authentication": True,
        "allow_automatic_fallback": False,
        "host": host_info,
        "binary": binfo,
        "blockers": blockers,
        "recommended_profile": recommend_profile(baseline, host_info),
    }


# Formats the preflight summary so active profile, backend, and blockers are prominent.
def format_report(result: dict[str, Any]) -> str:
    """Render a concise plain-text preflight report.

    Args:
        result: Result dictionary from check_profile().

    Returns:
        Formatted multi-line string.
    """
    lines = [
        f"STATUS:    {result['status']}",
        f"PROFILE:   {result['profile']}",
        f"BACKEND:   {result.get('backend', '')}",
        f"ADR:       {result.get('approval_adr', '')}",
        f"ISOLATION: {result.get('isolation_tier', '')}",
        f"FALLBACK:  disabled (allow_automatic_fallback=false)",
    ]
    binfo = result.get("binary") or {}
    if binfo.get("path"):
        lines.append(f"BINARY:    {binfo['path']} ({binfo.get('version') or 'version unknown'})")
        if binfo.get("sha256"):
            lines.append(f"SHA-256:   {binfo['sha256']}")
    for item in result.get("blockers", []):
        lines.append(f"BLOCKER:   {item}")
    rec = result.get("recommended_profile")
    if rec and rec != result["profile"]:
        lines.append(f"ADVISORY:  host capabilities match '{rec}' (not auto-selected; owner approval required)")
    return "\n".join(lines)


# Entry point returns 0 (PASS), 3 (BLOCKED), or 1 (INVALID) for script callers.
def main(argv: Optional[list[str]] = None) -> int:
    """Parse arguments and exit 0 (PASS), 1 (INVALID), or 3 (BLOCKED).

    Args:
        argv: Optional argument list for testing.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="Deterministic preflight check for approved inference profiles.")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE, help="path to architecture/baseline.json")
    parser.add_argument("--profile", help="explicitly selected deployment profile name")
    parser.add_argument("--model-path", type=Path, help="optional local model file or directory to verify")
    parser.add_argument("--recommend", action="store_true", help="print recommended profile without activating it")
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit JSON output")
    args = parser.parse_args(argv)
    try:
        baseline = load_baseline(args.baseline)
    except (OSError, ValueError, json.JSONDecodeError) as err:
        print(f"INVALID baseline: {err}", file=sys.stderr)
        return 1
    host = detect_host()
    if args.recommend and not args.profile:
        rec = recommend_profile(baseline, host)
        out = {"recommended_profile": rec, "host": host, "auto_selected": False}
        print(json.dumps(out, indent=2) if args.as_json else f"RECOMMENDED (advisory only): {rec or 'none'}")
        return 0
    if not args.profile:
        parser.error("provide --profile NAME or --recommend")
    result = check_profile(baseline, args.profile, host=host, model_path=args.model_path)
    print(json.dumps(result, indent=2) if args.as_json else format_report(result))
    return {"PASS": 0, "BLOCKED": 3}.get(result["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
