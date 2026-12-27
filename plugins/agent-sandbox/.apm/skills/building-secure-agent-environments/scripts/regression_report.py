#!/usr/bin/env python3
"""Make the regression report page from saved results and the HTML template.

Purpose:
    Turns the results that regression.py saved into one web page: a verdict, then every check that ran. The page
    says "Everything passed" only when nothing failed, nothing was left out and nothing waits for the owner.

Usage Examples:
    python3 scripts/regression_report.py temp/regression/results.json
    (regression.py also makes the page itself after every run)

Key Input Dependencies:
    - results.json, written by regression.py: "about", "quick" and "parts"
    - assets/regression-report.html, the template

Key Functions:
    part_state() - Judge one part by its checks.
    verdict() - Choose the headline and explain it.
    check_rows() - Make the list of checks in one part.
    page() - Fill in the template.
    write() - Write the page beside the results.
"""
from __future__ import annotations

import html
import json
import sys
from collections import Counter
from pathlib import Path
from string import Template

TEMPLATE = Path(__file__).resolve().parents[1] / "assets/regression-report.html"
WORDS = {"passed": "Passed", "failed": "Failed", "untested": "Not tested", "info": "Note"}


def part_state(part: dict) -> str:
    """Judge one part by its checks. A part with nothing proven is never a pass.

    Args:
        part: One part of the run, with its list of checks.

    Returns:
        "failed", "untested" or "passed", whichever is the worst found.
    """
    states = {check["state"] for check in part["checks"]}
    return next((s for s in ("failed", "untested", "passed") if s in states), "untested")


def verdict(results: dict) -> tuple[str, str, str]:
    """Choose the headline and explain it.

    Args:
        results: Everything regression.py saved.

    Returns:
        The state, the headline and one sentence that says what it means.
    """
    states = [part_state(part) for part in results["parts"]]
    if "failed" in states:
        return "failed", "Something failed", "Open the parts marked Failed below. Don't rely on this version yet."
    if not states or "untested" in states or results["quick"]:
        return ("untested", "Nothing failed, but not everything was tested",
                "Every check that ran passed. The parts marked Not tested, or left out by a quick run, prove nothing yet.")
    return "passed", "Everything passed", "Every built check ran and passed. Parts that aren't built yet are listed as notes."


def check_rows(part: dict) -> str:
    """Make the list of checks in one part.

    Args:
        part: One part of the run, with its list of checks.

    Returns:
        HTML list items, with every value escaped.
    """
    return "".join(f'<li><span class="{c["state"]}">{WORDS[c["state"]]}</span><span>{html.escape(c["text"])}</span></li>'
                   for c in part["checks"])


# Test output is untrusted text, so every value is escaped before it goes into the page.
def page(results: dict) -> str:
    """Fill in the template.

    Args:
        results: Everything regression.py saved.

    Returns:
        The finished page.
    """
    state, headline, meaning = verdict(results)
    counts = Counter(c["state"] for part in results["parts"] for c in part["checks"])
    groups: dict[str, list[str]] = {}
    for part in results["parts"]:
        found = part_state(part)
        shown = "info" if all(c["state"] == "info" for c in part["checks"]) and part["checks"] else found
        time = f'<span class="soft">{part["seconds"]:.0f} s</span>' if part.get("seconds") else ""
        groups.setdefault(part["group"], []).append(
            f'<details{" open" if shown in ("failed", "untested") else ""}><summary><span class="name">{html.escape(part["name"])}'
            f'</span>{time}<span class="{shown}">{WORDS[shown]}</span></summary><ul class="checks">{check_rows(part)}</ul></details>')
    return Template(TEMPLATE.read_text()).substitute(
        state=state, verdict=headline, meaning=meaning, about=html.escape(results["about"]),
        counts="".join(f'<li><b>{counts[s]}</b> <span class="{s}">{WORDS[s].lower()}</span></li>' for s in ("passed", "failed", "untested")),
        groups="\n".join(f"<h2>{html.escape(name)}</h2>\n" + "\n".join(items) for name, items in groups.items()))


def write(source: Path) -> Path:
    """Write the page beside the results.

    Args:
        source: The results.json file.

    Returns:
        The path of the page.
    """
    target = source.with_name("report.html")
    target.write_text(page(json.loads(source.read_text())))
    return target


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: regression_report.py RESULTS.json")
    print(write(Path(sys.argv[1])))
