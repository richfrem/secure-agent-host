#!/usr/bin/env python3
"""Choose tests with tick boxes, then go through them one at a time.

Purpose:
    For the owner, in Terminal. It ticks the tests worth running and says why. For each chosen test it explains what
    is tested, waits, runs it, and records the result. At the end it makes the same report page as regression.py.
    An assistant uses regression.py, which asks nothing.

Usage Examples:
    python3 scripts/choose_tests.py
    python3 scripts/choose_tests.py --list    (only show each test, its last pass and the reason to repeat it)

Key Input Dependencies:
    - progress.json and test-log.jsonl in --folder. Without --folder, it looks for progress.json here and one folder down
    - scripts/progress.py and scripts/regression.py, which run and record the tests
    - A person at Terminal, except with --list
    - Python standard library only, including curses

Key Functions:
    find_tests() - List every built test with its last pass and the reason to run it.
    line() - Write one test as a line of text.
    press() - Change the ticks for one key.
    screen() - Show the tick boxes until the owner starts or quits.
    waiting_for() - Say which earlier steps still stop this one.
    run_step() - Run one practice step, with the owner's part first when it is needed.
    walk() - Go through the chosen tests one at a time.
    report() - Make the report page, with earlier passes that still count.
    main() - Show the list or the tick boxes, then run what was chosen.
"""
from __future__ import annotations

import argparse
import curses
import subprocess
import sys
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import explain  # noqa: E402
import progress  # noqa: E402
import regression  # noqa: E402
import regression_report  # noqa: E402
import results_log  # noqa: E402

HELP = "Up/Down: move   Space: tick   r: recommended   a: all   n: none   Return: start   q: quit"
HEAD = f"    {'Test':<45} {'Needs':<5} {'Last pass':<11}Why run it"
UNIT_HOW = "Checks the scripts' own logic with pretend programs and made-up data. It changes nothing and needs nothing from you."


# Steps that shut the VM down go last, because the join steps need it.
def find_tests(root: Path, folder: Path) -> list[dict]:
    """List every built test with its last pass and the reason to run it.

    Args:
        root: The project's folder.
        folder: The folder with progress.json.

    Returns:
        One dictionary for each test, in the order they should run.
    """
    saved, state, here, found = progress.saved(folder), progress.load(folder), progress.computer(), []
    log = results_log.read(folder, saved)
    for each in regression.test_folders(root):
        name = regression.unit_name(each, root)
        known = log.get(name, {})
        found.append({"id": name, "title": f"Unit tests. {name}", "how": UNIT_HOW, "path": each, "who": "",
                      "known": known, "why": results_log.why(known, regression.unit_version(each, root), here)})
    for name, stage in sorted(progress.STAGES.items(), key=lambda item: bool(item[1].get("stops_vm"))):
        if not stage["test"]:
            continue
        known = log.get(name, {})
        why = results_log.why(known, progress.version(name, folder), here)
        if not why and (progress.status(name, state) != "passed" or any(
                results_log.altered(folder, part, state[name]["date"]) for part in progress.outdated(name, state))):
            why = "a part under it changed"
        found.append({"id": name, "title": stage["title"], "how": stage["how"], "path": None, "known": known, "why": why,
                      "who": "" if regression.alone(name) else "you"})
    return found


def line(test: dict, ticked: bool) -> str:
    """Write one test as a line of text.

    Args:
        test: One item from find_tests().
        ticked: Whether it is chosen.

    Returns:
        The tick box, name, who does it, last pass and reason.
    """
    passed = (test["known"].get("last_passed") or {}).get("date", "never")
    return f"[{'x' if ticked else ' '}] {test['title'][:45]:<45} {test['who']:<5} {passed[:10]:<11}{test['why']}"


# Kept apart from the drawing, so it can be tested without a screen.
def press(key: int, at: int, ticks: set[int], tests: list[dict]) -> int:
    """Change the ticks for one key.

    Args:
        key: The key's code.
        at: The line the cursor is on.
        ticks: The chosen lines. Changed in place.
        tests: Every test on the screen.

    Returns:
        The line the cursor is on now.
    """
    if key in (curses.KEY_UP, ord("k")):
        return max(at - 1, 0)
    if key in (curses.KEY_DOWN, ord("j")):
        return min(at + 1, len(tests) - 1)
    if key == ord(" "):
        ticks ^= {at}
    chosen = {ord("a"): set(range(len(tests))), ord("n"): set(), ord("r"): {i for i, t in enumerate(tests) if t["why"]}}
    if key in chosen:
        ticks.clear()
        ticks |= chosen[key]
    return at


# The list scrolls, so it also works in a small window.
def screen(window: curses.window, tests: list[dict]) -> list[dict]:
    """Show the tick boxes until the owner starts or quits.

    Args:
        window: The screen that curses gives.
        tests: Every test. Those with a reason to run start ticked.

    Returns:
        The chosen tests, or an empty list after q.
    """
    if curses.has_colors():
        curses.use_default_colors()  # keep the Terminal's own background
    ticks, at = {i for i, t in enumerate(tests) if t["why"]}, 0
    while True:
        height, width = window.getmaxyx()
        room = max(height - 9, 1)
        top = max(0, at - room + 1)
        window.erase()
        text = ["Which tests do you want to run? The recommended ones are ticked.", HELP, HEAD]
        text += [line(t, i + top in ticks) for i, t in enumerate(tests[top:top + room])]
        below = len(tests) - top - room
        text += [f"    ... {below} more below. Press Down to see them." if below > 0 else "", f"{len(ticks)} chosen. The marked test:", *textwrap.wrap(tests[at]["how"], max(width - 2, 10))]
        for row, words in enumerate(text[:height]):
            window.addnstr(row, 0, words, max(width - 1, 1), curses.A_REVERSE if row == at - top + 3 else curses.A_NORMAL)
        window.refresh()
        key = window.getch()
        if key == ord("q"):
            return []
        if key in (10, 13, curses.KEY_ENTER):
            return [tests[i] for i in sorted(ticks)]
        at = press(key, at, ticks, tests)


