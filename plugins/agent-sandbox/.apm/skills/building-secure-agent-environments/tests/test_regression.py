#!/usr/bin/env python3
"""Check that the regression run can't show a pass it didn't earn. Runs no live tests.

Purpose:
    Plants failing, crashing, skipped and missing tests, and checks that each one shows in the results and the page.

Usage Examples:
    python3 -m unittest tests/test_regression.py

Key Input Dependencies:
    - scripts/regression.py and scripts/regression_report.py, with pretend step results
    - A temporary folder for the planted tests

Key Functions:
    result() - Make saved results with one part.
    RegressionTest.planted() - Run a planted test file and return its part.
    RegressionTest.test_each_kind_of_result_is_kept() - Checks passes, failures, crashes, failed cases and skips.
    RegressionTest.test_no_result_is_a_failure() - Checks that broken and empty test folders fail.
    RegressionTest.test_live_lines_and_exit_code() - Checks live steps that pass, fail, stop early and print nothing.
    RegressionTest.test_owner_steps() - Checks the owner's steps: passed, out of date and not built.
    RegressionTest.test_the_full_run_is_logged() - Checks what a full run is recorded as, and when to repeat it.
    RegressionTest.test_the_headline_is_honest() - Checks when the page may say that everything passed.
    RegressionTest.test_the_page_escapes_output() - Checks that test output can't become part of the page.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import regression  # noqa: E402
import regression_report  # noqa: E402

PLANTED = '''import unittest
class T(unittest.TestCase):
    def test_a(self):
        """Good."""
    def test_b(self):
        """Bad."""
        self.fail("no")
    def test_c(self):
        """Crash."""
        raise OSError("gone")
    def test_d(self):
        """Cases."""
        for n in (1, 2):
            with self.subTest(n=n):
                self.assertEqual(n, 1)
    @unittest.skip("later")
    def test_e(self):
        """Skipped."""
'''


def result(*states: str, quick: bool = False) -> dict:
    """Make saved results with one part.

    Args:
        *states: The state of each check.
        quick: Whether it was a quick run.

    Returns:
        Results in the form regression.py saves.
    """
    return {"about": "", "quick": quick, "parts": [regression.part("G", "N", [{"state": s, "text": "x"} for s in states])]}


# Each test plants something bad, because a run that only ever sees good results proves nothing.
class RegressionTest(unittest.TestCase):
    """Plant bad results and check that they show."""

    def planted(self, text: str | None) -> dict:
        """Run a planted test file and return its part.

        Args:
            text: The test file's text, or None for an empty folder.

        Returns:
            The part of the report for that folder.
        """
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "tests").mkdir()
            if text is not None:
                (Path(tmp) / "tests/test_planted.py").write_text(text)
            return regression.unit_part(Path(tmp), Path("/"))

    def test_each_kind_of_result_is_kept(self) -> None:
        """Checks passes, failures, crashes, failed cases and skips."""
        checks = self.planted(PLANTED)["checks"]
        self.assertEqual([(c["state"], c["text"].splitlines()[0]) for c in checks],
                         [("passed", "Good."), ("failed", "Bad."), ("failed", "Crash."), ("failed", "Cases."), ("untested", "Skipped.")])

    def test_no_result_is_a_failure(self) -> None:
        """Checks that broken and empty test folders fail."""
        for text in (None, "this is not python", "import os\nos._exit(0)\n"):
            with self.subTest(text=text):
                self.assertEqual(regression_report.part_state(self.planted(text)), "failed")

    # The exit code decides, so a step that prints only good lines and then crashes still fails.
    def test_live_lines_and_exit_code(self) -> None:
        """Checks live steps that pass, fail, stop early and print nothing."""
        for text, code, want in (("WORKS       a: b\nINFO        c", 0, "passed"), ("WORKS       a", 1, "failed"),
                                 ("NOT WORKING a", 0, "failed"), ("BLOCKED  port", 1, "failed"), ("OK       chip", 0, "passed"),
                                 ("NOT TESTED  a", 3, "untested"), ("Stop: 'vm' must wait for ready.", 1, "untested"), ("", 9, "failed")):
            with self.subTest(text=text), mock.patch.object(regression.subprocess, "run",
                                                            return_value=subprocess.CompletedProcess([], code, text)):
                self.assertEqual(regression_report.part_state(regression.live_part("model", Path("/x"))), want)

    def test_owner_steps(self) -> None:
        """Checks the owner's steps: passed, out of date and not built."""
        with mock.patch.object(regression.progress, "load", return_value={"signin": {"result": "passed", "date": "2026-01-01"}}), \
                mock.patch.object(regression.progress, "uncounted", return_value={"mfa": "its test changed"}), \
                mock.patch.dict(regression.progress.STAGES["agent"], {"test": None}):
            found = [regression.owner_part(n, Path("/x/y"))["checks"][0] for n in ("signin", "mfa", "agent")]
        self.assertEqual([c["state"] for c in found], ["passed", "untested", "info"])
        self.assertIn("its test changed", found[1]["text"])

    # A failure or a gap must never be logged as a pass, and a change must ask for a new run.
    def test_the_full_run_is_logged(self) -> None:
        """Checks what a full run is recorded as, and when to repeat it."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(regression.progress, "computer", return_value="mac"), \
                mock.patch.object(regression, "unit_version", return_value="v"):
            folder = Path(tmp)
            self.assertIn("never run", regression.last_full(folder, folder))
            unbuilt = result("info")["parts"]
            for states, version, want, words in ((("passed",), "v", "passed", "Nothing has changed"), (("passed",), "old", "passed", "changed since"),
                                                 (("passed", "untested"), "v", "incomplete", "incomplete last time"), (("failed",), "v", "failed", "failed last time")):
                with self.subTest(want=want, version=version):
                    self.assertEqual(regression.log_full(result(*states)["parts"] + unbuilt, version, folder), want)
                    self.assertIn(words, regression.last_full(folder, folder))

    def test_the_headline_is_honest(self) -> None:
        """Checks when the page may say that everything passed."""
        for results, want in ((result("passed", "info"), "passed"), (result("passed", "untested"), "untested"),
                              (result("passed", "failed", "untested"), "failed"), (result(), "untested"),
                              (result("passed", quick=True), "untested"), ({"about": "", "quick": False, "parts": []}, "untested")):
            with self.subTest(want=want):
                self.assertEqual(regression_report.verdict(results)[0], want)
                self.assertEqual("Everything passed" in regression_report.page(results), want == "passed")

    def test_the_page_escapes_output(self) -> None:
        """Checks that test output can't become part of the page."""
        results = result("passed")
        results["parts"][0]["checks"][0]["text"] = "<script>$state</script>"
        text = regression_report.page(results)
        self.assertIn("&lt;script&gt;$state", text)
        self.assertNotIn("<script", text)


if __name__ == "__main__":
    unittest.main()
