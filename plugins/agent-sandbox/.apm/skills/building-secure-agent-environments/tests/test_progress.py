"""Rehearse the checklist: fresh, out of order, failed, not tested and stale. Runs no real tests.

Purpose:
    Checks progress.py's rules with pretend test results: steps run in order, a failure undoes the steps built on it,
    a "not tested" result records nothing, a shared diagram box is green only when all its steps passed, and the
    guide stops at a failure and refuses to run without a person.

Usage Examples:
    python3 tests/test_progress.py                  run these tests alone
    python3 -m unittest discover -s tests           run every test in this skill

Key Input Dependencies:
    - scripts/progress.py, loaded by path for each test, so every test starts from a fresh copy
    - assets/stages.json, read through progress.py
    - A temporary folder with a small progress.svg, made by each test and deleted afterwards
    - Python standard library only: importlib.util, tempfile, unittest, pathlib, unittest.mock

Key Functions:
    ProgressTest.setUp() - Load a fresh copy of progress.py and make a temporary folder with a small diagram.
    ProgressTest.step() - Run one step with a pretend test result, without drawing the picture.
    ProgressTest.diagram() - Return the text of the temporary progress.svg.
    ProgressTest.test_order_is_enforced() - Checks that a step can't run before the ones it needs, and that a pass colours the diagram.
    ProgressTest.test_unbuilt_step_cannot_pass() - Checks that a step with no test yet can't be run.
    ProgressTest.test_failure_is_red_and_undoes_later_steps() - Checks that a failed step turns red and removes the results of the steps built on it.
    ProgressTest.test_not_tested_records_nothing() - Checks that exit codes other than 0 or 1 record nothing.
    ProgressTest.test_shared_box_is_green_only_when_both_sign_in_tests_pass() - Checks that a box shared by two steps is green only when both have passed.
    ProgressTest.walk() - Walk through the guide with pretend test results and answers.
    ProgressTest.test_guide_from_fresh_to_the_last_built_step() - Checks that the guide runs every step it can, in order, and records the results.
    ProgressTest.test_guide_resumes_after_stopping() - Checks that a guide stopped with q starts again from the same step.
    ProgressTest.test_guide_stops_at_a_failure() - Checks that the guide stops at the first failed step and returns 1.
    ProgressTest.test_guide_refuses_without_a_person() - Checks that the guide exits when no person is at a Terminal.
    ProgressTest.test_an_older_pass_is_flagged() - Checks that a pass is flagged when a step under it was tested again later.
    ProgressTest.test_changed_clears_the_step_and_all_that_rely_on_it() - Checks that a changed part and everything built on it must be tested again.
    ProgressTest.test_a_result_counts_only_here_and_until_the_code_changes() - Checks that another computer's result, or an old test's, isn't counted.
    ProgressTest.test_a_change_in_an_imported_script_counts() - Checks that both ways of importing a script make its changes count.
    ProgressTest.test_works_without_a_diagram() - Checks that results are kept in a folder with no progress.svg.
    ProgressTest.test_a_missing_test_is_explained() - Checks that a test from another project is named when it isn't there.
    ProgressTest.test_steps_have_no_loops_or_typos() - Checks that no step needs itself and every required step exists.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "scripts" / "progress.py"


# Each test loads a new copy of progress.py, so a change made by one test can't leak into the next.
class ProgressTest(unittest.TestCase):
    """Rehearses progress.py's checklist with pretend test results, so no real test runs."""

    # The record of phases is moved into the temporary folder, so a test can never clear the owner's own.
    def setUp(self) -> None:
        """Load a fresh copy of progress.py and make a temporary folder with a small diagram."""
        spec = importlib.util.spec_from_file_location("progress", SCRIPT)
        self.p = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.p)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "progress.svg").write_text("<style>\n" + self.p.MARK + "  </style>\n<g/>")
        self.p.STAGES["join1"]["test"] = ["report.py"]  # any file that exists, because the run itself is pretend
        record = mock.patch.object(self.p.phases, "RECORD", self.folder / "phases.json")  # never the owner's own record
        record.start()
        self.addCleanup(record.stop)
        self.p.computer = lambda: "this-one"

    def step(self, name: str, code: int) -> dict:
        """Run a step with a pretend test result, without rendering.

        Args:
            name: The step to run.
            code: The pretend exit code of its test: 0 passed, 1 failed, 2 or 3 not tested.

        Returns:
            The saved results after the step ran.
        """
        with mock.patch.object(self.p.subprocess, "run", return_value=mock.Mock(returncode=code)), \
                mock.patch("builtins.print"):
            self.p.run_test(name, self.folder, self.p.load(self.folder))
        return self.p.load(self.folder)

    def diagram(self) -> str:
        """Return the text of the temporary progress.svg.

        Returns:
            The whole SVG file as text.
        """
        return (self.folder / "progress.svg").read_text()

    def test_order_is_enforced(self) -> None:
        """Checks that a step can't run before the ones it needs, and that a pass colours the diagram."""
        with self.assertRaises(SystemExit):
            self.step("vm", 0)
        self.step("ready", 0)
        self.step("account", 0)
        self.assertEqual(self.step("vm", 0)["vm"]["result"], "passed")
        self.assertIn("#VM rect, #GATE rect { fill: #2e9e4f", self.diagram())
        self.assertIn("#a2 { stroke: #2e9e4f", self.diagram())
        self.assertTrue(self.diagram().endswith("  </style>\n<g/>"))

    def test_unbuilt_step_cannot_pass(self) -> None:
        """Checks that a step with no test yet can't be run."""
        with self.assertRaises(SystemExit):
            self.step("join4", 0)

    def test_failure_is_red_and_undoes_later_steps(self) -> None:
        """Checks that a failed step turns red and removes the results of the steps built on it."""
        for name in ("ready", "account", "vm", "join1"):
            self.step(name, 0)
        state = self.step("vm", 1)
        self.assertEqual(state["vm"]["result"], "failed")
        self.assertNotIn("join1", state)
        self.assertRegex(self.diagram(), r"#K5 rect, #VM rect, #GATE rect { fill: #c0392b")

    def test_not_tested_records_nothing(self) -> None:
        """Checks that exit codes other than 0 or 1 record nothing."""
        self.assertEqual(self.step("model", 3), {})
        self.assertEqual(self.step("model", 2), {})

    def test_shared_box_is_green_only_when_both_sign_in_tests_pass(self) -> None:
        """Checks that a box shared by two steps is green only when both have passed."""
        for state, group in (({"signin": "passed"}, "built"), ({"signin": "passed", "refused": "passed"}, "works"),
                             ({"signin": "passed", "refused": "failed"}, "failed")):
            with mock.patch.object(self.p.subprocess, "run"), mock.patch("builtins.print"):
                self.p.draw(self.folder, {name: {"result": result} for name, result in state.items()})
            line = [x for x in (self.folder / "progress.svg").read_text().splitlines() if "#SIGNIN rect" in x]
            self.assertEqual(len(line), 1)
            self.assertIn("fill: " + self.p.COLOURS[group][0], line[0], state)

    # Patches the test runner and the owner's answers, so the guide runs with no real test and no real input.
    def walk(self, codes: list[int], answers: list[str]) -> tuple[int, list[str], dict]:
        """Walk through the guide with pretend test results and answers.

        Args:
            codes: The pretend exit codes of the tests, in the order they run.
            answers: The owner's answers to each prompt, in order.

        Returns:
            A tuple of the guide's exit code, the list of commands that ran, and the saved results.
        """
        self.p.STAGES["join1"]["test"] = None
        self.p.STAGES["checker"]["test"] = self.p.STAGES["signin"]["test"] = self.p.STAGES["stop"]["test"] = None
        for name in ("work", "guard", "tunnel"):
            self.p.STAGES[name]["test"] = None
        runs = iter(codes)
        ran = []

        def fake(command: list[str], **_: object) -> mock.Mock:
            """Stand in for subprocess.run: Chrome always succeeds, and a test returns the next pretend code.

            Args:
                command: The command that would have run.
                **_: Other keyword arguments to subprocess.run, which are ignored.

            Returns:
                A mock with the exit code to report.
            """
            if command[0] == self.p.CHROME:
                return mock.Mock(returncode=0)
            ran.append(" ".join(Path(part).name for part in command[1:]))
            return mock.Mock(returncode=0 if command[-1] in ("trial", "create-account") else next(runs))
        with mock.patch.object(self.p.subprocess, "run", fake), mock.patch("builtins.print"), \
                mock.patch("builtins.input", side_effect=answers), \
                mock.patch.object(self.p.sys.stdin, "isatty", return_value=True, create=True):
            code = self.p.guide(self.folder, self.p.load(self.folder))
        return code, ran, self.p.load(self.folder)

    def test_guide_from_fresh_to_the_last_built_step(self) -> None:
        """Checks that the guide runs every step it can, in order, and records the results."""
        # ready, account (missing, then made), vm (no trial, then done), model
        code, ran, state = self.walk([0, 3, 0, 3, 0, 0], ["", "", "", "", ""])
        self.assertEqual(code, 0)
        self.assertEqual(set(state), {"ready", "account", "vm", "model"})
        self.assertEqual(ran.count("trial_vm.py trial"), 1)

    def test_guide_resumes_after_stopping(self) -> None:
        """Checks that a guide stopped with q starts again from the same step."""
        self.walk([0], ["", "q"])
        code, ran, _ = self.walk([0], ["", "q"])
        self.assertEqual(ran, ["trial_vm.py account"])

    def test_guide_stops_at_a_failure(self) -> None:
        """Checks that the guide stops at the first failed step and returns 1."""
        code, ran, state = self.walk([1], [""])
        self.assertEqual((code, len(ran), state["ready"]["result"]), (1, 1, "failed"))

    def test_guide_refuses_without_a_person(self) -> None:
        """Checks that the guide exits when no person is at a Terminal."""
        with mock.patch.object(self.p.sys.stdin, "isatty", return_value=False, create=True), \
                self.assertRaises(SystemExit):
            self.p.guide(self.folder, {})

    # The log decides whether the later run was of different code.
    def test_an_older_pass_is_flagged(self) -> None:
        """Checks that a pass is flagged when a step under it was tested again later, but not when it was the same code."""
        state = {n: {"result": "passed", "date": "2026-01-02 10:00"} for n in self.p.STAGES}
        self.assertTrue(self.p.complete(state))
        state["vm"]["date"] = "2026-01-02 10:01"
        self.assertEqual(self.p.outdated("join3", state), ["vm"])
        self.assertEqual(self.p.outdated("model", state), [])
        self.assertFalse(self.p.complete(state))
        self.assertIn("Test them again: stop, join1", self.p.finished(state))
        run = {"test": "vm", "result": "passed", "date": "2026-01-02 10:00", "computer": "mac", "version": "a"}
        for version, same in (("a", True), ("b", False)):
            with self.subTest(version=version):
                again = {**run, "date": "2026-01-02 10:01", "version": version}
                (self.folder / "test-log.jsonl").write_text(json.dumps(run) + "\n" + json.dumps(again) + "\n")
                self.assertEqual(self.p.complete(state, self.folder), same)

    def test_changed_clears_the_step_and_all_that_rely_on_it(self) -> None:
        """Checks that a changed part and everything built on it must be tested again, and that practice is reopened."""
        state = {n: {"result": "passed", "date": "2026-01-02"} for n in ("ready", "account", "vm", "join1", "model")}
        self.p.phases.save({"practice": "2026-01-03", "choose": "2026-01-01"})
        with mock.patch("builtins.print"), mock.patch.object(self.p.subprocess, "run"):
            self.p.changed("vm", self.folder, state)
        self.assertEqual(set(self.p.saved(self.folder)), {"ready", "account", "model"})
        self.assertEqual(self.p.phases.load(), {"choose": "2026-01-01"})

    # A stand-in test file is used, so its code can be changed.
    def test_a_result_counts_only_here_and_until_the_code_changes(self) -> None:
        """Checks that a result from another computer, or from before the test changed, has to be made again."""
        script = self.folder / "made_up_test.py"
        script.write_text('"""Words."""\nx = 1\n')
        self.p.STAGES["ready"]["test"] = [str(script)]
        self.assertIn("ready", self.step("ready", 0))
        script.write_text('"""Other words."""\n# a comment\nx = 1\n')
        self.assertIn("ready", self.p.load(self.folder))
        script.write_text("x = 2\n")
        self.assertEqual((self.p.load(self.folder), list(self.p.uncounted(self.folder))), ({}, ["ready"]))
        self.assertIn("ready", self.step("ready", 0))
        self.p.computer = lambda: "another"
        self.assertEqual(self.p.load(self.folder), {})
        self.p.computer = lambda: ""
        self.assertEqual(self.p.load(self.folder), {})
        (self.folder / "progress.json").write_text(json.dumps({"ready": {"result": "passed", "date": "2026-01-01"}}))
        self.p.computer = lambda: "this-one"
        self.assertEqual(self.p.load(self.folder), {})

    def test_a_change_in_an_imported_script_counts(self) -> None:
        """Checks that both ways of importing a script make its changes count."""
        (self.folder / "helper.py").write_text("x = 1\n")
        for line in ("import helper", "from helper import x"):
            (self.folder / "made_up_test.py").write_text(line + "\n")
            self.p.STAGES["ready"]["test"] = [str(self.folder / "made_up_test.py")]
            before = self.p.version("ready", self.folder)
            (self.folder / "helper.py").write_text(f"x = {len(line)}\n")
            self.assertNotEqual(self.p.version("ready", self.folder), before, line)

    def test_works_without_a_diagram(self) -> None:
        """Checks that results are kept in a folder with no progress.svg."""
        (self.folder / "progress.svg").unlink()
        self.assertEqual(self.step("ready", 0)["ready"]["result"], "passed")

    def test_a_missing_test_is_explained(self) -> None:
        """Checks that a test from another project is named when it isn't there, and nothing is recorded."""
        with self.assertRaisesRegex(SystemExit, "test_request_checker.py"):
            self.step("checker", 0)
        self.assertEqual(self.p.load(self.folder), {})
        self.assertTrue(self.p.locate(self.p.STAGES["work"]["test"][0], self.folder).is_file())

    def test_steps_have_no_loops_or_typos(self) -> None:
        """Checks that no step needs itself and every required step exists."""
        for name, stage in self.p.STAGES.items():
            self.assertNotIn(name, self.p.later_steps(name))
            for needed in stage["requires"]:
                self.assertIn(needed, self.p.STAGES)


if __name__ == "__main__":
    unittest.main()
