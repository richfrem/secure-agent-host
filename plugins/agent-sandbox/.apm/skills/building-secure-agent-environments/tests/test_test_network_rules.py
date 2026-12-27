"""Test how the network rules test reads its answers. Uses no VM or network.

Purpose:
    Checks that judge() in scripts/test_network_rules.py counts only a clear refusal as blocked, and that
    since() ignores log lines written before the test began. The script is loaded by its file path.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 tests/test_test_network_rules.py
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/test_network_rules.py, the script under test (loaded by file path)
    - Python standard library only (importlib, unittest)

Key Functions:
    RulesTest.test_only_a_clear_refusal_counts_as_blocked() - Prove that only a clear refusal counts as blocked.
    RulesTest.test_a_lookup_that_never_ran_is_not_a_pass() - Prove that no answer means not tested, and an outside address fails.
    RulesTest.test_old_log_lines_are_ignored() - Prove that log lines from before the test began are dropped.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "scripts" / "test_network_rules.py"
spec = importlib.util.spec_from_file_location("rules", SCRIPT)
rules = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rules)


# The canned texts stand in for what the VM and OpenShell print, so the tests need no VM.
class RulesTest(unittest.TestCase):
    """Tests for how the network rules test reads its answers and log."""

    def test_only_a_clear_refusal_counts_as_blocked(self) -> None:
        """Prove that only a clear refusal counts as blocked."""
        for text, expected in (
                ("REPLY HTTP/1.1 200 OK", "allowed"), ("REPLY HTTP/1.1 403 Forbidden", None),
                ('REPLY HTTP/1.1 403 Forbidden  {"error":"policy_denied"}', "blocked"),
                ('REPLY HTTP/1.1 403 Forbidden\n Server: x\n \n {"error":"policy_denied"}\n', "blocked"),
                ('REPLY HTTP/1.1 403 Forbidden {"error":"request_authority_mismatch"}', "blocked"),
                ("bash: /dev/tcp/x/80: Permission denied", "blocked"), ("FAILED Permission denied", "blocked"),
                ("bash: /dev/tcp/x/80: Connection refused", None), ("REPLY HTTP/1.1 502 Bad Gateway", None),
                ("REPLY ", None), ("timed out", None), ("", None)):
            self.assertEqual(rules.judge(text), expected, text)

    def test_a_lookup_that_never_ran_is_not_a_pass(self) -> None:
        """Prove that no answer means not tested, and an outside address is a failure."""
        for text, expected in (("198.18.0.8      a.example.net", True), ("192.0.2.7   a.example.net", False), ("", None), ("timed out", None)):
            results = []
            rules.check_lookup(mock.Mock(in_vm=lambda _: text), mock.Mock(say=lambda good, _: results.append(good)))
            self.assertEqual(results, [expected], text)

    def test_old_log_lines_are_ignored(self) -> None:
        """Prove that log lines from before the test began are dropped."""
        self.assertEqual(rules.since(200, "Warning: x\n[199.9] DENIED a\n[200.1] DENIED b"), "[200.1] DENIED b")


if __name__ == "__main__":
    unittest.main()
