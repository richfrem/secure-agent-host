#!/usr/bin/env python3
"""Remember when each test last ran and last passed.

Purpose:
    Keeps test-log.jsonl beside progress.json: one line for each run, with the date and result. Lines are only added.
    Each test's last run and last pass are worked out from the log, so a script can say which tests are worth
    running. It holds no test output, because that can show names and addresses. Some tests add short scores in
    fixed words, through scores.py. Never edit it by hand.

Usage Examples:
    python3 scripts/choose_tests.py --list    (shows the log with the reasons to test again)
    import results_log; results_log.record(folder, "tunnel", "passed", version, computer)

Key Input Dependencies:
    - test-log.jsonl in the folder given. It is created when the first result is recorded
    - progress.json's saved results, passed in by the caller, to fill in runs that the log missed
    - Python standard library only

Key Functions:
    entry() - Add one result to what is known about a test.
    runs() - Read every run in the log.
    missed() - Find results in progress.json that are newer than the log.
    read() - Work out each test's status from the log.
    altered() - Say whether a test failed or its code changed after a date.
    record() - Add one run to the log.
    why() - Say why a test should run again.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

NAME = "test-log.jsonl"
FIELDS = ("result", "date", "computer", "version")
EVIDENCE_FIELDS = (
    "run_id", "control_id", "expected_component", "actual_component", "binary_version", "model_id",
    "profile", "scope", "execution_kind", "attestation", "approval_adr", "evidence_path",
    "limitations", "classification",
)
OLD = 30  # days after which a pass is worth repeating


def entry(before: dict, result: dict) -> dict:
    """Add one result to what is known about a test.

    Args:
        before: What the log said, or an empty dictionary.
        result: The new result, date, computer, version, and optional evidence fields.

    Returns:
        The new entry. The last pass is kept when the new result is a failure.
    """
    passed = {k: result.get(k, "") for k in ("date", "computer", "version")} if result["result"] == "passed" else before.get("last_passed")
    out = {"last_result": result["result"], "last_run": result["date"], "last_passed": passed}
    for key in EVIDENCE_FIELDS:
        if key in result:
            out[key] = result[key]
    return out


def runs(folder: Path) -> list[dict]:
    """Read every run in the log.

    Args:
        folder: The folder with the log.

    Returns:
        One dictionary for each line, oldest first. Empty when there is no log yet.
    """
    path = folder / NAME
    return [json.loads(text) for text in path.read_text().splitlines() if text.strip()] if path.exists() else []


def missed(folder: Path, saved: dict) -> list[dict]:
    """Find results in progress.json that are newer than the log.

    Args:
        folder: The folder with the log.
        saved: The results in progress.json, by step name.

    Returns:
        The missing runs, oldest first.
    """
    last = {run["test"]: run["date"] for run in runs(folder)}
    return sorted(({"test": name, **{k: result.get(k, "") for k in FIELDS}} for name, result in saved.items()
                   if result.get("date", "") > last.get(name, "")), key=lambda run: run["date"])


def read(folder: Path, saved: Optional[dict] = None) -> dict:
    """Work out each test's status from the log and any newer results in progress.json.

    Args:
        folder: The folder with the log.
        saved: The results in progress.json, by step name.

    Returns:
        One entry for each test that has a recorded result.
    """
    log: dict = {}
    for run in [*runs(folder), *missed(folder, saved or {})]:
        log[run["test"]] = entry(log.get(run["test"], {}), run)
    return log


# Repeating a test on the same code proves nothing new about the parts built on it, so only a real difference counts.
def altered(folder: Path, name: str, date: str) -> bool:
    """Say whether a test failed or its code changed after a date.

    Args:
        folder: The folder with the log.
        name: The test's name.
        date: The date and time to look from.

    Returns:
        False only when a pass from before that date is known, and every later run passed on the same code and computer.
    """
    mine = [run for run in runs(folder) if run["test"] == name]
    before = [run for run in mine if run["date"] <= date]
    if not before or before[-1]["result"] != "passed":
        return True
    return any(any(run[k] != before[-1][k] for k in ("result", "computer", "version")) for run in mine if run["date"] > date)


# Lines are only added, so an earlier result can't be lost or changed by a later one.
def record(folder: Path, name: str, result: str, version: str, computer: str, saved: Optional[dict] = None,
           details: Optional[dict] = None, evidence: Optional[dict] = None) -> None:
    """Add one run to the log, after any that the log missed.

    Args:
        folder: The folder with the log.
        name: The test's name.
        result: "passed" or "failed", or "incomplete" for a full run that left something out.
        version: The short code for what was tested.
        computer: The short code for this computer.
        saved: The earlier results in progress.json, by step name.
        details: Short scores from the test, such as {"job 1": "3 of 3 right"}.
        evidence: Optional structured verification fields (classification, actual_component, profile, etc.).
    """
    now = {"test": name, "result": result, "date": time.strftime("%Y-%m-%d %H:%M"), "computer": computer, "version": version}
    if details:
        now["details"] = details
    if evidence:
        for key in EVIDENCE_FIELDS:
            if key in evidence:
                now[key] = evidence[key]
    lines = [json.dumps(run) + "\n" for run in [*missed(folder, saved or {}), now]]
    with (folder / NAME).open("a") as log:
        log.write("".join(lines))


# The most serious reason comes first, because only one is shown.
def why(known: dict, version: str, computer: str) -> str:
    """Say why a test should run again.

    Args:
        known: The test's entry in the log, or an empty dictionary.
        version: The short code for the code as it is now.
        computer: The short code for this computer.

    Returns:
        The reason, or "" when the last pass still stands.
    """
    if known.get("last_result") in ("failed", "incomplete"):
        return f"{known['last_result']} last time"
    passed = known.get("last_passed")
    if not passed:
        return "never passed"
    if not computer or passed["computer"] != computer:
        return "passed on another computer"
    if passed["version"] != version:
        return "changed since it passed"
    if datetime.now() - datetime.strptime(passed["date"], "%Y-%m-%d %H:%M") > timedelta(days=OLD):
        return f"passed over {OLD} days ago"
    return ""
