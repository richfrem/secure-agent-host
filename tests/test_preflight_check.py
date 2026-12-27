#!/usr/bin/env python3
"""Unit tests for scripts/preflight_check.py and architecture/baseline.json.

Purpose:
    Verifies deterministic preflight enforcement (ADR 0015): hardware incompatibility blocks,
    missing binaries block, forbidden backends (Ollama) are rejected, automatic fallback is
    never permitted, and host recommendations never mutate the requested profile.

Usage Examples:
    python3 tests/test_preflight_check.py

Key Input Dependencies:
    - scripts/preflight_check.py
    - architecture/baseline.json
    - Python standard library only

Key Functions:
    PreflightTests.setUp() - Load the repository baseline for each test.
    PreflightTests.test_baseline_loads_and_forbids_ollama() - Baseline enforces invariants.
    PreflightTests.test_m1_host_blocks_splash_profile() - M1 host cannot run mac-m3plus-splash.
    PreflightTests.test_m1_host_blocks_when_llama_server_missing() - Missing binary returns BLOCKED.
    PreflightTests.test_m1_host_passes_when_llama_server_present() - Present binary passes preflight.
    PreflightTests.test_m5_host_passes_splash_when_installed() - M3+ host with macOS 26.4+ passes Splash.
    PreflightTests.test_forbidden_ollama_profile_rejected() - Forbidden backend returns INVALID.
    PreflightTests.test_automatic_fallback_forbidden() - Enabling fallback returns INVALID.
    PreflightTests.test_candidate_linux_profile_blocked_until_approved() - Unapproved profile is BLOCKED.
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import preflight_check as pc  # noqa: E402

M1_HOST = {"os": "Darwin", "machine": "arm64", "macos_version": "15.4", "apple_silicon_gen": 1}
M5_HOST = {"os": "Darwin", "machine": "arm64", "macos_version": "26.4", "apple_silicon_gen": 5}
LINUX_HOST = {"os": "Linux", "machine": "x86_64", "macos_version": "", "apple_silicon_gen": None}


# Exercises baseline invariants, hardware gates, and no-fallback refusal paths.
class PreflightTests(unittest.TestCase):
    """Deterministic unit tests for architecture/baseline.json and preflight_check.py."""

    def setUp(self) -> None:
        """Load the repository baseline for each test."""
        self.baseline = pc.load_baseline()

    def test_baseline_loads_and_forbids_ollama(self) -> None:
        """Baseline enforces no-fallback, mandatory auth, and forbids plain Ollama."""
        inv = self.baseline["invariants"]
        self.assertFalse(inv["allow_automatic_fallback"])
        self.assertTrue(inv["require_authentication"])
        self.assertIn("ollama", inv["forbidden_backends"])

    def test_m1_host_blocks_splash_profile(self) -> None:
        """An M1 host requesting mac-m3plus-splash is BLOCKED and not auto-switched."""
        res = pc.check_profile(
            self.baseline, "mac-m3plus-splash", host=M1_HOST,
            bin_lookup=lambda _: {"path": "/opt/homebrew/bin/splash", "sha256": "abc", "version": "1.9.2"},
        )
        self.assertEqual(res["status"], "BLOCKED")
        self.assertEqual(res["backend"], "splash")
        self.assertEqual(res["recommended_profile"], "mac-apple-silicon-dev")
        self.assertTrue(any("M3+" in b for b in res["blockers"]))

    def test_m1_host_blocks_when_llama_server_missing(self) -> None:
        """Missing llama-server binary returns BLOCKED."""
        res = pc.check_profile(
            self.baseline, "mac-apple-silicon-dev", host=M1_HOST,
            bin_lookup=lambda _: {"path": "", "sha256": "", "version": ""},
        )
        self.assertEqual(res["status"], "BLOCKED")
        self.assertTrue(any("not installed" in b for b in res["blockers"]))

    def test_m1_host_passes_when_llama_server_present(self) -> None:
        """M1 host with llama-server installed passes mac-apple-silicon-dev preflight."""
        res = pc.check_profile(
            self.baseline, "mac-apple-silicon-dev", host=M1_HOST,
            bin_lookup=lambda _: {"path": "/opt/homebrew/bin/llama-server", "sha256": "deadbeef", "version": "1.2.0"},
        )
        self.assertEqual(res["status"], "PASS")
        self.assertEqual(res["backend"], "llama-server")
        self.assertFalse(res["allow_automatic_fallback"])

    def test_m5_host_passes_splash_when_installed(self) -> None:
        """M3+ host on macOS 26.4+ with Splash installed passes mac-m3plus-splash."""
        res = pc.check_profile(
            self.baseline, "mac-m3plus-splash", host=M5_HOST,
            bin_lookup=lambda _: {"path": "/opt/homebrew/bin/splash", "sha256": "cafebabe", "version": "1.9.2"},
        )
        self.assertEqual(res["status"], "PASS")
        self.assertEqual(res["backend"], "splash")

    def test_forbidden_ollama_profile_rejected(self) -> None:
        """A profile pointing to forbidden Ollama returns INVALID."""
        bad = copy.deepcopy(self.baseline)
        bad["profiles"]["bad-ollama"] = {
            "backend": "ollama", "os": "Darwin", "require_authentication": True, "allow_automatic_fallback": False,
        }
        res = pc.check_profile(bad, "bad-ollama", host=M1_HOST)
        self.assertEqual(res["status"], "INVALID")
        self.assertTrue(any("forbidden" in b for b in res["blockers"]))

    def test_automatic_fallback_forbidden(self) -> None:
        """Enabling allow_automatic_fallback on a profile returns INVALID."""
        bad = copy.deepcopy(self.baseline)
        bad["profiles"]["mac-apple-silicon-dev"]["allow_automatic_fallback"] = True
        res = pc.check_profile(bad, "mac-apple-silicon-dev", host=M1_HOST)
        self.assertEqual(res["status"], "INVALID")
        self.assertTrue(any("allow_automatic_fallback" in b for b in res["blockers"]))

    def test_candidate_linux_profile_blocked_until_approved(self) -> None:
        """Unapproved candidate profile returns BLOCKED even on matching OS."""
        res = pc.check_profile(
            self.baseline, "linux-kvm-prod", host=LINUX_HOST,
            bin_lookup=lambda _: {"path": "/usr/bin/llama-server", "sha256": "1234", "version": "1.2.0"},
        )
        self.assertEqual(res["status"], "BLOCKED")
        self.assertTrue(any("candidate-unapproved" in b for b in res["blockers"]))


if __name__ == "__main__":
    unittest.main()
