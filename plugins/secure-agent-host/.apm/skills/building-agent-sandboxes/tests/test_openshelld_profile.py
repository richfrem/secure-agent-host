#!/usr/bin/env python3
"""Unit tests for plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py.

Purpose:
    Verifies schema v2 config rendering for both Option B (podman-trial) and Option A
    (linux-vm), effective config auditing failure-closed behavior, and provenance checks.

Usage Examples:
    python3 plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/tests/test_openshelld_profile.py
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py
    - Python standard library only: hashlib, json, pathlib, sys, tempfile, unittest

Key Functions:
    OpenshelldProfileTests.test_render_podman_trial_passes_check() - Confirms podman-trial output validates.
    OpenshelldProfileTests.test_render_linux_vm_passes_check() - Confirms linux-vm output validates.
    OpenshelldProfileTests.test_rejects_non_loopback_bind() - Refuses 0.0.0.0 and LAN binds.
    OpenshelldProfileTests.test_check_rejects_unsafe_settings() - Fails closed on unsafe config values.
    OpenshelldProfileTests.test_verify_provenance_passes_and_rejects_tamper() - Checks SHA-256 and microvm flag.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import openshelld_profile as profile  # noqa: E402


# Covers config rendering, fail-closed validation, and binary provenance verification.
class OpenshelldProfileTests(unittest.TestCase):
    """Deterministic checks for schema v2 configs and build provenance."""

    def test_render_podman_trial_passes_check(self) -> None:
        """Rendered podman-trial config is valid schema v2 with strict defaults."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "gateway.toml"
            cfg.write_text(profile.render_config("podman-trial"), encoding="utf-8")
            self.assertEqual(profile.check_config(cfg), [])
            text = cfg.read_text(encoding="utf-8")
            self.assertIn('compute_driver = "podman"', text)
            self.assertIn("allow_driver_config = false", text)

    def test_render_linux_vm_passes_check(self) -> None:
        """Rendered linux-vm config is valid schema v2 with resource limits."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "gateway.toml"
            cfg.write_text(profile.render_config("linux-vm"), encoding="utf-8")
            self.assertEqual(profile.check_config(cfg), [])
            text = cfg.read_text(encoding="utf-8")
            self.assertIn('compute_driver = "vm"', text)
            self.assertIn("mem_mib = 4096", text)

    def test_rejects_non_loopback_bind(self) -> None:
        """Non-loopback bind addresses must be refused."""
        for bad in ("0.0.0.0:17670", "[::]:17670", "203.0.113.5:17670", "127.0.0.1:99999"):
            with self.subTest(bind=bad):
                with self.assertRaises(ValueError):
                    profile.render_config("podman-trial", bind_address=bad)

    # Combine every disallowed default into one file to confirm each rule triggers.
    def test_check_rejects_unsafe_settings(self) -> None:
        """Unsafe effective settings must fail validation."""
        unsafe = "\n".join([
            "[openshell]",
            "version = 1",
            "[openshell.gateway]",
            'bind_address = "0.0.0.0:17670"',
            'compute_driver = "docker"',
            "disable_tls = true",
            "auto_approve = true",
            "telemetry_enabled = true",
            "[openshell.drivers.podman]",
            "allow_driver_config = true",
            "enable_bind_mounts = true",
            'policy_mode = "audit"',
            'tls = "skip"',
            'host_mounts = ["/Users/owner"]',
        ])
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "bad.toml"
            cfg.write_text(unsafe, encoding="utf-8")
            problems = profile.check_config(cfg)
            self.assertGreaterEqual(len(problems), 8)

    # Verify valid manifest passes, false microvm claim fails, and modified binary fails.
    def test_verify_provenance_passes_and_rejects_tamper(self) -> None:
        """Provenance must match the binary hash and never claim podman-trial is MicroVM."""
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "openshelld"
            binary.write_bytes(b"synthetic-openshelld-binary")
            manifest = Path(tmp) / "provenance.json"
            data = {key: "value" for key in profile.REQUIRED_PROVENANCE_KEYS}
            data["profile"] = "podman-trial"
            data["microvm_equivalent"] = False
            data["binary_sha256"] = profile.sha256_file(binary)
            profile.write_provenance(manifest, data)
            self.assertEqual(profile.verify_provenance(manifest, binary), [])
            data["microvm_equivalent"] = True
            profile.write_provenance(manifest, data)
            self.assertTrue(any("microvm_equivalent" in p for p in profile.verify_provenance(manifest, binary)))
            binary.write_bytes(b"tampered")
            self.assertTrue(any("SHA-256 mismatch" in p for p in profile.verify_provenance(manifest, binary)))


if __name__ == "__main__":
    unittest.main()
