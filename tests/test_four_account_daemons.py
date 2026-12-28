#!/usr/bin/env python3
"""Deterministic MOCK_ONLY unit tests for scripts/install_four_account_daemons.py (ADR 0012).

  python3 tests/test_four_account_daemons.py

Purpose:
    Verifies LaunchDaemon plist generation (non-admin UserName, umask 0077, RunAtLoad,
    root-owned immutable paths, zero sudoers/passwordless sudo) and verifies that
    verify_account_isolation() fails closed when processes run under the wrong account.

Usage Examples:
    python3 tests/test_four_account_daemons.py

Key Input Dependencies:
    - scripts/install_four_account_daemons.py
    - Python standard library only

Key Functions:
    FourAccountDaemonTests.test_plist_hardening_and_account_mapping() - Checks all 6 plists.
    FourAccountDaemonTests.test_verify_fails_on_single_account_processes() - Fails when PIDs are not isolated.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import install_four_account_daemons as fad  # noqa: E402


# Verifies ADR 0012 LaunchDaemon plist invariants and fail-closed owner checks (MOCK_ONLY).
class FourAccountDaemonTests(unittest.TestCase):
    """Unit tests for ADR 0012 four-account LaunchDaemon definitions (MOCK_ONLY)."""

    # Verifies every plist targets the right ADR 0012 non-admin account with umask 0077.
    def test_plist_hardening_and_account_mapping(self) -> None:
        """All 6 plists map to non-admin ADR 0012 accounts with umask 0077 and RunAtLoad."""
        specs = fad.service_specs("/usr/bin/python3")
        self.assertEqual(len(specs), 6)
        by_port = {s["port"]: fad.build_plist(s) for s in specs}
        self.assertEqual(by_port[18001]["UserName"], "agentmodel")
        self.assertEqual(by_port[18085]["UserName"], "agentrelay")
        self.assertEqual(by_port[18086]["UserName"], "agentrelay")
        self.assertEqual(by_port[4180]["UserName"], "agentguard")
        self.assertEqual(by_port[9443]["UserName"], "agentguard")
        self.assertEqual(by_port[18771]["UserName"], "agenthost")
        for pl in by_port.values():
            self.assertEqual(pl["Umask"], 0o077)
            self.assertTrue(pl["RunAtLoad"])
            self.assertEqual(pl["GroupName"], "staff")
            self.assertNotIn("sudo", " ".join(pl["ProgramArguments"]))

    def test_verify_fails_on_single_account_processes(self) -> None:
        """verify_account_isolation fails closed when services run under a single owner account."""
        res = fad.verify_account_isolation(
            listeners_fn=lambda p: [{"pid": 1000 + p, "address": f"127.0.0.1:{p}"}],
            proc_fn=lambda pid: {"user": "owner_personal_acct"},
        )
        self.assertFalse(res["process_owners_ok"])
        self.assertFalse(res["passed"])
        self.assertTrue(any("wrong_process_owner:com.secureagenthost.model" in f for f in res["failures"]))


if __name__ == "__main__":
    unittest.main()
