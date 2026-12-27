#!/usr/bin/env python3
"""The whole journey in order, which skill does each phase, and which ones the owner has confirmed on this computer.

  phases.py                   list the phases, what is confirmed and what comes next
  phases.py PHASE             what one phase does, how, and what must be true before moving on
  phases.py confirm PHASE     the owner, in Terminal: record that its gate has passed
  phases.py reopen PHASE      after a change: clear it, and every phase that relies on it

A phase that isn't built can't be confirmed. The practice phase needs every step in progress.py to have passed.
The record is the owner's word, not a security approval. Uses only the Python standard library.

Purpose:
    Keeps the order of the whole build in one place, so the owner and the assistant see the same map.
    It also remembers which phases the owner has confirmed, so the work can be picked up weeks later.

Usage Examples:
    python3 scripts/phases.py               list the phases
    python3 scripts/phases.py build         show what the build phase does and what must be true before moving on
    python3 scripts/phases.py confirm practice --folder FOLDER     FOLDER holds progress.json
    python3 scripts/phases.py reopen harden                        after changing the computer's settings

Key Input Dependencies:
    - assets/phases.json, in this skill's folder
    - ~/.config/secure-agent-host/phases.json, the record. It is about one real computer, so it stays out of any repository
    - progress.py and the practice results in --folder, only to confirm the practice phase
    - Python standard library only: argparse, json, sys, time, pathlib
    - progress.py imports this file and calls overview(), after() and reopen()

Key Functions:
    load() - Read the record of confirmed phases, or return an empty one.
    save() - Write the record so that only this account can read it.
    installed() - Say whether another skill can be found beside this one.
    waiting_for() - List the phases that must be confirmed before this one.
    overview() - Print every phase, with the practice counts when they are given.
    describe() - Print one phase: what it does, how, and the gate before moving on.
    after() - Return the name of the phase that follows, or None for the last one.
    confirm() - Let the owner record that a phase's gate has passed.
    reopen() - Clear a phase and every phase that relies on it.
    main() - Read the command line and run the chosen action.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Optional

SKILL = Path(__file__).resolve().parent.parent
PHASES = json.loads((SKILL / "assets" / "phases.json").read_text())
RECORD = Path.home() / ".config" / "secure-agent-host" / "phases.json"


def load() -> dict:
    """Read the record of confirmed phases.

    Returns:
        The date each phase was confirmed, by phase name. Empty when nothing is recorded yet.

    Raises:
        SystemExit: When the record is damaged. Guessing could show a phase as confirmed.
    """
    if not RECORD.exists():
        return {}
    try:
        return {name: str(date) for name, date in json.loads(RECORD.read_text()).items() if name in PHASES}
    except (ValueError, AttributeError):
        sys.exit(f"Stop: {RECORD} is damaged. Move it away, then confirm each phase again.")


def save(record: dict) -> None:
    """Write the record so that only this account can read it.

    Args:
        record: The date each phase was confirmed, by phase name.
    """
    RECORD.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    RECORD.parent.chmod(0o700)
    RECORD.touch(mode=0o600)
    RECORD.chmod(0o600)
    RECORD.write_text(json.dumps(record, indent=2) + "\n")


def installed(skill: str) -> bool:
    """Say whether another skill can be found beside this one, installed or in the source repository.

    Args:
        skill: The skill's name.

    Returns:
        True when its SKILL.md is found.
    """
    if (SKILL.parent / skill / "SKILL.md").is_file():
        return True
    return SKILL.parents[1].name == ".apm" and any(SKILL.parents[3].glob(f"*/.apm/skills/{skill}/SKILL.md"))


def waiting_for(name: str, record: dict) -> list[str]:
    """List the phases that must be confirmed before this one.

    Args:
        name: A phase key from PHASES.
        record: The confirmed phases.

    Returns:
        The phases it relies on that aren't confirmed. Empty when it can go ahead.
    """
    return [n for n in PHASES[name]["needs"] if n not in record]


# "Confirmed" is what the owner recorded. The words after it say how much of the phase is built. They are not the same thing.
def overview(passed: Optional[int] = None, total: Optional[int] = None) -> None:
    """List every phase. Without the checklist's counts, the practice phase shows no result.

    Args:
        passed: Practice steps that have passed, or None when that isn't known.
        total: All practice steps, or None when that isn't known.
    """
    record = load()
    print("The whole process:")
    for number, (name, phase) in enumerate(PHASES.items(), 1):
        note = phase["state"]
        if note == "checklist":
            note = "see progress.py show" if total is None else f"{passed} of {total} steps passed"
        helper = f", with {phase['skill']}" if phase["skill"] else ""
        if helper and not installed(phase["skill"]):
            helper += " (NOT INSTALLED)"
        print(f"  {'[x]' if name in record else '[ ]'} {number}. {phase['title']}{helper}: {note}"
              + (f". You confirmed it on {record[name]}" if name in record else ""))
    ready = [n for n in PHASES if n not in record and not waiting_for(n, record)]
    print(f"Next: {ready[0]}. Read it with phases.py {ready[0]}" if ready else "All phases are confirmed.")


# Everything that would stop this phase is printed with it: a missing skill, an earlier phase, or nothing built yet.
def describe(name: str) -> None:
    """Print one phase: what it does, how, and the gate before moving on.

    Args:
        name: A phase key, such as 'build'. It must be a key of PHASES.
    """
    phase = PHASES[name]
    print(f"{list(PHASES).index(name) + 1}. {phase['title']} ({phase['state']})\nWhat: {phase['what']}\nHow: {phase['how']}")
    if phase["skill"]:
        print(f"Hand over to the skill: {phase['skill']}. "
              + ("Read its status first." if installed(phase["skill"]) else "It is NOT INSTALLED. Don't do its work from memory."))
    waiting = waiting_for(name, load())
    if waiting:
        print("Confirm these first: " + ", ".join(waiting))
    print(f"Before moving on: {phase['gate']}")
    if phase["state"] == "not built":
        print("NOT BUILT. Explain the plan. Don't make up commands or call it done.")


def after(name: str) -> Optional[str]:
    """Return the phase that follows, or None.

    Args:
        name: A phase key from PHASES.

    Returns:
        The key of the next phase, or None when this is the last one.
    """
    names = list(PHASES)
    place = names.index(name) + 1
    return names[place] if place < len(names) else None


# Only a person at a Terminal can confirm, so an assistant can't approve its own work.
def confirm(name: str, folder: Optional[Path] = None) -> None:
    """Let the owner record that a phase's gate has passed.

    Args:
        name: A phase key from PHASES.
        folder: The folder holding progress.json. Needed only for the practice phase.

    Raises:
        SystemExit: When the phase isn't built, never ends, comes too early, or nobody is at a Terminal.
    """
    phase, record = PHASES[name], load()
    if phase["state"] == "not built":
        sys.exit(f"Stop: '{name}' isn't built, so its gate can't have passed.")
    waiting = waiting_for(name, record)
    if waiting:
        sys.exit(f"Stop: confirm {', '.join(waiting)} first.")
    if name == "practice":
        import progress  # imported here, because progress.py imports this file
        if folder is None or not progress.complete(progress.load(folder), folder):
            sys.exit("Stop: every practice step must have passed, with nothing to retest. See progress.py show, and give its --folder here.")
    if not sys.stdin.isatty():
        sys.exit("Stop: only the owner can confirm a phase, in Terminal.")
    print(f"{phase['title']}\nThis must be true: {phase['gate']}")
    if input("Have you checked it yourself, on this computer? Type yes: ").strip().lower() != "yes":
        return print("Nothing was recorded.")
    record[name] = time.strftime("%Y-%m-%d")
    save(record)
    print(f"Recorded. If something changes later, run: phases.py reopen {name}")


def reopen(name: str) -> list[str]:
    """Clear a phase and every phase that relies on it, directly or not. Clearing is always safe, so anyone may do it.

    Args:
        name: A phase key from PHASES.

    Returns:
        The phases that were confirmed and now aren't, in order.
    """
    record, gone = load(), {name}
    for later, phase in PHASES.items():  # in order, so one pass is enough
        if gone & set(phase["needs"]):
            gone.add(later)
    cleared = [n for n in PHASES if n in gone and n in record]
    if cleared:
        save({n: date for n, date in record.items() if n not in gone})
    return cleared


# A phase name on its own only shows that phase. Nothing is recorded without the word confirm.
def main() -> None:
    """Read the command line and run the chosen action."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", choices=[*PHASES, "confirm", "reopen"], metavar="PHASE, confirm or reopen")
    parser.add_argument("phase", nargs="?", choices=list(PHASES), metavar="PHASE")
    parser.add_argument("--folder", type=Path, help="folder holding progress.json, to confirm the practice phase")
    args = parser.parse_args()
    if args.action is None:
        return overview()
    if args.action in PHASES:
        return describe(args.action)
    if not args.phase:
        parser.error(f"{args.action} needs a phase")
    if args.action == "confirm":
        return confirm(args.phase, args.folder)
    print("To do again: " + (", ".join(reopen(args.phase)) or "nothing, because it wasn't confirmed"))


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit("\nStopped. Nothing was recorded.")
