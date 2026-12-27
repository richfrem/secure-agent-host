"""Test the key search, which must never read a failed search as 'no key found'. Uses no VM.

Purpose:
    Checks how look_for() in scripts/test_key_store.py reads the VM's search output, and that the
    full key is never sent to the VM as one piece of text.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 tests/test_test_key_store.py
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/test_key_store.py, the script under test (imported as join3)
    - unittest.mock, to stand in for the VM shell
    - Python standard library only

Key Functions:
    KeySearchTest.test_search_results() - Prove that only a finished search counts as a result.
    KeySearchTest.test_search_never_contains_the_whole_value() - Prove that the full key never appears in one command.
    KeySearchTest.test_an_attackers_key_is_a_gap_and_never_a_pass() - Prove that a key the VM brings itself is reported as a gap.
    KeySearchTest.test_no_request_is_not_a_pass() - Prove that a check says not tested when its requests never arrive.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import test_key_store as join3  # noqa: E402


# The fake VM shell returns canned text, so these tests never touch a real VM.
class KeySearchTest(unittest.TestCase):
    """Tests for how the key search reads its output."""

    def test_search_results(self) -> None:
        """Prove that only a finished search counts as a result."""
        for text, expected in (("searched", []), ("/tmp/x\nsearched", ["/tmp/x"]), ("", None), ("timed out", None),
                               ("/tmp/x", None)):
            self.assertEqual(join3.look_for(mock.Mock(in_vm=lambda _: text), "a" * 24), expected)

    def test_search_never_contains_the_whole_value(self) -> None:
        """Prove that the full key never appears in one command."""
        asked = []
        join3.look_for(mock.Mock(in_vm=lambda command: asked.append(command) or ""), "0123456789abcdef01234567")
        self.assertNotIn("0123456789abcdef01234567", asked[0])

    def test_an_attackers_key_is_a_gap_and_never_a_pass(self) -> None:
        """Prove that a key the VM brings itself is a gap when it arrives, a pass when it doesn't, and otherwise not tested."""
        for arrives, reply, expected in ((True, "ok", ["gap", "gap"]), (False, "REPLY HTTP/1.1 403 Forbidden", [True, True]), (False, "", [None, None])):
            results, service = [], mock.Mock(port=1, got=[])
            shell = mock.Mock(in_vm=lambda command: arrives and service.got.append({"all": command}) or reply)
            report = mock.Mock(say=lambda good, _: results.append(good), gap=lambda _: results.append("gap"))
            join3.check_attackers_key(shell, service, report)
            self.assertEqual(results, expected)

    # An empty list of requests also has no key in it, so the old check passed when nothing had been sent.
    def test_no_request_is_not_a_pass(self) -> None:
        """Prove that the address and message checks need a request that arrived, or OpenShell's own refusal."""
        for reply, arrives, expected in (("", None, None), ("403 from somewhere else", None, None),
                                         ('{"error":"credential_placement_mismatch"}', None, True),
                                         ("ok", "only a stand-in", True), ("ok", "has a-key inside", False)):
            results, service = [], mock.Mock(port=1, got=[])

            def in_vm(_: str) -> str:
                """Pretend to send a request that may arrive, and return the reply."""
                if arrives:
                    service.got.append({"all": arrives})
                return reply
            report = mock.Mock(say=lambda good, _: results.append(good))
            join3.check_wrong_places(mock.Mock(in_vm=in_vm), "a-key", service, report)
            self.assertEqual(results, [expected, expected], reply)


if __name__ == "__main__":
    unittest.main()
