#!/usr/bin/env python3
"""Test everything again after a change, and make one web page that shows every result.

Purpose:
    Runs every unit test in the project, then every practice step that needs no person, against the real programs.
    It lists the steps only the owner can do. A step that is skipped, blocked or waiting never counts as a pass.

Usage Examples:
    python3 scripts/regression.py --folder docs/results/rehearsal
    python3 scripts/regression.py --quick --folder docs/results/rehearsal    (unit tests only)

Key Input Dependencies:
    - The project that holds --folder. Its tests/ folder and each skill's tests/ folder are found through git
    - scripts/progress.py and assets/stages.json: the practice steps. Live results are recorded there as usual
    - scripts/regression_report.py: makes the page
    - The trial VM must be running for the join steps. Otherwise they show as not tested

Output:
    results.json and report.html in the project's temp/regression folder, which git ignores.
    Exit code 0 when everything passed, 1 when something failed, 3 when something wasn't tested.

Key Functions:
    Recorder.__init__() - Start with no checks.
    Recorder.startTest() - Remember that this test has not failed yet.
    Recorder.note() - Record one test's result.
    Recorder.addSuccess() - Record a pass, unless part of the test failed.
    Recorder.addFailure() - Record a failed test.
    Recorder.addError() - Record a test that crashed.
    Recorder.addSkip() - Record a skipped test as not tested.
    Recorder.addSubTest() - Record a failure inside a test that has several cases.
    run_folder() - Run one tests folder in this process and print its results as JSON.
    unit_name() - Name one tests folder.
    unit_version() - Make a short code for the files a tests folder covers.
    log_units() - Remember the results of the unit tests.
    log_full() - Remember how a full run ended.
    last_full() - Say when the last full run was, and whether to run it again.
    alone() - Say whether a step runs without a person.
    project() - Find the project's folder.
    save() - Save the results and make the page.
    part() - Make one part of the report.
    _run_unit() - Run one tests folder under a chosen Python interpreter and optional filter.
    unit_part() - Run one tests folder in a process of its own.
    read_lines() - Turn a live test's printed lines into checks.
    live_part() - Run one practice step.
    owner_part() - Say whether a step that wasn't run now still counts.
    test_folders() - Find every tests folder in the project.
    about() - Describe what was tested, without names or addresses.
    collect() - Run every part and return them in order.
    main() - Run everything, save the results and make the page.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import progress  # noqa: E402
import regression_report  # noqa: E402
import results_log  # noqa: E402

MARK = "REGRESSION-RESULTS "
STATES = {"WORKS": "passed", "OK": "passed", "NOT WORKING": "failed", "BLOCKED": "failed", "NOT TESTED": "untested",
          "TO DO": "untested", "INFO": "info"}
FULL = "Full regression"
UNIT, LIVE, OWNER = "Unit tests", "Live tests with the real programs", "Tests only you can do"
BRAIN_VENV_PYTHON = Path.home() / "Library" / "Application Support" / "secure-agent-host" / "brain-venv" / "bin" / "python"


# unittest's own printed output is hard to read back safely, so results are collected here instead.
class Recorder(unittest.TestResult):
    """Collect each test's result with the sentence that says what it proves."""

    def __init__(self) -> None:
        """Start with no checks."""
        super().__init__()
        self.checks: list[dict] = []
        self.broken = False

    def startTest(self, test: unittest.TestCase) -> None:
        """Remember that this test has not failed yet.

        Args:
            test: The test about to run.
        """
        super().startTest(test)
        self.broken = False

    def note(self, test: unittest.TestCase, state: str, more: str = "") -> None:
        """Record one test's result.

        Args:
            test: The test that ran.
            state: "passed", "failed" or "untested".
            more: The end of the error, if there is one.
        """
        self.checks.append({"state": state, "text": (test.shortDescription() or test.id()) + (f"\n{more[-1500:]}" if more else "")})

    def addSuccess(self, test: unittest.TestCase) -> None:
        """Record a pass, unless part of the test failed.

        Args:
            test: The test that finished.
        """
        if not self.broken:
            self.note(test, "passed")

    def addFailure(self, test: unittest.TestCase, err: tuple) -> None:
        """Record a failed test.

        Args:
            test: The test that failed.
            err: The error's type, value and traceback.
        """
        super().addFailure(test, err)
        self.note(test, "failed", self.failures[-1][1])

    def addError(self, test: unittest.TestCase, err: tuple) -> None:
        """Record a test that crashed.

        Args:
            test: The test that crashed.
            err: The error's type, value and traceback.
        """
        super().addError(test, err)
        self.note(test, "failed", self.errors[-1][1])

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        """Record a skipped test as not tested.

        Args:
            test: The test that was skipped.
            reason: Why it was skipped.
        """
        self.note(test, "untested", reason)

    def addSubTest(self, test: unittest.TestCase, subtest: unittest.TestCase, err: tuple | None) -> None:
        """Record a failure inside a test that has several cases.

        Args:
            test: The whole test.
            subtest: The case that finished.
            err: The error's type, value and traceback, or None when the case passed.
        """
        super().addSubTest(test, subtest, err)
        if err:
            self.broken = True
            self.note(test, "failed", f"{subtest}: {err[1]}")


