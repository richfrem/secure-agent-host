#!/usr/bin/env python3
"""Print each check's result in the same words, and turn all of them into one exit code.

Purpose:
    Gives the practice tests one shared way to report. A check that couldn't be judged is never a pass.

Usage Examples:
    from report import Report
    report = Report()
    report.say(True, "the owner gets in")
    sys.exit(report.exit_code())

Key Input Dependencies:
    - Python standard library only: unicodedata. It uses no files and no network
    - Imported by check_guard.py, check_tailscale.py, check_network_rules.py, check_model_from_vm.py and check_key_store.py

Key Functions:
    visible() - Show control and hidden characters as codes, so untrusted text can't change the screen.
    Report.__init__() - Start with no problems.
    Report.say() - Print one check's result, and remember it unless it passed.
    Report.gap() - Print a known weakness that a later step has to close. It isn't a pass.
    Report.exit_code() - Return 1 if any check failed, 3 if any wasn't tested, otherwise 0.
"""
from __future__ import annotations

import unicodedata
from typing import Optional

WORDS = {True: "WORKS       ", False: "NOT WORKING ", None: "NOT TESTED  "}


def visible(text: str) -> str:
    """Show control and hidden characters as codes. Text from the VM could otherwise move the cursor and rewrite a line.

    Args:
        text: Text that may come from the VM.

    Returns:
        The same text, with each such character written as <U+XXXX>. New lines and tabs stay.
    """
    return "".join(f"<U+{ord(c):04X}>" if c not in "\n\t" and unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") else c for c in text)


# progress.py records 0 as passed and 1 as failed, and records nothing for 3. So the difference matters.
class Report:
    """The results of one test script."""

    def __init__(self) -> None:
        """Start with no problems."""
        self.problems: list[Optional[bool]] = []

    def say(self, good: Optional[bool], text: str) -> None:
        """Print one check's result, and remember it unless it passed.

        Args:
            good: True when the check works, False when it doesn't, or None when it wasn't tested.
            text: What was checked, in plain words.
        """
        print(WORDS[good] + visible(text), flush=True)
        if good is not True:
            self.problems.append(good)

    def gap(self, text: str) -> None:
        """Print a known weakness that this step can't close, so it is never hidden behind a green result.

        Args:
            text: What is weak, and which step has to close it.
        """
        print("KNOWN GAP   " + visible(text), flush=True)

    def exit_code(self) -> int:
        """Turn every result so far into one exit code. A failure outranks a check that wasn't tested.

        Returns:
            1 if any check failed, 3 if any wasn't tested, otherwise 0.
        """
        return 1 if False in self.problems else 3 if self.problems else 0
