"""The agent comparison shows fresh facts, warns about bad signs, and never hides an agent it couldn't check.

Purpose:
    Checks the list of agents, the wording of the security problems, the warnings and the exit codes.
    GitHub is replaced by made-up answers, so no test uses the network.

Usage Examples:
    python3 tests/test_compare_agents.py            run these tests alone
    python3 -m unittest discover -s tests           run every test in this skill

Key Input Dependencies:
    - scripts/compare_agents.py and assets/agents.json
    - references/choosing-an-agent.md, whose first line must name the chosen agent
    - Python standard library only: contextlib, io, sys, unittest, urllib, datetime, pathlib, unittest.mock

Key Functions:
    answers() - Make a stand-in for fetch() that gives made-up facts.
    Compare.run_main() - Run main() with made-up facts, and return its exit code and what it printed.
    Compare.test_the_list_is_complete_and_matches_the_guide() - Checks each entry, and that the guide names the chosen agent.
    Compare.test_problems_are_counted_honestly() - Checks none, a few and a full page of security problems.
    Compare.test_a_quiet_or_closed_project_gets_a_warning() - Checks both warnings, and none for an active project.
    Compare.test_an_agent_that_cannot_be_read_is_not_a_pass() - Checks a failed read is shown and gives exit code 3.
    Compare.test_no_stable_release_is_not_an_error() - Checks a project without a stable release is still shown.
    Compare.test_wrong_names_never_reach_the_network() - Checks a wrong name or address is refused first.
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
import urllib.error
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import compare_agents as compare  # noqa: E402

GUIDE = Path(__file__).parents[1] / "references" / "choosing-an-agent.md"
FLAW = {"severity": "high", "published_at": "2026-12-01T00:00:00Z"}


# Only the three pages that facts() reads are answered.
def answers(days: int = 0, closed: bool = False, release_error: Optional[int] = None) -> Callable[[str], Any]:
    """Make a stand-in for fetch() that gives made-up facts.

    Args:
        days: Days since the last code update.
        closed: True for a closed project.
        release_error: The HTTP error to give for the latest release, or None for a normal answer.

    Returns:
        A function that answers like fetch().
    """
    def reply(path: str) -> Any:
        """Answer one address.

        Args:
            path: The part of the address after api.github.com/repos/.

        Returns:
            The made-up page.
        """
        if path.endswith("releases/latest"):
            if release_error:
                raise urllib.error.HTTPError(path, release_error, "made up", None, None)
            return {"tag_name": "v1", "published_at": "2026-12-01T00:00:00Z"}
        if "security-advisories" in path:
            return [FLAW]
        return {"pushed_at": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(), "archived": closed}
    return reply


# Every test replaces fetch(), so none of them depends on GitHub or on today's facts.
class Compare(unittest.TestCase):
    """Tests for the agent comparison."""

    def run_main(self, arguments: list[str], fetch: Any) -> tuple[int, str]:
        """Run main() with made-up facts.

        Args:
            arguments: What the owner typed.
            fetch: The stand-in for fetch().

        Returns:
            The exit code and what was printed.
        """
        said = io.StringIO()
        with mock.patch.object(compare, "fetch", side_effect=fetch), contextlib.redirect_stdout(said):
            return compare.main(arguments), said.getvalue()

    def test_the_list_is_complete_and_matches_the_guide(self) -> None:
        """Checks each entry has every fact, and that the guide names the chosen agent."""
        agents = compare.LIST["agents"]
        for name, agent in agents.items():
            self.assertEqual(set(agent), {"name", "repo", "jobs", "web_page", "note"}, name)
        self.assertIn(f"**In use: {agents[compare.LIST['chosen']]['name']}", GUIDE.read_text())

    def test_problems_are_counted_honestly(self) -> None:
        """Checks none, a few and a full page of security problems."""
        self.assertIn("nobody has looked", compare.problems([]))
        self.assertEqual(compare.problems([FLAW, {**FLAW, "severity": None}]), "2 (1 high, 1 unrated), newest 2026-12-01")
        self.assertIn("100 or more", compare.problems([FLAW] * 100))

    def test_a_quiet_or_closed_project_gets_a_warning(self) -> None:
        """Checks both warnings, and none for an active project."""
        self.assertNotIn("WARNING", self.run_main(["hermes"], answers())[1])
        self.assertIn("no code update for 46 days", self.run_main(["hermes"], answers(days=46))[1])
        self.assertIn("project is closed", self.run_main(["hermes"], answers(closed=True))[1])

    def test_an_agent_that_cannot_be_read_is_not_a_pass(self) -> None:
        """Checks a failed read is shown and gives exit code 3."""
        for fetch in (urllib.error.URLError("offline"), answers(release_error=403)):
            code, said = self.run_main(["hermes"], fetch)
            self.assertEqual(code, 3)
            self.assertIn("NOT CHECKED", said)

    def test_no_stable_release_is_not_an_error(self) -> None:
        """Checks a project without a stable release is still shown."""
        code, said = self.run_main(["--repo", "someone/agent"], answers(release_error=404))
        self.assertEqual(code, 0)
        self.assertIn("none marked as stable", said)

    def test_wrong_names_never_reach_the_network(self) -> None:
        """Checks a wrong name or address is refused before anything is read."""
        for arguments in (["nobody"], ["--repo"], ["--repo", "a/b/c"], ["--repo", "../x?y"]):
            self.assertEqual(self.run_main(arguments, AssertionError("used the network"))[0], 2, arguments)


if __name__ == "__main__":
    unittest.main()
