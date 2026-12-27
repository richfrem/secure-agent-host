"""The agent is pinned to one exact release, and GitHub watches that pin for updates.

Purpose:
    Checks that agent/Containerfile names an exact version with its fingerprint, that it is the chosen agent,
    and that Dependabot looks in that folder. It downloads nothing and doesn't build the image.

Usage Examples:
    python3 tests/test_agent_image.py               run these tests alone
    python3 -m unittest discover -s tests           run every test in the repository

Key Input Dependencies:
    - agent/Containerfile and .github/dependabot.yml
    - assets/agents.json in the building-secure-agent-environments skill, for the chosen agent
    - Python standard library only: json, re, unittest, pathlib

Key Functions:
    AgentImage.test_every_image_is_pinned() - Checks each image has an exact version and a fingerprint.
    AgentImage.test_it_is_the_chosen_agent() - Checks the pinned image belongs to the chosen agent.
    AgentImage.test_updates_are_watched() - Checks Dependabot looks in the agent folder, and waits after a release.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS = ROOT / "plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/assets/agents.json"
IMAGES = re.findall(r"^FROM\s+(\S+)", (ROOT / "agent/Containerfile").read_text(), re.MULTILINE)


# A name such as "latest" can point to a different program tomorrow. A fingerprint can't.
class AgentImage(unittest.TestCase):
    """Tests for the agent's pinned release."""

    def test_every_image_is_pinned(self) -> None:
        """Checks each image has an exact version and a fingerprint."""
        self.assertTrue(IMAGES)
        for image in IMAGES:
            self.assertRegex(image, r"^[a-z0-9./-]+:v?\d+\.\d+\.\d+@sha256:[0-9a-f]{64}$")

    def test_it_is_the_chosen_agent(self) -> None:
        """Checks the pinned image belongs to the chosen agent."""
        listed = json.loads(AGENTS.read_text())
        self.assertEqual(IMAGES[0].split(":")[0], listed["agents"][listed["chosen"]]["repo"].lower())

    def test_updates_are_watched(self) -> None:
        """Checks Dependabot looks in the agent folder, and waits after a release."""
        settings = (ROOT / ".github/dependabot.yml").read_text()
        self.assertRegex(settings, r"package-ecosystem: docker\b.*\n\s+directory: /agent\n")
        self.assertRegex(settings, r"cooldown:\n\s+default-days: [1-9]")


if __name__ == "__main__":
    unittest.main()