def run_folder(pattern: str = "") -> int:
    """Run the tests folder here in this process and print its results as JSON.

    Args:
        pattern: Optional substring filter matched like unittest -k.

    Returns:
        Always 0. The results say what passed.
    """
    recorder = Recorder()
    loader = unittest.TestLoader()
    if pattern:
        loader.testNamePatterns = [f"*{pattern}*"]
    loader.discover("tests").run(recorder)
    print("\n" + MARK + json.dumps(recorder.checks), flush=True)
    return 0


def part(group: str, name: str, checks: list[dict], began: float = 0) -> dict:
    """Make one part of the report.

    Args:
        group: The heading it belongs under.
        name: What was tested.
        checks: The results.
        began: When it started, in seconds, or 0 when nothing ran.

    Returns:
        The part, with how long it took.
    """
    return {"group": group, "name": name, "checks": checks, "seconds": time.time() - began if began else 0}


def unit_name(folder: Path, root: Path) -> str:
    """Name one tests folder.

    Args:
        folder: The folder that holds tests/.
        root: The project's folder.

    Returns:
        The name used in the report and the log.
    """
    return "The project" if folder == root else f"Skill: {folder.name}"


# The project's own tests read every script, so a change to any of them counts.
def unit_version(folder: Path, root: Path) -> str:
    """Make a short code for the files a tests folder covers.

    Args:
        folder: The folder that holds tests/.
        root: The project's folder.

    Returns:
        Twelve characters that change when one of those files changes, or "" outside a git project.
    """
    names = ["*.py", "*.sh", "*.mermaid", "*.svg", "*.json", "agent/Containerfile", ":!docs/results/rehearsal/progress.*"] if folder == root else ["."]
    done = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", *names], cwd=folder, capture_output=True, text=True)
    if done.returncode:
        return ""
    code = hashlib.sha256()
    for name in sorted(set(done.stdout.splitlines())):
        if (folder / name).is_file():
            code.update(name.encode() + b"\0" + hashlib.sha256((folder / name).read_bytes()).digest())
    return code.hexdigest()[:12]


def log_units(parts: list[dict], folder: Path) -> None:
    """Remember the results of the unit tests.

    Args:
        parts: Any report parts. Only unit tests that passed or failed are logged.
        folder: The folder with the log.
    """
    for each in parts:
        state = regression_report.part_state(each)
        if each.get("version") and state in ("passed", "failed"):
            results_log.record(folder, each["name"], state, each["version"], progress.computer(), progress.saved(folder))


# Parts that aren't built can't be tested, so they don't stop a full run from passing. The page still lists them.
def log_full(parts: list[dict], version: str, folder: Path) -> str:
    """Remember how a full run ended.

    Args:
        parts: Every part of the report.
        version: The short code for the project's scripts, read before the run.
        folder: The folder with the log.

    Returns:
        "passed" when every built part passed, "failed" when one failed, otherwise "incomplete".
    """
    states = {regression_report.part_state(each) for each in parts if any(c["state"] != "info" for c in each["checks"])}
    result = "failed" if "failed" in states else "passed" if states == {"passed"} else "incomplete"
    results_log.record(folder, FULL, result, version, progress.computer(), progress.saved(folder))
    return result


def last_full(root: Path, folder: Path) -> str:
    """Say when the last full run was, and whether to run it again.

    Args:
        root: The project's folder.
        folder: The folder with the log.

    Returns:
        One line for the owner or an assistant.
    """
    known = results_log.read(folder).get(FULL)
    if not known:
        return f"{FULL}: never run. Run it now."
    passed = (known["last_passed"] or {}).get("date", "never")
    why = results_log.why(known, unit_version(root, root), progress.computer())
    return f"{FULL}: last run {known['last_run']}, {known['last_result']}. Last passed {passed}. " + (f"Run it again: {why}." if why else "Nothing has changed since.")


def alone(name: str) -> bool:
    """Say whether a step runs without a person.

    Args:
        name: The step's name.

    Returns:
        True when its test is built and asks nothing.
    """
    stage = progress.STAGES[name]
    return bool(stage["test"] and (stage["who"] == "assistant" or stage.get("unattended")))


