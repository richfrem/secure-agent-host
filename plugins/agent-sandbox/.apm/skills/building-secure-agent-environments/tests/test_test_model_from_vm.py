"""Test how the VM-to-model test builds requests and reads answers. Uses no VM, model or network.

Purpose:
    Checks that judge() in scripts/test_model_from_vm.py counts only OpenShell's own refusal as blocked,
    and that request() puts the right port and the true body length into the request it builds.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 tests/test_test_model_from_vm.py
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/test_model_from_vm.py, the script under test (imported as join2)
    - Python standard library only (re, unittest)

Key Functions:
    ModelFromVmTest.test_only_openshells_own_refusal_counts_as_blocked() - Prove that only OpenShell's refusal counts as blocked.
    ModelFromVmTest.test_request_names_the_port_and_true_length() - Prove that the request names the port and the true body length.
    ModelFromVmTest.test_an_unexpected_policy_is_not_tested() - Prove that an unreadable policy means not tested, not a crash.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import test_model_from_vm as join2  # noqa: E402


# The canned texts stand in for what the VM prints, so the tests need no VM or model.
class ModelFromVmTest(unittest.TestCase):
    """Tests for how the model test reads answers and builds requests."""

    def test_only_openshells_own_refusal_counts_as_blocked(self) -> None:
        """Prove that only OpenShell's refusal counts as blocked."""
        for text, expected in (
                ("REPLY HTTP/1.1 200 OK\nParis", "allowed"),
                ("REPLY HTTP/1.1 403 Forbidden\nX-OpenShell-Policy: r", "blocked"),
                ("REPLY HTTP/1.1 403 Forbidden\nfrom Ollama", None),
                ("bash: host.openshell.internal: No address associated with hostname\nbash: Invalid argument", "blocked"),
                ("bash: Permission denied", "blocked"), ("bash: Connection refused", None),
                ("REPLY HTTP/1.1 404 Not Found", None), ("REPLY ", None), ("timed out", None), ("", None)):
            self.assertEqual(join2.judge(text), expected, text)

    def test_request_names_the_port_and_true_length(self) -> None:
        """Prove that the request names the port and the true body length."""
        octal = re.search(r"((?:\\[0-7]{3})+)", join2.request("POST", "/x", "abc"))[1]
        text = "".join(chr(int(part, 8)) for part in octal.split("\\")[1:])
        self.assertIn("Host: host.openshell.internal:11435\r\n", text)
        self.assertIn("Content-Length: 3\r\n", text)
        self.assertTrue(text.endswith("\r\n\r\nabc"))

    def test_an_unexpected_policy_is_not_tested(self) -> None:
        """Prove that an unreadable policy means not tested, not a crash that counts as a failure."""
        with self.assertRaises(join2.rules.NotTested):
            join2.allow_the_question(mock.Mock(gateway=lambda *_: (True, "surprise")), Path("unused"))


if __name__ == "__main__":
    unittest.main()
