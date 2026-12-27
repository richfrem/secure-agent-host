#!/usr/bin/env python3
"""Compare the agents that could run in the envelope, using facts read from GitHub now.

Purpose:
    Helps the owner choose an agent, or decide whether to switch. For each agent it shows the latest release, the last
    code update and the published security problems. It installs nothing, changes nothing and never picks a winner.

Usage Examples:
    python3 scripts/compare_agents.py                    compare every agent on the list
    python3 scripts/compare_agents.py hermes goose       compare only these
    python3 scripts/compare_agents.py --repo OWNER/NAME  look at one agent that isn't on the list

Key Input Dependencies:
    - assets/agents.json, the starting list and which agent is in use (read)
    - api.github.com, public pages only, with no account or key. It allows about 20 agents an hour
    - Python standard library only: json, re, sys, urllib, collections, datetime, pathlib
    - references/choosing-an-agent.md explains how to use the result

Key Functions:
    fetch() - Read one public GitHub page as JSON.
    facts() - Collect one agent's release, last update and security problems.
    problems() - Put the security problems into a few words.
    show() - Print one agent, with a warning for anything the owner should look at.
    main() - Compare the agents that were asked for, and return the exit code.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LIST = json.loads((Path(__file__).resolve().parents[1] / "assets" / "agents.json").read_text())
QUIET_DAYS = 30  # no code update for this long is worth a warning, because flaws may go unfixed
PAGE = 100       # GitHub sends at most this many security problems at once


def fetch(path: str) -> Any:
    """Read one public GitHub page as JSON.

    Args:
        path: The part of the address after api.github.com/repos/.

    Returns:
        The page's content.
    """
    request = urllib.request.Request(f"https://api.github.com/repos/{path}", headers={"User-Agent": "agent-comparison"})
    with urllib.request.urlopen(request, timeout=20) as reply:
        return json.load(reply)


# A project without a stable release is normal, so that one error isn't a failure. Any other error is.
def facts(repo: str) -> dict[str, Any]:
    """Collect one agent's release, last update and security problems.

    Args:
        repo: The project on GitHub, as OWNER/NAME.

    Returns:
        The release, the days since the last code update, whether the project is closed, and the security problems.
    """
    about = fetch(repo)
    try:
        latest = fetch(f"{repo}/releases/latest")
        release = f"{latest['tag_name']}, {latest['published_at'][:10]}"
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        release = "none marked as stable"
    updated = datetime.fromisoformat(about["pushed_at"].replace("Z", "+00:00"))
    return {"release": release, "quiet": (datetime.now(timezone.utc) - updated).days, "closed": about["archived"],
            "advisories": fetch(f"{repo}/security-advisories?per_page={PAGE}")}


def problems(advisories: list[dict[str, Any]]) -> str:
    """Put the security problems into a few words.

    Args:
        advisories: The published security problems, as GitHub lists them.

    Returns:
        The number, how many of each severity, and the newest date.
    """
    if not advisories:
        return "none published. That can also mean nobody has looked"
    counts = Counter(item["severity"] or "unrated" for item in advisories)
    parts = ", ".join(f"{counts[level]} {level}" for level in ("critical", "high", "medium", "low", "unrated") if counts[level])
    start = f"{PAGE} or more. The newest {PAGE}:" if len(advisories) == PAGE else f"{len(advisories)}"
    return f"{start} ({parts}), newest {max(item['published_at'] for item in advisories)[:10]}"


# Warnings come last, so they are the last thing the owner reads about an agent.
def show(repo: str, found: dict[str, Any], listed: dict[str, str], chosen: bool) -> None:
    """Print one agent, with a warning for anything the owner should look at.

    Args:
        repo: The project on GitHub, as OWNER/NAME.
        found: The result of facts().
        listed: The agent's entry in agents.json, or an empty dictionary when it isn't listed.
        chosen: True for the agent in use now.
    """
    print(f"\n{listed.get('name', repo)}{'  (chosen)' if chosen else ''}")
    print(f"  Latest release:    {found['release']}")
    print(f"  Security problems: {problems(found['advisories'])}")
    print(f"  Read them:         https://github.com/{repo}/security/advisories")
    if listed:
        print(f"  Jobs:              {listed['jobs']}\n  Web page:          {listed['web_page']}")
        print(f"  Noted {LIST['checked']}:  {listed['note']}")
    if found["closed"]:
        print("  WARNING: the project is closed. Don't choose it.")
    elif found["quiet"] >= QUIET_DAYS:
        print(f"  WARNING: no code update for {found['quiet']} days. Flaws may go unfixed.")


# One agent that can't be read doesn't stop the others, but the exit code says the comparison is incomplete.
def main(arguments: list[str]) -> int:
    """Compare the agents that were asked for.

    Args:
        arguments: Agent names from the list, or --repo and one OWNER/NAME. Nothing means every agent.

    Returns:
        0 when every agent was read, 2 for a wrong name, or 3 when any agent couldn't be read.
    """
    agents = LIST["agents"]
    if arguments[:1] == ["--repo"]:
        if len(arguments) != 2 or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", arguments[1]):
            print("Give one project as OWNER/NAME.")
            return 2
        wanted = {arguments[1]: {"repo": arguments[1]}}
    elif set(arguments) <= set(agents):
        wanted = {name: agents[name] for name in arguments or agents}
    else:
        print("Not on the list. Names: " + ", ".join(agents))
        return 2
    missed = []
    for name, agent in wanted.items():
        try:
            show(agent["repo"], facts(agent["repo"]), agents.get(name, {}), name == LIST["chosen"])
        except (OSError, ValueError, KeyError) as error:
            missed.append(name)
            print(f"\n{agent.get('name', name)}\n  NOT CHECKED: {error}")
    print("\nA low count isn't proof of safety. Next: references/choosing-an-agent.md")
    return 3 if missed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
