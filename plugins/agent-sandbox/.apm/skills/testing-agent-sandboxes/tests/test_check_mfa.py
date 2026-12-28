#!/usr/bin/env python3
"""Check how the MFA test judges the owner's answers. Runs no sign-in.

Purpose:
    Checks that MFA now or recently passes, that never fails, and that a stray Return decides nothing.

Usage Examples:
    python3 -m unittest tests/test_check_mfa.py

Key Input Dependencies:
    - scripts/check_mfa.py, with pretend answers

Key Functions:
    MfaTest.test_the_answers() - Checks each set of answers.
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_mfa  # noqa: E402


class MfaTest(unittest.TestCase):
    """Check the judgement."""

    def test_the_answers(self) -> None:
        """Checks each set of answers."""
        for answers, want in ((["y"], 0), (["n", "y"], 0), (["n", "n"], 1), (["", "n", "", "n"], 1)):
            with self.subTest(answers=answers), mock.patch("builtins.input", side_effect=answers), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(check_mfa.judge(), want)


if __name__ == "__main__":
    unittest.main()
