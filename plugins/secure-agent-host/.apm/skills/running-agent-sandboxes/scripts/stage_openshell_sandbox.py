#!/usr/bin/env python3
"""Re-stage the pinned openshell-sandbox binary after a Mac restart.

Purpose:
    Restores /tmp/oshell-stage/bin/openshell-sandbox from the pinned ADR 0014
    sandbox image using agenthost's Podman machine, verifies its exact SHA-256
    fingerprint fail-closed, sets mode 0555, and optionally restarts openshelld
    and hermes-ingress.

Usage Examples:
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/stage_openshell_sandbox.py --check
    sudo python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/stage_openshell_sandbox.py --restart-daemons

Key Input Dependencies:
    - Running agenthost Podman machine 'hermes-test' with network or cached image
    - Pinned image quay.io/ai-openshell/sandbox:a1efbb3839b857683b4602704b532e02757537a5 (ADR 0014)
    - Expected binary SHA-256 eb56d08e1f367390e538bacb73b826c67b2750345f2193136b55924725f8f69a
    - Root privileges (sudo) when writing to /tmp/oshell-stage or restarting LaunchDaemons

Key Functions:
    agenthost_podman_cmd() - Build the sudo -u agenthost podman command with isolated XDG paths.
    sha256_bytes() - Return the lowercase hex SHA-256 digest for raw bytes.
    sha256_file() - Return the lowercase hex SHA-256 digest for a file on disk.
    check_staged() - Verify whether the target binary exists with the expected hash and mode.
    extract_from_tar() - Read the openshell-sandbox member from a tar stream.
    extract_binary() - Create a temporary container, export it, and extract openshell-sandbox.
    write_staged_binary() - Verify the hash fail-closed and atomically install the binary at 0555.
    restart_openshell_daemons() - Bootstrap or kickstart openshelld and hermes-ingress LaunchDaemons.
    parse_args() - Parse CLI arguments for check, staging, and daemon restart.
    main() - Run the check or staging workflow and return an exit status.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import BinaryIO

PINNED_IMAGE = "quay.io/ai-openshell/sandbox:a1efbb3839b857683b4602704b532e02757537a5"
EXPECTED_SHA256 = "eb56d08e1f367390e538bacb73b826c67b2750345f2193136b55924725f8f69a"
DEFAULT_STAGE_ROOT = Path("/tmp/oshell-stage")
AGENTHOST_BASE = "/Users/agenthost/Library/Application Support/secure-agent-host"
DAEMON_LABELS = ("com.secureagenthost.openshelld", "com.secureagenthost.hermes-ingress")


# Builds the isolated sudo -u agenthost podman command for hermes-test.
def agenthost_podman_cmd(connection: str = "hermes-test", base: str = AGENTHOST_BASE) -> list[str]:
    """Build the sudo -u agenthost podman command with isolated XDG paths.

    Args:
        connection: Podman machine connection name.
        base: Isolated agenthost Application Support directory.

    Returns:
        Command prefix list ready for subprocess calls.
    """
    return [
        "/usr/bin/sudo", "-u", "agenthost", "/usr/bin/env",
        "HOME=/Users/agenthost",
        f"TMPDIR={base}/tmp",
        f"XDG_CONFIG_HOME={base}/xdg-config",
        f"XDG_DATA_HOME={base}/xdg-data",
        f"XDG_STATE_HOME={base}/xdg-state",
        "/opt/homebrew/bin/podman", "--connection", connection,
    ]


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase hex SHA-256 digest for raw bytes.

    Args:
        data: Bytes to hash.

    Returns:
        Lowercase hex SHA-256 string.
    """
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Return the lowercase hex SHA-256 digest for a file on disk.

    Args:
        path: File path to hash.

    Returns:
        Lowercase hex SHA-256 string.
    """
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


# Checks presence, mode 0555, and exact SHA-256 of the staged binary.
def check_staged(stage_root: Path = DEFAULT_STAGE_ROOT, expected_sha: str = EXPECTED_SHA256) -> tuple[bool, str]:
    """Verify whether the target binary exists with the expected hash and mode.

    Args:
        stage_root: Base staging folder containing bin/openshell-sandbox.
        expected_sha: Approved lowercase hex SHA-256 fingerprint.

    Returns:
        Tuple of (ok, human-readable status message).
    """
    target = stage_root / "bin" / "openshell-sandbox"
    if not target.is_file():
        return False, f"missing: {target}"
    digest = sha256_file(target)
    if digest != expected_sha.lower():
        return False, f"sha256 mismatch at {target}: got {digest}"
    mode = stat.S_IMODE(target.stat().st_mode)
    if mode != 0o555:
        return False, f"mode mismatch at {target}: got {oct(mode)}, expected 0o555"
    return True, f"ok: {target} ({digest[:12]}..., mode 0o555)"


# Streams a tar export and extracts the non-empty openshell-sandbox file.
def extract_from_tar(stream: BinaryIO) -> tuple[str, bytes]:
    """Read the openshell-sandbox member from a tar stream.

    Args:
        stream: Readable binary stream of a container tar export.

    Returns:
        Tuple of (member path in archive, raw binary bytes).
    """
    with tarfile.open(fileobj=stream, mode="r|*") as archive:
        for member in archive:
            if member.isfile() and os.path.basename(member.name) == "openshell-sandbox" and member.size > 0:
                extracted = archive.extractfile(member)
                if extracted is not None:
                    return member.name, extracted.read()
    raise RuntimeError("openshell-sandbox not found in exported container archive")


# Creates a temporary container from the pinned image, exports it, and removes it.
def extract_binary(image: str = PINNED_IMAGE, connection: str = "hermes-test") -> tuple[str, bytes]:
    """Create a temporary container, export it, and extract openshell-sandbox.

    Args:
        image: Pinned OCI image reference.
        connection: Podman machine connection name.

    Returns:
        Tuple of (member path inside image, raw binary bytes).
    """
    pm = agenthost_podman_cmd(connection=connection)
    cid = subprocess.check_output(pm + ["create", image], text=True).strip()
    try:
        proc = subprocess.Popen(pm + ["export", cid], stdout=subprocess.PIPE)
        assert proc.stdout is not None
        name, data = extract_from_tar(proc.stdout)
        proc.stdout.close()
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"podman export exited with {rc}")
        return name, data
    finally:
        subprocess.run(pm + ["rm", "-f", cid], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# Verifies the binary hash fail-closed and writes it atomically with mode 0555.
def write_staged_binary(
    data: bytes,
    stage_root: Path = DEFAULT_STAGE_ROOT,
    expected_sha: str = EXPECTED_SHA256,
) -> Path:
    """Verify the hash fail-closed and atomically install the binary at 0555.

    Args:
        data: Raw bytes of openshell-sandbox.
        stage_root: Base staging folder (creates bin/ and xdg-data/).
        expected_sha: Approved lowercase hex SHA-256 fingerprint.

    Returns:
        Path to the installed openshell-sandbox binary.
    """
    digest = sha256_bytes(data)
    if digest != expected_sha.lower():
        raise ValueError(f"SHA-256 mismatch: got {digest}, expected {expected_sha.lower()}")
    bin_dir = stage_root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (stage_root / "xdg-data").mkdir(parents=True, exist_ok=True)
    target = bin_dir / "openshell-sandbox"
    tmp = bin_dir / f".openshell-sandbox.{os.getpid()}.tmp"
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o555)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, 0o555)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        os.replace(tmp, target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return target


# Bootstraps or kickstarts the openshelld and hermes-ingress LaunchDaemons.
def restart_openshell_daemons(labels: tuple[str, ...] = DAEMON_LABELS) -> None:
    """Bootstrap or kickstart openshelld and hermes-ingress LaunchDaemons.

    Args:
        labels: LaunchDaemon labels to bootstrap or kickstart.
    """
    for label in labels:
        plist = f"/Library/LaunchDaemons/{label}.plist"
        boot = subprocess.run(["launchctl", "bootstrap", "system", plist], capture_output=True, text=True, check=False)
        if boot.returncode != 0:
            subprocess.run(["launchctl", "kickstart", "-k", f"system/{label}"], check=False)


# Parses CLI arguments for check-only mode, staging root, and daemon restart.
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for check, staging, and daemon restart.

    Args:
        argv: Optional argument list; defaults to sys.argv[1:].

    Returns:
        Parsed argparse namespace.
    """
    parser = argparse.ArgumentParser(description="Stage the pinned ADR 0014 openshell-sandbox binary.")
    parser.add_argument("--check", action="store_true", help="Only check whether the staged binary is present and valid.")
    parser.add_argument("--stage-root", type=Path, default=DEFAULT_STAGE_ROOT, help="Staging root (default: /tmp/oshell-stage).")
    parser.add_argument("--image", default=PINNED_IMAGE, help="Pinned OCI image reference.")
    parser.add_argument("--expected-sha256", default=EXPECTED_SHA256, help="Approved SHA-256 fingerprint.")
    parser.add_argument("--connection", default="hermes-test", help="agenthost Podman connection name.")
    parser.add_argument("--restart-daemons", action="store_true", help="Bootstrap or kickstart openshelld and hermes-ingress.")
    return parser.parse_args(argv)


# Entry point coordinating check-only mode, extraction, installation, and restart.
def main(argv: list[str] | None = None) -> int:
    """Run the check or staging workflow and return an exit status.

    Args:
        argv: Optional argument list; defaults to sys.argv[1:].

    Returns:
        Zero on success, non-zero on failure.
    """
    args = parse_args(argv)
    ok, msg = check_staged(args.stage_root, args.expected_sha256)
    if args.check:
        print(msg)
        return 0 if ok else 1
    if ok:
        print(f"Already staged: {msg}")
    else:
        name, data = extract_binary(image=args.image, connection=args.connection)
        target = write_staged_binary(data, stage_root=args.stage_root, expected_sha=args.expected_sha256)
        print(f"Staged {name} -> {target} (sha256={sha256_bytes(data)}, mode=0o555)")
    if args.restart_daemons:
        restart_openshell_daemons()
        print("Restarted openshelld and hermes-ingress LaunchDaemons.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
