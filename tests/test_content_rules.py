#!/usr/bin/env python3
"""Unit tests for scripts/content_rules.py, the rules for files from an untrusted agent.

Purpose:
    Checks that hidden characters are found and shown, that names a Mac would mix up compare equal, and that the risky
    names still cover the files that tools and agents obey.

Usage Examples:
    python3 tests/test_content_rules.py

Key Input Dependencies:
    - scripts/content_rules.py
    - Python standard library only

Key Functions:
    Rules.test_hidden_characters() - Find and show characters that disguise text.
    Rules.test_names_and_text() - Compare names as a Mac does, and refuse bytes that aren't text.
    Rules.test_risky_names_are_covered() - Keep the names that matter most on the list.
"""
from __future__ import annotations

import sys
import unittest
from fnmatch import fnmatchcase
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import content_rules as rules  # noqa: E402


# The export's and the code review's own tests cover how the rules are used.
class Rules(unittest.TestCase):
    """The shared rules, on made-up text."""

    def test_hidden_characters(self) -> None:
        """Find and show characters that disguise text."""
        self.assertEqual(rules.disguising("a\u202eb\u200bc"), ["<U+202E>", "<U+200B>"])
        self.assertEqual(rules.disguising("plain\ttext\r"), [])
        self.assertEqual(rules.shown("a\u202eb"), "a<U+202E>b")
        self.assertTrue(rules.hidden("\u00a0"))
        self.assertFalse(rules.hidden("\u00e9"))

    def test_names_and_text(self) -> None:
        """Compare names as a Mac does, and refuse bytes that aren't text."""
        self.assertEqual(rules.fold("CAF\u00c9.md"), rules.fold("cafe\u0301.md"))
        self.assertTrue(rules.is_text("caf\u00e9".encode()))
        self.assertFalse(rules.is_text(b"a\0b"))
        self.assertFalse(rules.is_text(b"\xff\xfe"))

    def test_risky_names_are_covered(self) -> None:
        """Keep the names that matter most on the list."""
        patterns = [pattern for _, names in rules.RISKS for pattern in names.split()]
        for name in ("claude.md", "agents.md", "skill.md", ".mcp.json", ".vscode", ".github", "package.json", "makefile", ".env"):
            self.assertTrue(any(fnmatchcase(name, pattern) for pattern in patterns), name)


if __name__ == "__main__":
    unittest.main()
