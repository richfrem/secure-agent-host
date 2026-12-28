#!/usr/bin/env python3
"""Refuse a push that goes straight to the main branch.

Purpose:
    Stops an accidental push to main or a deletion of it, so changes go through a pull request. Git runs this before
    every push. It only covers this copy of the project, and can't stop a merge on GitHub's website.

Usage Examples:
    ln -sf ../../scripts/refuse_direct_push.py .git/hooks/pre-push    (once in each copy of the project)

Key Input Dependencies:
    - git, which sends one line for each branch: local name, local commit, remote name, remote commit
    - Python standard library only

Key Functions:
    goes_to_main() - Say whether any line from git names the main branch.
"""
from __future__ import annotations

import sys
from collections.abc import Iterable


def goes_to_main(lines: Iterable[str]) -> bool:
    """Say whether any line from git names the main branch.

    Args:
        lines: The lines git sends.

    Returns:
        True when the push would change main on the remote.
    """
    return any(line.split()[2:3] == ["refs/heads/main"] for line in lines)


if __name__ == "__main__":
    if goes_to_main(sys.stdin):
        sys.exit("Stopped: no direct push to main. Push a branch and open a pull request.")
