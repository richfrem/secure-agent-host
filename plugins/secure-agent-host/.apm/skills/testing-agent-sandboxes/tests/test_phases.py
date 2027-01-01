"""Check the phase map and the owner's record: right order, real skills, and no phase confirmed too early.

Purpose:
    Makes sure phases.py lists the phases in the planned order, that only the practice phase has a checklist,
    and that every skill a phase hands over to really exists in the source repository.

Usage Examples:
    python3 tests/test_phases.py                    run these tests alone
    python3 -m unittest discover -s tests           run every test in this skill

Key Input Dependencies:
    - scripts/phases.py and scripts/progress.py, imported from the scripts folder
    - assets/phases.json, read through phases.py
    - The plugins folder three levels above this skill, checked only in the source repository
    - Python standard library only: contextlib, io, sys, tempfile, unittest, unittest.mock, pathlib

Key Functions:
    printed() - Run a function and return what it printed.
    PhasesTest.setUp() - Use a temporary record, never the owner's own.
    PhasesTest.confirm() - Confirm a phase with a pretend answer, and return the record.
    PhasesTest.test_owner_confirms_and_the_record_is_private() - Checks that a clear yes is remembered in a private file, and anything else isn't.
    PhasesTest.test_confirming_too_early_is_refused() - Checks that nobody at a Terminal, an unbuilt phase and a skipped phase are refused.
    PhasesTest.test_reopening_clears_every_phase_that_relies_on_it() - Checks that a change reopens everything after it.
    PhasesTest.test_a_damaged_record_stops() - Checks that a damaged record is never read as confirmed or as empty.
    PhasesTest.test_a_missing_skill_is_named() - Checks that a skill that isn't installed is shown early.
    PhasesTest.test_order_follows_the_plan() - Checks that the phases are in the planned order.
    PhasesTest.test_states_never_claim_a_phase_is_done() - Checks that only the practice phase has a checklist and no phase says it is done.
    PhasesTest.test_every_skill_handed_over_to_exists() - Checks that every skill a phase hands over to has a SKILL.md.
    PhasesTest.test_unbuilt_phase_says_so() - Checks that an unbuilt phase is marked NOT BUILT and a built one is not.
    PhasesTest.test_last_phase_has_nothing_after_it() - Checks that the phase order ends at the last phase.
    PhasesTest.test_checklist_shows_the_map_with_its_own_count() - Checks that the phase map shows the practice step count.
    PhasesTest.test_finishing_practice_points_to_hardening_and_approves_nothing() - Checks that finishing practice names the next phase and approves nothing.
"""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import phases  # noqa: E402
import progress  # noqa: E402


def printed(call: Callable[..., object], *args: object) -> str:
    """Run a function and return what it printed.

    Args:
        call: The function to run.
        *args: The arguments to pass to it.

    Returns:
        Everything the function wrote to standard output.
    """
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        call(*args)
    return out.getvalue()


