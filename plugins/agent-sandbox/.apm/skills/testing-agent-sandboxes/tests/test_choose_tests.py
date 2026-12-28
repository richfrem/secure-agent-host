#!/usr/bin/env python3
"""Check the test log, the recommendations and the tick boxes. Runs no live tests.

Purpose:
    Checks that the log keeps the last pass, that each reason to test again is found, and that the keys and the
    walk through the tests do what they say.

Usage Examples:
    python3 -m unittest tests/test_choose_tests.py

Key Input Dependencies:
    - scripts/choose_tests.py, scripts/results_log.py and scripts/progress.py, with pretend results
    - A temporary folder for the log

Key Functions:
    item() - Make one test for the list.
    ChooseTest.setUp() - Make a temporary folder.
    ChooseTest.test_a_failure_keeps_the_last_pass() - Checks the log after a pass and a failure.
    ChooseTest.test_the_log_fills_in_from_progress() - Checks that newer saved results are added and older ones aren't.
    ChooseTest.test_every_reason_to_run_again() - Checks each reason, and that a good pass has none.
    ChooseTest.test_a_repeat_is_not_a_change() - Checks that only a failure or new code counts as a change.
    ChooseTest.test_the_keys() - Checks moving, ticking and the shortcuts.
    ChooseTest.test_the_walk() - Checks skipping, waiting, running and stopping.
    ChooseTest.test_find_folder() - Checks that only one clear match is accepted.
    ChooseTest.test_the_stop_step_is_last() - Checks that the VM is still on for the join steps.
"""
from __future__ import annotations

import contextlib
import curses
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import choose_tests  # noqa: E402
import progress  # noqa: E402
import results_log  # noqa: E402


def item(name: str, why: str = "", path: Path | None = None) -> dict:
    """Make one test for the list.

    Args:
        name: Its name.
        why: The reason to run it.
        path: Its folder, for unit tests.

    Returns:
        A test in the form find_tests() gives.
    """
    return {"id": name, "title": name, "how": "", "path": path, "who": "", "known": {}, "why": why}


# Pretend results only, so these tests never touch the real log.
class ChooseTest(unittest.TestCase):
    """Check the log, the reasons, the keys and the walk."""

    def setUp(self) -> None:
        """Make a temporary folder."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()

    def test_a_failure_keeps_the_last_pass(self) -> None:
        """Checks the log after a pass and a failure."""
        results_log.record(self.folder, "a", "passed", "v1", "mac")
        results_log.record(self.folder, "a", "failed", "v2", "mac")
        known = results_log.read(self.folder)["a"]
        self.assertEqual((known["last_result"], known["last_passed"]["version"]), ("failed", "v1"))

    def test_the_log_fills_in_from_progress(self) -> None:
        """Checks that newer saved results are added and older ones aren't."""
        results_log.record(self.folder, "a", "passed", "v1", "mac")
        old = {"result": "failed", "date": "2020-01-01 10:00"}
        new = {"result": "passed", "date": "2020-01-01 10:00", "computer": "mac", "version": "v"}
        log = results_log.read(self.folder, {"a": old, "b": new})
        self.assertEqual((log["a"]["last_result"], log["b"]["last_passed"]["date"]), ("passed", "2020-01-01 10:00"))

    def test_every_reason_to_run_again(self) -> None:
        """Checks each reason, and that a good pass has none."""
        now = time.strftime("%Y-%m-%d %H:%M")
        good = {"last_result": "passed", "last_passed": {"date": now, "computer": "mac", "version": "v"}}
        old = {"last_result": "passed", "last_passed": {"date": "2020-01-01 10:00", "computer": "mac", "version": "v"}}
        for known, version, computer, want in ((good, "v", "mac", ""), ({}, "v", "mac", "never"), (good, "w", "mac", "changed"),
                                               (good, "v", "other", "another computer"), (good, "v", "", "another computer"),
                                               (old, "v", "mac", "days ago"), ({**good, "last_result": "failed"}, "v", "mac", "failed")):
            with self.subTest(want=want, computer=computer):
                found = results_log.why(known, version, computer)
                self.assertTrue(want in found if want else found == "")

    def test_a_repeat_is_not_a_change(self) -> None:
        """Checks that only a failure or new code counts as a change."""
        for result, version, want in (("passed", "v", False), ("passed", "w", True), ("failed", "v", True)):
            with self.subTest(result=result, version=version):
                lines = [{"test": "a", "result": r, "date": d, "computer": "m", "version": v}
                         for r, d, v in (("passed", "2026-01-01 10:00", "v"), (result, "2026-01-03 10:00", version))]
                (self.folder / results_log.NAME).write_text("".join(results_log.json.dumps(x) + "\n" for x in lines))
                self.assertEqual(results_log.altered(self.folder, "a", "2026-01-02 10:00"), want)
        self.assertTrue(results_log.altered(self.folder, "never", "2026-01-02 10:00"))

    def test_the_keys(self) -> None:
        """Checks moving, ticking and the shortcuts."""
        tests, ticks = [item("a", "failed"), item("b")], {0}
        self.assertEqual([choose_tests.press(k, 0, ticks, tests) for k in (curses.KEY_UP, curses.KEY_DOWN)], [0, 1])
        self.assertEqual(choose_tests.press(curses.KEY_DOWN, 1, ticks, tests), 1)
        for key, want in ((" ", {0, 1}), (" ", {0}), ("a", {0, 1}), ("n", set()), ("r", {0})):
            choose_tests.press(ord(key), 1, ticks, tests)
            self.assertEqual(ticks, want)

    # The step called "refused" waits for signin, which has no result here, so it must be left out and never run.
    def test_the_walk(self) -> None:
        """Checks skipping, waiting, running and stopping."""
        output = io.StringIO()
        with mock.patch("builtins.input", side_effect=["s", "", "q"]), mock.patch.object(choose_tests, "run_step", return_value=1) as run, \
                contextlib.redirect_stdout(output):
            choose_tests.walk([item(n) for n in ("ready", "refused", "checker", "work", "model")], self.folder, self.folder)
        run.assert_called_once_with("checker", self.folder)
        summary = output.getvalue().split("This run:")[1]
        for words in ("skipped", "waiting for signin", "failed"):
            self.assertIn(words, summary)
        self.assertNotIn("passed", summary)

    # One match is accepted, and a second one makes it unclear again.
    def test_find_folder(self) -> None:
        """Checks that only one clear match is accepted."""
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.folder)
        with self.assertRaises(SystemExit):
            progress.find_folder(None)
        for number, name in enumerate(("one two", "three")):
            (self.folder / name).mkdir()
            (self.folder / name / "progress.json").write_text("{}")
            if number:
                with self.assertRaises(SystemExit):
                    progress.find_folder(None)
            else:
                self.assertEqual(progress.find_folder(None), self.folder / name)

    def test_the_stop_step_is_last(self) -> None:
        """Checks that the VM is still on for the join steps."""
        with mock.patch.object(choose_tests.regression, "test_folders", return_value=[]), \
                mock.patch.dict(choose_tests.progress.STAGES["agent"], {"test": None}):
            names = [t["id"] for t in choose_tests.find_tests(self.folder, self.folder)]
        self.assertEqual(names[-1], "stop")
        self.assertNotIn("agent", names)


if __name__ == "__main__":
    unittest.main()