def waiting_for(name: str, folder: Path) -> str:
    """Say which earlier steps still stop this one.

    Args:
        name: The step's name.
        folder: The folder with progress.json.

    Returns:
        Their names, or "" when the step can run.
    """
    return ", ".join(progress.blockers(name, progress.load(folder)))


# Setup is offered, never started by itself, because "not tested" can also mean the owner stopped the test.
def run_step(name: str, folder: Path) -> int:
    """Run one practice step, with the owner's part first when it is needed.

    Args:
        name: The step's name.
        folder: The folder with progress.json.

    Returns:
        0 when it passed, 1 when it failed, 3 when it wasn't tested.
    """
    stage = progress.STAGES[name]
    code = progress.run_test(name, folder, progress.load(folder))
    if code == 3 and stage.get("do"):
        command = [sys.executable, str(HERE / stage["do"][0]), *stage["do"][1:]]
        if input(f"It may need this first: {' '.join(stage['do'])}. Run that now, then test again? [y/N] ").strip().lower() in ("y", "yes"):
            subprocess.run(command)
            code = progress.run_test(name, folder, progress.load(folder))
    return code


# A failure doesn't end the run: the steps that rely on it are left out and named, and the others still go ahead.
def walk(chosen: list[dict], root: Path, folder: Path) -> dict[str, dict]:
    """Go through the chosen tests one at a time.

    Args:
        chosen: The tests to run, in order.
        root: The project's folder.
        folder: The folder with progress.json.

    Returns:
        The report parts of the unit tests that ran, by name.
    """
    units, ended = {}, []
    for number, test in enumerate(chosen, 1):
        name = test["id"]
        print(f"\n=== Test {number} of {len(chosen)}: {test['title']} ===\nWhat it does: {test['how']}")
        print(f"Last passed:  {(test['known'].get('last_passed') or {}).get('date', 'never')}" + (f" ({test['why']})" if test["why"] else ""))
        blocked = "" if test["path"] else waiting_for(name, folder)
        if blocked:
            print(f"Left out: it must wait for {blocked}.")
            ended.append((test["title"], f"left out, waiting for {blocked}"))
            continue
        stage = {} if test["path"] else progress.STAGES[name]
        service = stage.get("service")
        if service and not stage.get("do") and not test["known"].get("last_passed"):  # a setup script explains the product itself
            explain.explain(service)
            explain.compare(service)
        answer = input("Press Return to run it, s to skip it, or q to stop: ").strip().lower()
        if answer == "q":
            break
        if answer == "s":
            ended.append((test["title"], "skipped"))
            continue
        if test["path"]:
            units[name] = regression.unit_part(test["path"], root)
            regression.log_units([units[name]], folder)
            word = regression_report.part_state(units[name])
        else:
            word = {0: "passed", 1: "failed"}.get(run_step(name, folder), "untested")
        print(f"{test['title']}: {regression_report.WORDS[word].lower()}")
        ended.append((test["title"], regression_report.WORDS[word].lower()))
        if not test["path"] and progress.STAGES[name].get("stops_vm") and word != "untested":
            print("The practice VM is off now. To start it again: python3 " + f"'{HERE / 'trial_vm.py'}' start")
    print("\nThis run:")
    for title, word in ended:
        print(f"  {title}: {word}")
    return units


# Tests that weren't run today show their earlier pass only when it still counts.
def report(tests: list[dict], units: dict[str, dict], root: Path, folder: Path) -> None:
    """Make the report page, with earlier passes that still count.

    Args:
        tests: Every test, as it was before this run.
        units: The unit test parts that ran now.
        root: The project's folder.
        folder: The folder with progress.json.
    """
    parts = []
    for test in tests:
        if test["path"]:
            old = {"state": "untested", "text": f"Not run this time: {test['why']}."} if test["why"] else {
                "state": "passed", "text": f"Passed on {test['known']['last_passed']['date']}, and its files haven't changed since."}
            parts.append(units.get(test["id"]) or regression.part(regression.UNIT, test["id"], [old]))
    parts += [regression.owner_part(name, folder) for name in progress.STAGES]
    _, headline, page = regression.save(root, parts, False)
    print(f"\nAll tests together, with earlier passes that still count: {headline}.\nReport: {page}")


# An empty choice runs nothing, so pressing q or Return by mistake is harmless.
def main() -> int:
    """Show the list or the tick boxes, then run what was chosen.

    Returns:
        0 when the list was shown or the run ended, 3 when nobody is at Terminal.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0])
    parser.add_argument("--folder", type=Path, help="folder with progress.json, if it can't be found from here")
    parser.add_argument("--list", action="store_true", help="only show the tests")
    args = parser.parse_args()
    folder = progress.find_folder(args.folder)
    root = regression.project(folder)
    tests = find_tests(root, folder)
    if args.list:
        print(f"Ticked tests are recommended.\n{HEAD}\n" + "\n".join(line(t, bool(t["why"])) for t in tests))
        print(f"\n{regression.last_full(root, folder)}")
        return 0
    if not sys.stdin.isatty():
        print("Stop: this is for a person in Terminal. An assistant uses regression.py, or --list here.")
        return 3
    chosen = curses.wrapper(screen, tests)
    if not chosen:
        print("Nothing was chosen, so nothing ran.")
        return 0
    try:
        report(tests, walk(chosen, root, folder), root, folder)
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Finished tests are recorded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