# Each test reads the real phase map, so a renamed phase or a missing skill fails here first.
class PhasesTest(unittest.TestCase):
    """Tests for the phase map in phases.py, the owner's record and the checklist hand-off."""

    def setUp(self) -> None:
        """Use a temporary record, never the owner's own."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        record = mock.patch.object(phases, "RECORD", self.folder / "private" / "phases.json")
        record.start()
        self.addCleanup(record.stop)

    def confirm(self, name: str, answer: str = "yes", person: bool = True) -> dict:
        """Confirm a phase with a pretend answer, and return the record.

        Args:
            name: The phase to confirm.
            answer: What the owner types.
            person: Whether somebody is at a Terminal.

        Returns:
            The record afterwards.
        """
        with mock.patch("builtins.input", return_value=answer), mock.patch("builtins.print"), \
                mock.patch.object(phases.sys.stdin, "isatty", return_value=person, create=True):
            phases.confirm(name, self.folder)
        return phases.load()

    def test_owner_confirms_and_the_record_is_private(self) -> None:
        """Checks that a clear yes is remembered in a private file, and anything else isn't."""
        self.assertEqual(self.confirm("harden", "y"), {})
        self.assertEqual(list(self.confirm("harden")), ["harden"])
        self.assertEqual(phases.RECORD.stat().st_mode & 0o777, 0o600)
        self.assertIn("[x] 3. ", printed(phases.overview))

    def test_confirming_too_early_is_refused(self) -> None:
        """Checks that nobody at a Terminal, an unbuilt phase, a skipped phase and unfinished practice are all refused."""
        for name, person in (("harden", False), ("build", True), ("work", True), ("practice", True), ("upkeep", True)):
            with self.assertRaises(SystemExit, msg=name):
                self.confirm(name, person=person)
        self.assertEqual(phases.load(), {})

    def test_reopening_clears_every_phase_that_relies_on_it(self) -> None:
        """Checks that a change to the computer reopens the build and everything after it, but not the choices."""
        phases.save({name: "2026-01-01" for name in ("choose", "practice", "harden", "build", "test", "work", "remote")})
        self.assertEqual(phases.reopen("harden"), ["harden", "build", "test", "work", "remote"])
        self.assertEqual(list(phases.load()), ["choose", "practice"])

    def test_a_damaged_record_stops(self) -> None:
        """Checks that a damaged record is never read as confirmed or as empty."""
        phases.save({})
        phases.RECORD.write_text("not json")
        with self.assertRaises(SystemExit):
            phases.load()

    def test_a_missing_skill_is_named(self) -> None:
        """Checks that a skill that isn't installed is shown before the owner gets to it."""
        with mock.patch.object(phases, "installed", return_value=False):
            self.assertIn("hardening-mac-hosts (NOT INSTALLED)", printed(phases.overview))

    def test_order_follows_the_plan(self) -> None:
        """Checks that the phases are in the planned order."""
        self.assertEqual(list(phases.PHASES),
                         ["choose", "practice", "harden", "build", "test", "work", "remote", "upkeep"])

    def test_states_never_claim_a_phase_is_done(self) -> None:
        """Checks that only the practice phase has a checklist and no phase says it is done."""
        for name, phase in phases.PHASES.items():
            self.assertIn(phase["state"], ("checklist", "partly built", "not built"), name)
        self.assertEqual([n for n, p in phases.PHASES.items() if p["state"] == "checklist"], ["practice"])

    def test_every_skill_handed_over_to_exists(self) -> None:
        """Checks that every skill a phase hands over to has a SKILL.md, when run in the source repository."""
        plugins = SKILL.parents[3]
        if not (plugins / "secure-agent-host").is_dir():
            self.skipTest("only the source repository has the whole plugin")
        for phase in phases.PHASES.values():
            if phase["skill"]:
                self.assertTrue(list(plugins.glob(f"*/.apm/skills/{phase['skill']}/SKILL.md")), phase["skill"])

    def test_unbuilt_phase_says_so(self) -> None:
        """Checks that an unbuilt phase is marked NOT BUILT and a built one is not."""
        self.assertIn("NOT BUILT", printed(phases.describe, "build"))
        self.assertNotIn("NOT BUILT", printed(phases.describe, "harden"))

    def test_last_phase_has_nothing_after_it(self) -> None:
        """Checks that the phase order ends at the last phase."""
        self.assertEqual(phases.after("practice"), "harden")
        self.assertIsNone(phases.after("upkeep"))

    def test_checklist_shows_the_map_with_its_own_count(self) -> None:
        """Checks that the phase map shows the practice step count."""
        text = printed(progress.show, {"ready": {"result": "passed"}, "vm": {"result": "failed"}})
        self.assertIn(f"1 of {len(progress.STAGES)} steps passed", text)

    def test_finishing_practice_points_to_hardening_and_approves_nothing(self) -> None:
        """Checks that finishing practice names the next phase and approves nothing."""
        text = progress.finished({n: {"result": "passed"} for n in progress.STAGES})
        self.assertIn("phases.py harden", text)
        self.assertIn("doesn't approve", text)


if __name__ == "__main__":
    unittest.main()