def _run_unit(python_exe: str, folder: Path, pattern: str = "") -> tuple[list[dict], str]:
    """Run a tests folder in a subprocess and parse its JSON check results.

    Args:
        python_exe: Python interpreter path to run.
        folder: The folder that holds tests/.
        pattern: Optional -k style test name filter.

    Returns:
        Tuple of (parsed checks list, trailing output text).
    """
    cmd = [python_exe, str(Path(__file__).resolve()), "_unit", *([pattern] if pattern else [])]
    try:
        done = subprocess.run(cmd, cwd=folder, text=True, timeout=300, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        found = [line for line in done.stdout.splitlines() if line.startswith(MARK)]
        return (json.loads(found[-1][len(MARK):]) if found else []), done.stdout[-1500:]
    except subprocess.TimeoutExpired:
        return [], "It took longer than 5 minutes."


# A process of its own, so one skill's tests can't disturb another's.
def unit_part(folder: Path, root: Path) -> dict:
    """Run one tests folder in a process of its own.

    Args:
        folder: The folder that holds tests/.
        root: The project's folder.

    Returns:
        The part. A crash, a timeout or an empty folder is a failure, never a pass.
    """
    began, name, version = time.time(), unit_name(folder, root), unit_version(folder, root)
    checks, text = _run_unit(sys.executable, folder)
    if checks and folder.name == "managing-hermes-knowledge" and BRAIN_VENV_PYTHON.is_file():
        onnx_checks, onnx_text = _run_unit(str(BRAIN_VENV_PYTHON), folder, "onnx_runtime_exception")
        if onnx_checks:
            checks = [c for c in checks if not (c["state"] == "untested" and "onnxruntime not installed" in c["text"])] + onnx_checks
        else:
            checks.append({"state": "failed", "text": f"ONNX Runtime check gave no result.\n{onnx_text}"})
    return {**part(UNIT, name, checks or [{"state": "failed", "text": f"No test gave a result.\n{text}"}], began), "version": version}


def read_lines(text: str) -> list[dict]:
    """Turn a live test's printed lines into checks.

    Args:
        text: Everything the test printed.

    Returns:
        One check for each line that starts with a known word. Other lines are left out.
    """
    checks = []
    for line in text.splitlines():
        word = line[:12].strip() if line[:12].strip() in STATES else line[:9].strip()
        if word in STATES:
            checks.append({"state": STATES[word], "text": line[len(word):].strip().replace(str(Path.home()), "~")})
    return checks


# The step's own verdict is added last, so a step can't look passed because its lines weren't recognised.
def live_part(name: str, folder: Path) -> dict:
    """Run one practice step.

    Args:
        name: The step's name.
        folder: The folder with progress.json.

    Returns:
        The part. Nobody can answer a question here, so a test that asks one says no to itself.
    """
    began = time.time()
    try:
        done = subprocess.run([sys.executable, str(HERE / "progress.py"), "test", name, "--folder", str(folder)], text=True, timeout=600,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        code, text = done.returncode, done.stdout
    except subprocess.TimeoutExpired:
        code, text = 1, "It took longer than 10 minutes."
    stopped = [line for line in text.splitlines() if line.startswith("Stop:")]
    checks = read_lines(text)
    if stopped and not any(c["state"] == "failed" for c in checks):
        checks = [{"state": "untested", "text": stopped[-1]}]
    else:
        state = {0: "passed", 3: "untested"}.get(code, "failed")
        checks.append({"state": state, "text": "The whole step" + ("" if state == "passed" else f"\n{text[-1500:]}")})
    return part(LIVE, progress.STAGES[name]["title"], checks, began)


# An old pass isn't enough: progress.py drops it when the computer, the test, a script or an earlier step changed.
def owner_part(name: str, folder: Path) -> dict:
    """Say whether a step that wasn't run now still counts.

    Args:
        name: The step's name.
        folder: The folder with progress.json.

    Returns:
        The part: an earlier pass that still counts, the command to run, or a note that it isn't built.
    """
    state = progress.load(folder)
    stage, result = progress.STAGES[name], state.get(name)
    if not stage["test"]:
        check = {"state": "info", "text": "Not built yet, so nothing was tested."}
    elif result and not progress.outdated(name, state, folder):
        check = {"state": result["result"], "text": f"Tested on {result['date']}, and nothing it covers has changed since."}
    else:
        why = "a part under it changed after it passed" if result else progress.uncounted(folder).get(name)
        check = {"state": "untested", "text": (f"The old result doesn't count: {why}.\n" if why else "")
                 + f"To run it, start choose_tests.py in Terminal and tick it, or run progress.py test {name}."}
    return part(LIVE if alone(name) else OWNER, stage["title"], [check])


def test_folders(root: Path) -> list[Path]:
    """Find every tests folder in the project.

    Args:
        root: The project's folder.

    Returns:
        The folders that hold a tests/ folder with test files that git tracks or would track.
    """
    done = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "*tests/test_*.py"], cwd=root, check=True,
                          capture_output=True, text=True)
    return sorted({(root / name).parents[1] for name in done.stdout.splitlines() if (root / name).is_file()})


