"""Nothing long or odd can reach the test log.

Purpose:
    Checks scores.py, which puts short scores in a log that goes to GitHub.

Usage Examples:
    python3 tests/test_scores.py                    run these tests alone
    python3 -m unittest discover -s tests           run every test in this skill

Key Input Dependencies:
    - scripts/scores.py
    - Python standard library only

Key Functions:
    ScoresTest.test_only_short_plain_scores_are_kept() - Checks what is kept, refused and ignored.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scores  # noqa: E402


# The log is public once the project is, so this is the last check before a score is written.
class ScoresTest(unittest.TestCase):
    """The scores in the test log."""

    # An address, a path or an agent's own words must never fit.
    def test_only_short_plain_scores_are_kept(self) -> None:
        """Checks what is kept, refused and ignored."""
        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp, "details")
            with mock.patch.dict(os.environ, {"STEP_DETAILS": ""}):
                scores.keep("job 1", "3 of 3 right")
            self.assertEqual(scores.read(notes), {})
            with mock.patch.dict(os.environ, {"STEP_DETAILS": str(notes)}):
                scores.keep("job 1", "3 of 3 right")
                for bad in ("a.example", "/Users/x", "line\nline", "x" * 101, ""):
                    self.assertRaises(ValueError, scores.keep, "job 1", bad)
            self.assertEqual(scores.read(notes), {"job 1": "3 of 3 right"})


if __name__ == "__main__":
    unittest.main()
