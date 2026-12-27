#!/usr/bin/env python3
"""Save and verify integrity-checked evidence bundles for envelope test runs.

Purpose:
    Writes a timestamped evidence folder on the owner's Mac with copies of logs, outputs and a
    manifest.json recording each check's result and each file's SHA-256 checksum. Evidence is never
    deleted automatically, so the owner can inspect and verify every claim afterwards.

Usage Examples:
    python3 scripts/evidence.py verify temp/evidence/20261225-220000
    From a test script:
        bundle = Evidence(Path("temp/evidence"), "hermes-vm")
        bundle.save_text("relay.log", relay_log_text)
        bundle.record("job 1", True, "right on try 1")
        bundle.finish()

Key Input Dependencies:
    - Python standard library only: argparse, hashlib, json, secrets, sys, time, pathlib
    - Writable evidence folder on the owner's Mac (outside any VM)

Key Functions:
    sha256_bytes() - Compute the SHA-256 hex digest of raw bytes.
    sha256_file() - Compute the SHA-256 hex digest of a file on disk.
    Evidence.__init__() - Create a new timestamped evidence folder.
    Evidence.save_bytes() - Save raw bytes into the folder and record its checksum.
    Evidence.save_text() - Save UTF-8 text into the folder and record its checksum.
    Evidence.record() - Record one check's result (passed, failed or untested) and detail.
    Evidence.finish() - Write manifest.json and return the folder path.
    verify_file() - Check one manifest file entry stays inside folder, isn't a symlink, and matches size and SHA-256.
    verify() - Check every file in an evidence folder against manifest.json.
    main() - CLI entry point for verifying an existing evidence folder.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sys
import time
from pathlib import Path
from typing import Optional


def sha256_bytes(data: bytes) -> str:
    """Compute the SHA-256 hex digest of raw bytes.

    Args:
        data: The bytes to hash.

    Returns:
        Lowercase 64-character SHA-256 hex digest.
    """
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Compute the SHA-256 hex digest of a file on disk.

    Args:
        path: Path to the file.

    Returns:
        Lowercase 64-character SHA-256 hex digest.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# Keeps every file on disk with a SHA-256 manifest so claims can be checked after the run.
class Evidence:
    """Collects test artifacts and check results into one immutable-by-convention folder."""

    # Adds a random suffix on same-second collisions so rapid runs never crash.
    def __init__(self, base: Path, label: str, metadata: Optional[dict[str, str]] = None) -> None:
        """Create a new timestamped evidence folder under base.

        Args:
            base: Parent directory for evidence folders (for example temp/evidence).
            label: Short plain name for this run (for example hermes-vm).
            metadata: Optional extra context such as command, VM name or versions.
        """
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        candidate = base / f"{stamp}-{label}"
        if candidate.exists():
            candidate = base / f"{stamp}-{secrets.token_hex(3)}-{label}"
        self.folder = candidate
        self.folder.mkdir(parents=True, exist_ok=False)
        self.label = label
        self.started_utc = stamp
        self.metadata = dict(metadata or {})
        self.files: dict[str, dict[str, object]] = {}
        self.checks: list[dict[str, object]] = []

    def save_bytes(self, name: str, data: bytes) -> Path:
        """Save raw bytes inside the evidence folder and record size and SHA-256.

        Args:
            name: Relative filename inside the evidence folder.
            data: Raw bytes to store.

        Returns:
            Full path to the written file.
        """
        root = self.folder.resolve()
        target = (self.folder / name).resolve()
        if root not in target.parents or target == root / "manifest.json":
            raise ValueError(f"refusing to write outside evidence folder or overwrite manifest: {name}")
        rel = target.relative_to(root).as_posix()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        self.files[rel] = {"bytes": len(data), "sha256": sha256_bytes(data)}
        return target

    def save_text(self, name: str, text: str) -> Path:
        """Save UTF-8 text inside the evidence folder and record size and SHA-256.

        Args:
            name: Relative filename inside the evidence folder.
            text: UTF-8 text to store.

        Returns:
            Full path to the written file.
        """
        return self.save_bytes(name, text.encode("utf-8"))

    def record(self, check: str, passed: Optional[bool], detail: str) -> None:
        """Record one check's verdict.

        Args:
            check: Plain name of the check.
            passed: True for passed, False for failed, None for untested.
            detail: Short plain detail explaining the result.
        """
        state = {True: "passed", False: "failed", None: "untested"}[passed]
        self.checks.append({"check": check, "state": state, "detail": detail})

    # Writes manifest.json last so the bundle is complete only once every file is hashed.
    def finish(self) -> Path:
        """Write manifest.json summarizing all files and checks.

        Returns:
            Path to the completed evidence folder.
        """
        states = {c["state"] for c in self.checks}
        verdict = "failed" if "failed" in states else "untested" if "untested" in states or not states else "passed"
        manifest = {
            "label": self.label,
            "started_utc": self.started_utc,
            "finished_utc": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()),
            "verdict": verdict,
            "metadata": self.metadata,
            "files": self.files,
            "checks": self.checks,
        }
        (self.folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return self.folder


# Refuses symlinks and parent-traversal paths so a tampered manifest can't point outside the bundle.
def verify_file(root: Path, folder: Path, name: str, info: dict) -> Optional[str]:
    """Check one manifest file entry stays inside folder, is not a symlink, and matches size and SHA-256.

    Args:
        root: Resolved evidence directory path.
        folder: Unresolved evidence directory path.
        name: Relative filename listed in manifest.json.
        info: Metadata dict with expected 'bytes' and 'sha256'.

    Returns:
        A problem description string, or None when the file is valid.
    """
    path = folder / name
    if path.is_symlink() or root not in path.resolve().parents:
        return f"unsafe path: {name}"
    if not path.is_file():
        return f"missing file: {name}"
    if sha256_file(path) != info.get("sha256"):
        return f"checksum mismatch: {name}"
    if info.get("bytes") is not None and path.stat().st_size != info.get("bytes"):
        return f"size mismatch: {name}"
    return None


# Fails on missing, altered, escaping or unexpected files, and on any failed or untested check.
def verify(folder: Path) -> tuple[bool, list[str]]:
    """Verify every file and recorded check in an evidence folder.

    Args:
        folder: Path to an evidence folder containing manifest.json.

    Returns:
        Pair of (ok, problems). ok is True only when every file matches its checksum and every check passed.
    """
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        return False, ["missing manifest.json"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return False, [f"unreadable manifest.json: {type(error).__name__}"]
    problems, root, expected = [], folder.resolve(), manifest.get("files") or {}
    for name, info in expected.items():
        if issue := verify_file(root, folder, name, info if isinstance(info, dict) else {}):
            problems.append(issue)
    actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and p != manifest_path}
    for extra in sorted(actual - set(expected)):
        problems.append(f"unexpected file: {extra}")
    if manifest.get("verdict") != "passed":
        problems.append(f"manifest verdict: {manifest.get('verdict')}")
    for item in manifest.get("checks") or []:
        if item.get("state") != "passed":
            problems.append(f"check {item.get('state')}: {item.get('check')}")
    if not manifest.get("checks"):
        problems.append("no checks recorded")
    return not problems, problems


# Exits 0 only when every checksum matches and every recorded check passed.
def main() -> int:
    """Verify an evidence folder from the command line.

    Returns:
        0 when valid and all checks passed, 1 when any problem is found.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("verify", help="verify SHA-256 checksums and check verdicts")
    check.add_argument("folder", type=Path)
    args = parser.parse_args()
    ok, problems = verify(args.folder)
    if ok:
        print(f"VERIFIED    {args.folder}")
        return 0
    print(f"NOT VERIFIED {args.folder}")
    for line in problems:
        print(f"  - {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