# It says when files aren't saved in git, because then the version alone doesn't say what was tested.
def about(root: Path) -> str:
    """Describe what was tested, without names or addresses.

    Args:
        root: The project's folder.

    Returns:
        One sentence with the date, the version in git and the macOS version.
    """
    def git(*args: str) -> str:
        """Return a git command's output.

        Args:
            *args: The git command's words.

        Returns:
            Its output with spaces trimmed.
        """
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True).stdout.strip()
    changed = len(git("status", "--porcelain").splitlines())
    return (f"Tested {time.strftime('%Y-%m-%d %H:%M')} on macOS {platform.mac_ver()[0]}, version {git('rev-parse', '--short', 'HEAD')}"
            + (f" plus {changed} changed files that aren't saved in git yet." if changed else "."))


# Live steps share one VM and one record, so they run one at a time. The unit tests touch neither, so they run alongside.
def collect(root: Path, folder: Path, quick: bool) -> list[dict]:
    """Run every part and return them in order.

    Args:
        root: The project's folder.
        folder: The folder with progress.json.
        quick: True to run only the unit tests.

    Returns:
        Every part. A quick run lists the live tests as not tested.
    """
    live = [part(LIVE, "All live tests", [{"state": "untested", "text": "Left out, because this was a quick run."}])] if quick else []
    with ThreadPoolExecutor(4) as pool:
        units = [pool.submit(unit_part, each, root) for each in test_folders(root)]
        for name in [] if quick else filter(alone, progress.STAGES):
            print(f"Testing: {progress.STAGES[name]['title']}", flush=True)
            live.append(live_part(name, folder))
        parts = [unit.result() for unit in units]
    if not parts:
        parts = [part(UNIT, "The project", [{"state": "failed", "text": "No tests were found."}])]
    return parts + live + [owner_part(n, folder) for n in progress.STAGES if not alone(n)]


def project(folder: Path) -> Path:
    """Find the project's folder.

    Args:
        folder: The folder with progress.json.

    Returns:
        The top folder of its git repository.
    """
    done = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=folder, check=True, capture_output=True, text=True)
    return Path(done.stdout.strip())


def save(root: Path, parts: list[dict], quick: bool) -> tuple[str, str, Path]:
    """Save the results and make the page.

    Args:
        root: The project's folder.
        parts: Every part of the report.
        quick: Whether the live tests were left out.

    Returns:
        The state, the headline and the page's path.
    """
    results = {"about": about(root), "quick": quick, "parts": parts}
    output = root / "temp/regression/results.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=1))
    state, headline, _ = regression_report.verdict(results)
    return state, headline, regression_report.write(output)


# The unit tests come back into this same file through _unit, one process for each folder.
def main() -> int:
    """Run everything, save the results and make the page.

    Returns:
        0 when everything passed, 1 when something failed, 3 when something wasn't tested.
    """
    if len(sys.argv) >= 2 and sys.argv[1] == "_unit":
        return run_folder(sys.argv[2] if len(sys.argv) > 2 else "")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0])
    parser.add_argument("--folder", type=Path, help="folder with progress.json, if it can't be found from here")
    parser.add_argument("--quick", action="store_true", help="unit tests only, about 20 seconds")
    args = parser.parse_args()
    folder = progress.find_folder(args.folder)
    root = project(folder)
    print("Running every unit test in the background...", flush=True)
    version = unit_version(root, root)
    parts = collect(root, folder, args.quick)
    log_units(parts, folder)
    if not args.quick:
        log_full(parts, version, folder)
    state, headline, page = save(root, parts, args.quick)
    for each in parts:
        print(f"{regression_report.WORDS[regression_report.part_state(each)] if any(c['state'] != 'info' for c in each['checks']) else 'Not built':<11} {each['name']}")
    print(f"\n{headline}.\nReport: {page}\n{last_full(root, folder)}")
    return {"passed": 0, "failed": 1, "untested": 3}[state]


if __name__ == "__main__":
    sys.exit(main())
