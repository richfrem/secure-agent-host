#!/usr/bin/env python3
"""A check that couldn't be judged is never a pass, and never hides a failure.

Purpose:
    Checks that the shared report gives the right exit code for passed, failed and not tested.

Usage Examples:
    python3 tests/test_report.py                    run these tests alone
    python3 -m unittest discover -s tests           run every test in this skill

Key Input Dependencies:
    - scripts/report.py
    - Python standard library only

Key Functions:
    ReportTest.code() - Report some results and return the exit code.
    ReportTest.test_exit_codes() - A failure outranks not tested, and not tested outranks a pass.
    ReportTest.test_screen_codes_are_shown() - Text from the VM can't rewrite the line it is printed on.
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from report import Report  # noqa: E402


# progress.py acts on these exit codes, so a wrong one would record a pass that never happened.
class ReportTest(unittest.TestCase):
    """The shared report."""

    def code(self, *results: Optional[bool]) -> int:
        """Report some results and return the exit code.

        Args:
            *results: True, False or None for each check.

        Returns:
            The report's exit code.
        """
        report = Report()
        with contextlib.redirect_stdout(io.StringIO()):
            for good in results:
                report.say(good, "a check")
        return report.exit_code()

    def test_exit_codes(self) -> None:
        """A failure outranks not tested, and not tested outranks a pass."""
        self.assertEqual(self.code(True, True), 0)
        self.assertEqual(self.code(True, None), 3)
        self.assertEqual(self.code(None, False, True), 1)

    def test_screen_codes_are_shown(self) -> None:
        """Text from the VM can't rewrite the line it is printed on, or reverse its order."""
        with contextlib.redirect_stdout(io.StringIO()) as out:
            Report().say(False, "a\x1b[2K\rWORKS \u202eb caf\u00e9")
        self.assertEqual(out.getvalue(), "NOT WORKING a<U+001B>[2K<U+000D>WORKS <U+202E>b caf\u00e9\n")


if __name__ == "__main__":
    unittest.main()
