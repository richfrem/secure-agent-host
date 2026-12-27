#!/usr/bin/env python3
"""Unit tests for evidence.py: saving, hashing, verifying and detecting tampering.

Purpose:
    Proves that scripts/evidence.py keeps every artifact on disk with SHA-256 checksums, verifies
    untouched passing bundles, and rejects missing files, altered bytes, extra files, path escapes
    and failed or untested checks.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/evidence.py, loaded by file path
    - Python standard library only: importlib.util, json, tempfile, unittest, pathlib

Key Functions:
    load() - Load evidence.py as a module.
    EvidenceTest.setUp() - Load evidence.py before each test.
    EvidenceTest.test_save_and_verify_passes() - Confirms an untouched passing bundle verifies cleanly.
    EvidenceTest.test_detects_missing_altered_and_extra_files() - Confirms tampering fails verification.
    EvidenceTest.test_failed_or_untested_check_fails_verify() - Confirms non-passing verdicts fail verification.
    EvidenceTest.test_refuses_path_escape() - Confirms filenames cannot escape the evidence folder or tamper verify().
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "evidence.py"


def load() -> ModuleType:
    """Load evidence.py as a module.

    Returns:
        The loaded module.
    """
    spec = importlib.util.spec_from_file_location("evidence", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Pure unit tests in temporary directories: nothing outside tmp is touched.
class EvidenceTest(unittest.TestCase):
    """Tests for saving and verifying evidence bundles."""

    def setUp(self) -> None:
        """Load evidence.py before each test."""
        self.ev = load()

    def test_save_and_verify_passes(self) -> None:
        """Confirms an untouched passing bundle verifies cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            bundle = self.ev.Evidence(Path(tmp), "sample", {"vm": "hermes-vm"})
            bundle.save_text("relay.log", "SENT\n")
            bundle.save_bytes("out.bin", b"\x00\x01\x02")
            bundle.record("isolation", True, "no network card")
            folder = bundle.finish()
            ok, problems = self.ev.verify(folder)
            self.assertTrue(ok, problems)
            self.assertEqual(json.loads((folder / "manifest.json").read_text())["verdict"], "passed")

    # Each tampering type must fail verification with a clear reason.
    def test_detects_missing_altered_and_extra_files(self) -> None:
        """Confirms missing, altered and unexpected files all fail verification."""
        with tempfile.TemporaryDirectory() as tmp:
            bundle = self.ev.Evidence(Path(tmp), "tamper")
            bundle.save_text("trace.log", "original")
            bundle.record("check", True, "ok")
            folder = bundle.finish()
            (folder / "trace.log").write_text("changed")
            ok, problems = self.ev.verify(folder)
            self.assertFalse(ok)
            self.assertTrue(any("checksum mismatch" in p for p in problems))
            (folder / "trace.log").unlink()
            ok, problems = self.ev.verify(folder)
            self.assertFalse(ok)
            self.assertTrue(any("missing file" in p for p in problems))
            bundle2 = self.ev.Evidence(Path(tmp), "extra")
            bundle2.save_text("trace.log", "ok")
            bundle2.record("check", True, "ok")
            folder2 = bundle2.finish()
            (folder2 / "planted.txt").write_text("sneaky")
            ok, problems = self.ev.verify(folder2)
            self.assertFalse(ok)
            self.assertTrue(any("unexpected file" in p for p in problems))

    def test_failed_or_untested_check_fails_verify(self) -> None:
        """Confirms failed or untested checks cannot verify as passed."""
        with tempfile.TemporaryDirectory() as tmp:
            for verdict in (False, None):
                bundle = self.ev.Evidence(Path(tmp), f"v-{verdict}")
                bundle.save_text("log.txt", "data")
                bundle.record("job 2", verdict, "detail")
                folder = bundle.finish()
                ok, _ = self.ev.verify(folder)
                self.assertFalse(ok)

    # Checks both saving and verification against path traversal and manifest overwriting.
    def test_refuses_path_escape(self) -> None:
        """Confirms filenames cannot write outside the evidence folder or escape during verify()."""
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside.txt"
            outside.write_text("secret")
            bundle = self.ev.Evidence(Path(tmp), "escape")
            with self.assertRaises(ValueError):
                bundle.save_text("../outside.txt", "nope")
            with self.assertRaises(ValueError):
                bundle.save_text("manifest.json", "{}")
            bundle.record("ok", True, "ok")
            folder = bundle.finish()
            manifest = json.loads((folder / "manifest.json").read_text())
            manifest["files"]["../outside.txt"] = {"bytes": 6, "sha256": self.ev.sha256_file(outside)}
            (folder / "manifest.json").write_text(json.dumps(manifest))
            ok, problems = self.ev.verify(folder)
            self.assertFalse(ok)
            self.assertTrue(any("unsafe path" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
