#!/usr/bin/env python3
"""Unit tests for stage_openshell_sandbox.py.

Purpose:
    Verifies tar extraction, fail-closed SHA-256 verification, 0555 staging permissions,
    and check-only validation for the ADR 0014 openshell-sandbox staging helper.

Usage Examples:
    python3 -m unittest discover -s plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/tests

Key Input Dependencies:
    - plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/stage_openshell_sandbox.py

Key Functions:
    make_tar_stream() - Build an in-memory tar stream containing the given member name and bytes.
    TestStageOpenshellSandbox.test_extract_from_tar_finds_binary() - Finds openshell-sandbox in a tar stream.
    TestStageOpenshellSandbox.test_extract_from_tar_raises_when_missing() - Fails when binary is absent.
    TestStageOpenshellSandbox.test_write_staged_binary_verifies_hash_and_mode() - Installs at 0555 and passes check.
    TestStageOpenshellSandbox.test_write_staged_binary_rejects_wrong_hash() - Refuses mismatched SHA-256 without writing.
    TestStageOpenshellSandbox.test_check_staged_detects_bad_mode() - Fails check when permissions are not 0555.
"""
from __future__ import annotations

import io
import os
import stat
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
import stage_openshell_sandbox as sos  # noqa: E402


def make_tar_stream(member_name: str, payload: bytes) -> io.BytesIO:
    """Build an in-memory tar stream containing the given member name and bytes.

    Args:
        member_name: Archive path for the single file entry.
        payload: Raw file bytes to store in the archive.

    Returns:
        Rewound BytesIO stream of the tar archive.
    """
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as archive:
        info = tarfile.TarInfo(name=member_name)
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    buf.seek(0)
    return buf


# Unit tests covering tar extraction, hash enforcement, and mode validation.
class TestStageOpenshellSandbox(unittest.TestCase):
    """Tests for stage_openshell_sandbox.py."""

    def test_extract_from_tar_finds_binary(self) -> None:
        """Finds openshell-sandbox inside a nested tar archive path."""
        payload = b"fake-sandbox-elf"
        name, data = sos.extract_from_tar(make_tar_stream("usr/local/bin/openshell-sandbox", payload))
        self.assertEqual(name, "usr/local/bin/openshell-sandbox")
        self.assertEqual(data, payload)

    def test_extract_from_tar_raises_when_missing(self) -> None:
        """Raises RuntimeError when openshell-sandbox is not present."""
        with self.assertRaises(RuntimeError):
            sos.extract_from_tar(make_tar_stream("usr/local/bin/other", b"hello"))

    # Verifies atomic 0555 installation and subsequent check_staged pass.
    def test_write_staged_binary_verifies_hash_and_mode(self) -> None:
        """Installs the binary with mode 0555 and passes check_staged."""
        payload = b"verified-sandbox-binary"
        digest = sos.sha256_bytes(payload)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "oshell-stage"
            installed = sos.write_staged_binary(payload, stage_root=root, expected_sha=digest)
            self.assertEqual(installed, root / "bin" / "openshell-sandbox")
            self.assertEqual(stat.S_IMODE(installed.stat().st_mode), 0o555)
            self.assertTrue((root / "xdg-data").is_dir())
            ok, msg = sos.check_staged(stage_root=root, expected_sha=digest)
            self.assertTrue(ok, msg)

    def test_write_staged_binary_rejects_wrong_hash(self) -> None:
        """Refuses mismatched SHA-256 and leaves no staged file behind."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "oshell-stage"
            with self.assertRaises(ValueError):
                sos.write_staged_binary(b"tampered", stage_root=root, expected_sha="0" * 64)
            self.assertFalse((root / "bin" / "openshell-sandbox").exists())

    def test_check_staged_detects_bad_mode(self) -> None:
        """Fails check_staged when file permissions are not 0555."""
        payload = b"verified-sandbox-binary"
        digest = sos.sha256_bytes(payload)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "oshell-stage"
            installed = sos.write_staged_binary(payload, stage_root=root, expected_sha=digest)
            os.chmod(installed, 0o644)
            ok, msg = sos.check_staged(stage_root=root, expected_sha=digest)
            self.assertFalse(ok)
            self.assertIn("mode mismatch", msg)


if __name__ == "__main__":
    unittest.main()
