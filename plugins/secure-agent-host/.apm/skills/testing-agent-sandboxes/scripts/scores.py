#!/usr/bin/env python3
"""Send a test's short scores to the test log.

Purpose:
    Lets a test add a few scores, such as "job 1: 3 of 3 right", to its line in test-log.jsonl. The log goes to
    GitHub, so only short plain words fit. Text from an agent or a model must never be passed in.
    It is apart from report.py on purpose: a change there makes every test run again, the owner's included.

Usage Examples:
    import scores
    scores.keep("job 1", "3 of 3 right")

Key Input Dependencies:
    - The STEP_DETAILS setting, from progress.py: a temporary file for the scores. Without it, nothing is kept
    - Python standard library only: json, os, re and pathlib

Key Functions:
    keep() - Keep one short score.
    read() - Read the scores back, for progress.py.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path


def keep(name: str, value: str) -> None:
    """Keep one short score. Does nothing when progress.py didn't start the test.

    Args:
        name: What was scored, such as "job 1".
        value: The score, in our own words.

    Raises:
        ValueError: When either one is long, or holds anything but plain letters, numbers and simple marks.
    """
    for text in (name, value):
        if not re.fullmatch(r"[A-Za-z0-9 _,]{1,100}", text):
            raise ValueError("only short plain words may go in the test log")
    if os.environ.get("STEP_DETAILS"):
        with open(os.environ["STEP_DETAILS"], "a", encoding="utf-8") as file:
            file.write(json.dumps([name, value]) + "\n")


# Blank or partial lines are ignored so a damaged temporary file never crashes progress.py after a test finishes.
def read(path: Path) -> dict:
    """Read the scores back, for progress.py.

    Args:
        path: The temporary file. It is missing when the test kept nothing.

    Returns:
        The scores by name.
    """
    found = {}
    if not path.exists():
        return found
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            key, value = json.loads(line)
            found[key] = value
        except (ValueError, TypeError):
            continue
    return found
