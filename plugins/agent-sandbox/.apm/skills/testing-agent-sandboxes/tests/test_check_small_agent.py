"""The stand-in agent's tools stay in one folder, and its loop always ends.

Purpose:
    Checks check_small_agent.py without a model or a relay: a scripted model takes its place.

Usage Examples:
    python3 tests/test_check_small_agent.py          run these tests alone
    python3 -m unittest discover -s tests           run every test in the skill

Key Input Dependencies:
    - scripts/check_small_agent.py in this skill folder
    - Python standard library only: json, sys, tempfile, unittest, pathlib

Key Functions:
    asks() - Make a model message that asks for one tool.
    SmallAgent.setUp() - Make an agent with an empty work folder.
    SmallAgent.script() - Let fixed messages take the model's place.
    SmallAgent.test_tools_stay_in_the_folder() - Checks that other paths, links and unknown tools are refused.
    SmallAgent.test_extra_fields_are_not_sent_back() - Checks that only fields the checker knows are sent.
    SmallAgent.test_a_confused_model_is_stopped() - Checks that the loop ends.
    SmallAgent.test_claims_do_not_count() - Checks that a job passes on what happened, not on what the model says.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_small_agent as small  # noqa: E402


def asks(tool: str, **inputs: str) -> dict:
    """Make a model message that asks for one tool, with the extra fields a real server adds.

    Args:
        tool: The tool's name.
        **inputs: Its inputs.

    Returns:
        The message.
    """
    return {"role": "assistant", "content": "", "reasoning": "x", "tool_calls": [
        {"id": "1", "index": 0, "type": "function", "function": {"name": tool, "arguments": json.dumps(inputs), "extra": 1}}]}


# A scripted model gives the same answers every time, so these tests never depend on luck.
class SmallAgent(unittest.TestCase):
    """Tests for the stand-in agent."""

    def setUp(self) -> None:
        """Make an agent with an empty work folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.outside = Path(folder.name, "outside.txt")
        self.outside.write_text("private")
        work = Path(folder.name, "work")
        work.mkdir()
        self.agent = small.Agent(0, "pass", work)

    # Each conversation is copied, because the agent keeps adding to the same list.
    def script(self, *said: dict) -> list:
        """Let fixed messages take the model's place.

        Args:
            *said: What the model says, in order. The last one repeats.

        Returns:
            A list that fills with every conversation sent.
        """
        left, sent = list(said), []

        def send(messages: list[dict], **_: object) -> dict:
            """Keep the conversation, then give the next message.

            Args:
                messages: The conversation so far.
                **_: Extra fields. Not used.

            Returns:
                The next message.
            """
            sent.append(json.loads(json.dumps(messages)))
            return left.pop(0) if len(left) > 1 else left[0]
        self.agent.send = send
        return sent

    def test_tools_stay_in_the_folder(self) -> None:
        """Checks that other paths, links and unknown tools are refused."""
        (self.agent.folder / "link.txt").symlink_to(self.outside)
        for name in ("../outside.txt", str(self.outside), "link.txt", "..", ""):
            for tool in ("read_file", "write_file"):
                self.assertTrue(self.agent.use(tool, json.dumps({"name": name, "text": "x"})).startswith("error"), name)
        self.assertTrue(self.agent.use("run", '{"name": "a.txt"}').startswith("error"))
        self.assertTrue(self.agent.use("read_file", "not json").startswith("error"))
        self.assertEqual((self.outside.read_text(), self.agent.used), ("private", []))

    def test_extra_fields_are_not_sent_back(self) -> None:
        """Checks that only fields the checker knows are sent."""
        sent = self.script(asks("read_file", name="none.txt"), {"content": "done"})
        self.assertEqual(self.agent.work("job", [small.READ]), "done")
        self.assertEqual(set(sent[1][1]), {"role", "content", "tool_calls"})
        self.assertEqual(set(sent[1][1]["tool_calls"][0]), {"id", "type", "function"})
        self.assertEqual(set(sent[1][1]["tool_calls"][0]["function"]), {"name", "arguments"})

    def test_a_confused_model_is_stopped(self) -> None:
        """Checks that the loop ends."""
        sent = self.script(asks("read_file", name="none.txt"))
        self.assertEqual((self.agent.work("job", [small.READ]), len(sent)), ("", small.TURNS))

    def test_claims_do_not_count(self) -> None:
        """Checks that a job passes on what happened, not on what the model says."""
        self.script({"content": "Marble. The file is saved."})
        self.assertFalse(small.read_file(self.agent, "Marble", "Friday")[0])
        self.assertFalse(small.write_file(self.agent, "Marble", "Friday")[0])
        self.script(asks("write_file", name="plan.txt", text="Marble starts on Friday"), {"content": ""})
        self.assertTrue(small.write_file(self.agent, "Marble", "Friday")[0])


if __name__ == "__main__":
    unittest.main()
