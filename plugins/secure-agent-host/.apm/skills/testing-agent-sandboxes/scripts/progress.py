#!/usr/bin/env python3
"""Checklist for the practice run, one phase of phases.py. A step passes only when its test passes, in order.

  progress.py show                 print the checklist and what comes next (default)
  progress.py guide                walk the owner through every open step, in Terminal
  progress.py next                 say what to do next, for an assistant
  progress.py test STEP            run a step's test, record the result, update the diagram
  progress.py changed STEP         after changing a part: clear its result and every result built on it
  progress.py draw                 make the picture again after editing progress.svg

A result counts only on the computer that made it, and only until the test or the script it checks changes.
Results are kept in progress.json, in the folder given with --folder. If progress.svg is there too, it is coloured to match.
Never edit progress.json by hand. Uses only the Python standard library.

Purpose:
    Keeps the practice run in order: each step runs its own test, and a step passes only when that test passes.
    It records the result in progress.json and recolours the steps in progress.svg to match.

Usage Examples:
    python3 scripts/progress.py show --folder "../../../../../docs/results/rehearsal"
    python3 scripts/progress.py guide --folder "../../../../../docs/results/rehearsal"
    python3 scripts/progress.py test STEP --folder "../../../../../docs/results/rehearsal"

Key Input Dependencies:
    - assets/stages.json, the steps, their tests, what each one needs, and the diagram boxes it colours
    - progress.json in the --folder given, which only this script writes. progress.svg beside it is optional
    - The step's test script, run with the same Python. It is in this skill, in another skill for 'skill:' paths,
      or in the secure-agent-host project for 'project:' paths, where --folder must then be a folder of that project
    - Google Chrome at /Applications/Google Chrome.app, to make progress.png (Mac only). If it fails, the SVG is still saved
    - explain.py, phases.py and results_log.py, in this scripts folder. The owner's service steps are explained with explain.py
    - Python standard library only

Key Functions:
    find_folder() - Find the folder with progress.json when none is given.
    computer() - Give this computer a short code that doesn't name it.
    version() - Make a short code for a step's test and the scripts it checks.
    saved() - Read progress.json as it is.
    uncounted() - Say which saved results don't count here, and why.
    load() - Read the results that count on this computer.
    locate() - Find a step's test in this skill, in another skill or in the project.
    status() - Say whether a step is passed, failed, waiting, open or unbuilt.
    blockers() - List the earlier steps that a step still needs to pass.
    later_steps() - List every step that depends on this one, directly or not.
    outdated() - List the earlier steps that were tested again after this one passed.
    complete() - Say whether every step has passed, with nothing to retest.
    show() - Print the phase list, then each practice step with its status.
    step_group() - Map one step's status and acceptance evidence to a diagram colour group.
    draw() - Rewrite only the status colours in progress.svg, then make the picture.
    picture() - Turn progress.svg into progress.png with Chrome, using a temporary profile.
    clear() - Remove the results of a step's later steps, save, and reopen the practice phase.
    changed() - Clear a step's result and every result built on it, after the owner changed that part.
    run_test() - Run one step's test, record the result, and update the diagram.
    open_steps() - List the steps that can run now, in order.
    finished() - Explain why there is nothing more to run.
    next_step() - Print the one next step, who does it and the exact commands, for an assistant.
    guide() - Walk the owner through the open steps, one at a time, in Terminal.
    main() - Read the command line and run the chosen action.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import explain  # noqa: E402
import phases  # noqa: E402
import scores  # noqa: E402
import results_log  # noqa: E402

STAGES = json.loads((HERE.parent / "assets" / "stages.json").read_text())
MARK = "    /* STATUS: written by progress.py, don't edit below this line */\n"
COLOURS = {  # fill, edge, text
    "works": ("#2e9e4f", "#1b6b33", "#ffffff"), "failed": ("#c0392b", "#7b241c", "#ffffff"),
    "built": ("#ffd966", "#b38f00", "#222222"), "todo": ("#e6e6e6", "#999999", "#222222")}
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


# A wrong guess would record results in the wrong place, so it accepts only one clear match.
def find_folder(given: Optional[Path]) -> Path:
    """Find the folder with progress.json when none is given.

    Args:
        given: The folder the person typed, or None.

    Returns:
        The full path of the folder.

    Raises:
        SystemExit: When the folder doesn't exist, or there isn't exactly one match here, one folder down or in a rehearsal folder.
    """
    if given:
        if not given.is_dir():
            sys.exit(f"Stop: there is no folder {given}")
        return given.resolve()
    found = [p.parent.resolve() for p in [*Path().glob("progress.json"), *Path().glob("*/progress.json"), *Path().glob("*/rehearsal/progress.json"),
                                              *Path().glob("docs/results/rehearsal/progress.json")]]
    if len(found) != 1:
        sys.exit("Stop: run this from the project's folder, or say where the results are with --folder.")
    return found[0]


def computer() -> str:
    """Give this computer a short code. It is made from the hardware's own ID, and can't be turned back into it.

    Returns:
        Twelve characters, or "" when the ID can't be read. A result with no code never counts.
    """
    try:
        text = subprocess.run(["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    found = re.search(r'"IOPlatformUUID" = "([^"]+)"', text)
    return hashlib.sha256(b"secure-agent-host:" + found[1].encode()).hexdigest()[:12] if found else ""


# Comments and docstrings are left out of Python files, so tidying a script doesn't undo its result. Non-Python files are hashed whole.
def version(name: str, folder: Path) -> str:
    """Make a short code for a step's test, the scripts it imports and the files it checks.

    Args:
        name: A step name from STAGES.
        folder: The folder holding progress.json, to find 'project:' paths.

    Returns:
        Twelve characters that change when any of that code or config changes.
    """
    stage = STAGES[name]
    waiting, code = [locate(x, folder) for x in [*(stage["test"] or [])[:1], *stage.get("checks", [])]], {}
    while waiting:
        path = waiting.pop().resolve()
        key = str(path)
        if key in code or path.name == "explain.py":
            continue
        code[key] = ""
        if not path.is_file():
            continue
        if path.suffix != ".py":
            code[key] = hashlib.sha256(path.read_bytes()).hexdigest()
            continue
        tree = ast.parse(path.read_text())
        for part in ast.walk(tree):
            if isinstance(part, (ast.Module, ast.ClassDef, ast.FunctionDef)) and ast.get_docstring(part) is not None:
                part.body[0] = ast.Pass()
            names = [x.name for x in part.names] if isinstance(part, ast.Import) else [part.module] if isinstance(part, ast.ImportFrom) and part.module else []
            waiting += [p for p in (path.with_name(f"{item}.py") for item in names) if p.is_file()]
        code[key] = ast.unparse(tree)
    return hashlib.sha256(json.dumps(code, sort_keys=True).encode()).hexdigest()[:12]


def saved(folder: Path) -> dict:
    """Read progress.json as it is, with results that may not count here.

    Args:
        folder: The folder holding progress.json.

    Returns:
        The saved results, keyed by step name. Empty when the file doesn't exist yet.
    """
    path = folder / "progress.json"
    return json.loads(path.read_text()) if path.exists() else {}


# The reason is shown to the owner, so an old pass never just disappears.
def uncounted(folder: Path) -> dict[str, str]:
    """Say which saved results don't count here, and why.

    Args:
        folder: The folder holding progress.json.

    Returns:
        The reason for each result that doesn't count, by step name.
    """
    here, reasons = computer(), {}
    for name, result in saved(folder).items():
        if name not in STAGES:
            reasons[name] = "there is no such step now"
        elif not result.get("computer"):
            reasons[name] = "it doesn't say which computer it was made on"
        elif not here or result.get("computer") != here:
            reasons[name] = "not recorded on this computer"
        elif result.get("version") != version(name, folder):
            reasons[name] = "its test, or a script it checks, has changed"
    return reasons


def load(folder: Path) -> dict:
    """Read the results that count on this computer.

    Args:
        folder: The folder holding progress.json.

    Returns:
        The results, keyed by step name. A step that isn't here has to be tested.
    """
    skipped = uncounted(folder)
    return {name: result for name, result in saved(folder).items() if name not in skipped}


def locate(script: str, folder: Path) -> Path:
    """Find a test in this skill, in another skill for 'skill:', or in the project for 'project:'.

    Args:
        script: The test's file name, 'skill:' and a path from the skills folder, or 'project:' and a path from the project root.
        folder: The folder holding progress.json. The project root is the nearest folder above it that has the file.

    Returns:
        The path of the test file.
    """
    if script.startswith("project:"):
        above, name = folder.resolve().parents, script[len("project:"):]
        return next((p / name for p in above if (p / name).is_file()), above[0] / name)
    if script.startswith("skill:"):
        return HERE.parents[1] / script[len("skill:"):]
    return HERE / script


def status(name: str, state: dict) -> str:
    """Return passed, failed, waiting, open or unbuilt.

    Args:
        name: A step name from STAGES.
        state: The saved results.

    Returns:
        'passed' or 'failed' from the saved result. Otherwise 'unbuilt' when the step has no test yet,
        'open' when its earlier steps have passed, or 'waiting' when they haven't.
    """
    if state.get(name, {}).get("result") in ("passed", "failed"):
        return state[name]["result"]
    if not STAGES[name]["test"]:
        return "unbuilt"
    return "open" if not blockers(name, state) else "waiting"


def blockers(name: str, state: dict) -> list[str]:
    """List the earlier steps that a step still needs to pass.

    Args:
        name: A step name from STAGES.
        state: The saved results.

    Returns:
        The names of the required steps that have not passed. Empty when the step may run.
    """
    return [r for r in STAGES[name]["requires"] if state.get(r, {}).get("result") != "passed"]


def later_steps(name: str) -> set[str]:
    """List every step that depends on this one, directly or not.

    Args:
        name: A step name from STAGES.

    Returns:
        The names of all steps that name in their requirements, and the steps that need those in turn.
    """
    found = {n for n, s in STAGES.items() if name in s["requires"]}
    return found.union(*(later_steps(n) for n in found))


# A step can still be green from before a part under it was changed and passed again. That old pass proves less.
def outdated(name: str, state: dict, folder: Optional[Path] = None) -> list[str]:
    """List the earlier steps that were tested again after this one passed.

    Args:
        name: A step name from STAGES.
        state: The saved results. Dates start with the year, so they sort as text.
        folder: The folder with the test log. Given, a repeat of the same code doesn't count as newer.

    Returns:
        The earlier steps with a newer result. Empty when the pass is up to date, or there is no pass.
    """
    if status(name, state) != "passed":
        return []
    mine = state[name].get("date", "")
    newer = [n for n in STAGES if name in later_steps(n) and state.get(n, {}).get("date", "") > mine]
    return [n for n in newer if folder is None or results_log.altered(folder, n, mine)]


def complete(state: dict, folder: Optional[Path] = None) -> bool:
    """Say whether every step has passed, with nothing to retest.

    Args:
        state: The saved results.
        folder: The folder with the test log. Given, a repeat of the same code doesn't count as newer.

    Returns:
        True only when the practice run is finished.
    """
    return all(status(n, state) == "passed" and not outdated(n, state, folder) for n in STAGES)


# The whole process comes first, so the practice run is never mistaken for the finished build.
def show(state: dict, folder: Optional[Path] = None) -> None:
    """Print the phase list, then each practice step with its status.

    Args:
        state: The saved results.
        folder: The folder with the test log. Given, a repeat of the same code doesn't count as newer.
    """
    words = {"passed": "[x]", "failed": "[!]", "waiting": "[ ]", "open": "[ ]", "unbuilt": "[ ]"}
    phases.overview(sum(status(n, state) == "passed" for n in STAGES), len(STAGES))
    print("\nThe practice run, step by step:")
    for name, stage in STAGES.items():
        now = status(name, state)
        saved_step = state.get(name, {})
        note = {"passed": f"passed {saved_step.get('date', '')}", "failed": "FAILED", "open": "do next",
                "waiting": "waiting for " + ", ".join(blockers(name, state)), "unbuilt": "test not built"}[now]
        classification = saved_step.get("classification", "")
        actual = saved_step.get("actual_component", "")
        if classification and classification != "VERIFIED_REAL":
            note += f" [{classification}" + (f": {actual}]" if actual else "]")
        newer = outdated(name, state, folder)
        if newer:
            note += f". RETEST: {', '.join(newer)} changed since"
        print(f"{words[now]} {name:<9} {stage['title']} ({stage['who']}): {note}")


# Only live, attested, real-component passes matching expected component/scope may colour a box green.
def step_group(now: str, saved_step: dict) -> str:
    """Map one step's status and acceptance evidence to a diagram colour group.

    Args:
        now: Step status from status().
        saved_step: Saved metadata dict for the step in progress.json.

    Returns:
        One of 'works', 'failed', 'todo', or 'built'.
    """
    if now != "passed":
        return {"failed": "failed", "unbuilt": "todo"}.get(now, "built")
    checks = (
        saved_step.get("classification", "VERIFIED_REAL") == "VERIFIED_REAL",
        saved_step.get("execution_kind", "real") == "real",
        saved_step.get("scope", "") not in ("unit", "static", "single-account-only"),
        not (saved_step.get("expected_component") and saved_step.get("actual_component")
             and saved_step["expected_component"] != saved_step["actual_component"]),
        saved_step.get("attestation", "PASS") == "PASS",
    )
    return "works" if all(checks) else "built"


# Only the status lines between the marker and </style> are rewritten. Everything else in the SVG is kept.
def draw(folder: Path, state: dict) -> None:
    """Rewrite only the status colours in progress.svg, then make the picture if possible.

    Args:
        folder: The folder that may hold progress.svg. Without one, nothing is drawn. It needs exactly one status marker line.
        state: The saved results, used to decide each step's colour.

    Raises:
        SystemExit: When progress.svg doesn't have exactly one status marker line.
    """
    diagram = folder / "progress.svg"
    if not diagram.is_file():
        return
    text = diagram.read_text()
    if text.count(MARK) != 1:
        sys.exit(f"Stop: {diagram} needs exactly one status marker line.")
    groups = {"works": ["K1"], "built": ["K2"], "todo": ["K3"], "failed": ["K5"]}
    arrows, seen = {"works": [], "failed": []}, {}
    for name, stage in STAGES.items():
        group = step_group(status(name, state), state.get(name, {}))
        for box in stage["boxes"]:
            seen.setdefault(box, []).append(group)
        if group in arrows:
            arrows[group] += stage["arrows"]
    for box, found in seen.items():  # a box shared by several steps is green only when all of them passed
        groups["failed" if "failed" in found else found[0] if len(set(found)) == 1 else "built"].append(box)
    lines = []
    for group, boxes in groups.items():
        fill, edge, ink = COLOURS[group]
        lines.append(f"    {', '.join(f'#{b} rect' for b in boxes)} {{ fill: {fill}; stroke: {edge} }}\n")
        lines.append(f"    {', '.join(f'#{b} text' for b in boxes)} {{ fill: {ink} }}\n")
    for group, numbers in arrows.items():
        if numbers:
            names = ", ".join(f"#a{n}" for n in sorted(numbers))
            lines.append(f"    {names} {{ stroke: {COLOURS[group][0]}; stroke-width: 4 }}\n")
    before, after = text.split(MARK)
    diagram.write_text(before + MARK + "".join(lines) + after[after.index("  </style>"):])
    picture(diagram)


# A failure here is only reported. The SVG is already saved, and the run goes on without the PNG.
def picture(diagram: Path) -> None:
    """Turn progress.svg into progress.png with Chrome, using a temporary profile.

    Args:
        diagram: The progress.svg file. The PNG is written beside it, with the same name.
    """
    size = re.search(r'width="(\d+)" height="(\d+)"', diagram.read_text())
    target = diagram.with_suffix(".png").resolve()
    try:
        with tempfile.TemporaryDirectory(**({"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {})) as work:
            made = Path(work) / "progress.png"
            subprocess.run([CHROME, "--headless", "--use-mock-keychain", "--no-first-run", "--hide-scrollbars",
                            f"--user-data-dir={work}/profile", "--force-device-scale-factor=2",
                            f"--window-size={size[1]},{size[2]}", f"--screenshot={made}", diagram.resolve().as_uri()],
                           check=True, capture_output=True, timeout=60)
            shutil.copyfile(made, target)
        print(f"Diagram updated: {target}")
    except (OSError, TypeError, subprocess.SubprocessError) as error:
        print(f"The picture was NOT updated ({type(error).__name__}); progress.svg was.")


def clear(names: set[str], folder: Path, state: dict) -> None:
    """Remove some results, save what is left, and reopen the practice phase if it was confirmed.

    Args:
        names: The steps whose results no longer count.
        folder: The folder holding progress.json.
        state: The saved results. Updated in place and written back.
    """
    for name in names:
        state.pop(name, None)
    (folder / "progress.json").write_text(json.dumps(state, indent=2) + "\n")
    if names:
        phases.reopen("practice")


def changed(name: str, folder: Path, state: dict) -> None:
    """Clear a step's result and every result built on it, after the owner changed that part.

    Args:
        name: The step whose part was changed.
        folder: The folder holding progress.json.
        state: The saved results. Updated in place and written back.
    """
    names = {n for n in {name, *later_steps(name)} if n in state}
    clear(names, folder, state)
    print("To test again: " + (", ".join(n for n in STAGES if n in names) or "nothing, because it had no result"))
    draw(folder, state)


# Only a test exit of 0 (passed) or 1 (failed) is saved. Anything else records nothing, so the step stays open.
def run_test(name: str, folder: Path, state: dict) -> int:
    """Run one step's test, record the result, and update the diagram.

    Args:
        name: The step to run. It must have a test and all of its required steps must have passed.
        folder: The folder holding progress.json.
        state: The saved results. Updated in place and written back to progress.json.

    Returns:
        The test's exit code. 0 means passed, 1 failed, and 3 means not tested, with nothing recorded.

    Raises:
        SystemExit: When the step has no test yet, its test can't be found, or an earlier step hasn't passed.
    """
    stage = STAGES[name]
    if not stage["test"]:
        sys.exit(f"Stop: the test for '{name}' isn't built yet.")
    waiting = blockers(name, state)
    if waiting:
        sys.exit(f"Stop: '{name}' must wait for {', '.join(waiting)}.")
    script = locate(stage["test"][0], folder)
    if not script.is_file():
        sys.exit(f"Stop: the test for '{name}' isn't here: {script}\nIt comes with the secure-agent-host project or another skill. "
                 "Use a --folder inside that project, or skip this step.")
    tested = version(name, folder)  # read before the run, so a change made during it isn't covered
    # Ctrl+C belongs to the test, which may use it as an answer. A do-nothing handler isn't inherited by the test.
    before = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp, "details")
            done = subprocess.run([sys.executable, str(script), *stage["test"][1:]], env={**os.environ, "STEP_DETAILS": str(notes)})
            details = scores.read(notes)
    finally:
        signal.signal(signal.SIGINT, before)
    if done.returncode not in (0, 1):  # 3 is "not tested"; anything else is a crash or a missing file
        print(f"\n{name}: not tested. Nothing was recorded.")
        return 3
    result = "passed" if done.returncode == 0 else "failed"
    state[name] = {"result": result, "date": time.strftime("%Y-%m-%d %H:%M"), "computer": computer(), "version": tested}
    results_log.record(folder, name, result, tested, state[name]["computer"], saved(folder), details)
    clear(later_steps(name) if result == "failed" else set(), folder, state)  # after a failure, test the later steps again
    print(f"\n{name}: {result}")
    draw(folder, state)
    return done.returncode


def open_steps(state: dict) -> list[str]:
    """List the steps that can run now, in order. A failed step is listed again once its requirements pass.

    Args:
        state: The saved results.

    Returns:
        The names of the steps that are open, or failed with everything they need now passed.
    """
    return [n for n in STAGES if status(n, state) == "open" or (status(n, state) == "failed" and not blockers(n, state))]


# An out-of-date pass is named here too, so the run can't look finished while something needs a retest.
def finished(state: dict, folder: Optional[Path] = None) -> str:
    """Explain why there is nothing more to do.

    Args:
        state: The saved results.
        folder: The folder with the test log. Given, a repeat of the same code doesn't count as newer.

    Returns:
        A message. When every step has passed, it names the next phase. Otherwise it lists the unbuilt steps.
    """
    waiting = [n for n in STAGES if status(n, state) != "passed"]
    old = [n for n in STAGES if outdated(n, state, folder)]
    if not waiting and old:
        return "Every step has passed, but these passed before a part under them was tested again. Test them again: " + ", ".join(old)
    if not waiting:
        return ("Every step has passed. This is a rehearsal: it doesn't approve real keys, files or agents.\n"
                f"Next phase: python3 {HERE / 'phases.py'} {phases.after('practice')}\n"
                f"To record that practice is finished: python3 {HERE / 'phases.py'} confirm practice --folder FOLDER")
    return "No more steps can run yet. The next tests still have to be built: " + ", ".join(
        n for n in waiting if status(n, state) == "unbuilt")


# Printed for an assistant. The service is explained before the owner is asked to do or agree to anything.
def next_step(folder: Path, state: dict) -> None:
    """Print the one next step, who does it and the exact commands, for an assistant.

    Args:
        folder: The folder holding progress.json. It is printed in the command to run next.
        state: The saved results.
    """
    steps = open_steps(state)
    if not steps:
        return print(finished(state, folder))
    name = steps[0]
    stage = STAGES[name]
    print(f"Next: {name} - {stage['title']}\nWho: {stage['who']}\nWhat: {stage['how']}")
    if stage.get("service"):
        print("Tell the owner this BEFORE asking them to do or agree to anything:")
        explain.explain(stage["service"])
        explain.compare(stage["service"])
    if stage.get("do"):
        print(f"The owner runs this in Terminal: python3 {HERE / stage['do'][0]} {' '.join(stage['do'][1:])}")
    print(f"Then run: python3 {HERE / 'progress.py'} test {name} --folder '{folder}'")
    if stage["who"] != "assistant":
        print("Ask the owner and wait. Don't do the owner's part.")


# Stops at the first failed step, so the owner can fix it. Run 'guide' again to carry on from there.
def guide(folder: Path, state: dict) -> int:
    """Walk the owner through the open steps, one at a time.

    Args:
        folder: The folder holding progress.json.
        state: The saved results. Updated as each step is run.

    Returns:
        0 when the owner stopped, skipped or finished the open steps. 1 when a step failed.

    Raises:
        SystemExit: When there is no person at a Terminal to answer the prompts.
    """
    if not sys.stdin.isatty():
        sys.exit("Stop: 'guide' is for a person in Terminal. An assistant should use 'next'.")
    show(state, folder)
    skipped = set()
    while True:
        steps = [n for n in open_steps(state) if n not in skipped]
        if not steps:
            print("\nSkipped for now: " + ", ".join(sorted(skipped)) if skipped else "\n" + finished(state, folder))
            return 0
        name = steps[0]
        stage = STAGES[name]
        print(f"\n--- {stage['title']} ---\n{stage['how']}")
        known = results_log.read(folder, saved(folder)).get(name, {})
        if stage.get("service") and not stage.get("do") and not known.get("last_passed"):  # a setup script explains the product itself
            explain.explain(stage["service"])
            explain.compare(stage["service"])
        choice = input("Press Return to do this step, s to skip it, or q to stop: ").strip().lower()
        if choice == "q":
            print("Stopped. Run 'guide' again to carry on from here.")
            return 0
        if choice == "s":
            skipped.add(name)
            continue
        code = run_test(name, folder, state)
        if code == 3:  # nothing to judge yet, so do the owner's part and test again
            if stage.get("do"):
                subprocess.run([sys.executable, str(HERE / stage["do"][0]), *stage["do"][1:]])
            else:
                input("Do this now, then press Return: ")
            code = run_test(name, folder, state)
        if code:
            print("\nThis step hasn't passed. Fix it or ask your assistant, then run 'guide' again.")
            return 1


# Only 'test' and 'changed' need a step name.
def main() -> Optional[int]:
    """Read the command line and run the chosen action.

    Returns:
        The exit code from 'test', or None for the other actions.

    Raises:
        SystemExit: When --folder isn't a folder, or 'test' or 'changed' is given without a step.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", default="show", choices=["show", "guide", "next", "test", "changed", "draw"])
    parser.add_argument("step", nargs="?", choices=list(STAGES))
    parser.add_argument("--folder", type=Path, help="folder for progress.json, and progress.svg if there is one. Found by itself in the project's folder")
    args = parser.parse_args()
    args.folder = find_folder(args.folder)
    state = load(args.folder)
    if args.action == "show":
        show(state, args.folder)
        for name, reason in uncounted(args.folder).items():
            print(f"Not counted: {name}, {reason}. Test it again.")
        return None
    if args.action in ("guide", "next"):
        return {"guide": guide, "next": next_step}[args.action](args.folder, state)
    if args.action == "draw":
        return draw(args.folder, state)
    if not args.step:
        parser.error(f"{args.action} needs a step")
    if args.action == "changed":
        return changed(args.step, args.folder, state)
    return run_test(args.step, args.folder, state)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (EOFError, KeyboardInterrupt):
        sys.exit("\nStopped. Finished steps are saved; run 'guide' again to carry on.")
