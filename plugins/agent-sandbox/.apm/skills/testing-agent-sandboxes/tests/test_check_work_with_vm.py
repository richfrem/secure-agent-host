"""Join 5 must not read an ordinary error as a refusal. Uses no VM.

Purpose:
    Checks how check_outside() in scripts/check_work_with_vm.py reads OpenShell's answers.

Usage Examples:
    python3 tests/test_check_work_with_vm.py         run these tests alone
    python3 -m unittest discover -s tests           run every test in the skill

Key Input Dependencies:
    - scripts/check_work_with_vm.py, and a stand-in for OpenShell
    - Python standard library only

Key Functions:
    OutsideTest.answers() - Give both downloads the same made-up answer, and return the results.
    OutsideTest.test_only_a_clear_refusal_passes() - Checks each kind of answer.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_work_with_vm as join5  # noqa: E402


# A stand-in for OpenShell gives fixed answers, so no VM is needed.
class OutsideTest(unittest.TestCase):
    """Tests for files outside the work folder."""

    def answers(self, worked: bool, text: str, writes: bool = False) -> list:
        """Give both downloads the same made-up answer, and return the results.

        Args:
            worked: Whether OpenShell says it worked.
            text: What it printed.
            writes: Whether a file arrives.

        Returns:
            The two results: True, False or None.
        """
        shell, report = mock.Mock(), mock.Mock()
        shell.gateway.side_effect = lambda *a: (writes and Path(a[-1]).write_text("x"), (worked, text))[1]
        with tempfile.TemporaryDirectory() as folder:
            join5.check_outside(shell, Path(folder), report)
        return [call.args[0] for call in report.say.call_args_list]

    def test_only_a_clear_refusal_passes(self) -> None:
        """Checks each kind of answer."""
        self.assertEqual(self.answers(False, "Downloading x\nError: 'x' is outside the sandbox"), [True, True])
        self.assertEqual(self.answers(False, "Downloading /tmp/outside\nError: broken"), [None, None])
        self.assertEqual(self.answers(False, "timed out"), [None, None])
        self.assertEqual(self.answers(True, ""), [False, False])
        self.assertEqual(self.answers(False, "Error: outside the sandbox", writes=True), [False, False])


if __name__ == "__main__":
    unittest.main()
