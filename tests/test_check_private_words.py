#!/usr/bin/env python3
"""Test the private word check with a made-up word list.

Purpose:
    Proves that scripts/check_private_words.py refuses a listed word in a file, a file name or a message, that it
    never prints the word, and that a missing or broken list stops the commit. It uses a throwaway git project.

Usage Examples:
    python3 tests/test_check_private_words.py

Key Input Dependencies:
    - scripts/check_private_words.py
    - git. The owner's real word list is never read

Key Functions:
    WordsTest.setUp() - Make a throwaway git project and word list.
    WordsTest.stage() - Write a file and get it ready to commit.
    WordsTest.check() - Run the script on the throwaway project.
    WordsTest.test_clean_files_pass() - Clean text passes, and part of a longer word isn't a match.
    WordsTest.test_a_listed_word_is_refused_and_not_shown() - Words, phrases and patterns are refused, and the output hides them.
    WordsTest.test_a_file_name_is_checked() - A listed word in a file name is refused, and the name is hidden.
    WordsTest.test_it_reads_what_will_be_committed() - A clean file on disk doesn't hide a private word that is ready to commit.
    WordsTest.test_a_message_is_checked() - A commit message is checked.
    WordsTest.test_a_missing_or_broken_list_stops_the_commit() - No list, an empty list and a broken pattern are never a pass.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_private_words.py"


# Each test gets its own project, so nothing touches the real one.
class WordsTest(unittest.TestCase):
    """The private word check, run the way the commit hook runs it."""

    def setUp(self) -> None:
        """Make a throwaway git project and word list."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "project"
        self.root.mkdir()
        self.words = Path(folder.name) / "words.txt"
        self.words.write_text("# a comment\nZorble\nBlue Lamp\nre:\\bdev-\\d{4}\\b\n")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def stage(self, name: str, text: str) -> None:
        """Write a file and get it ready to commit.

        Args:
            name: The file's name.
            text: What to put in it.
        """
        (self.root / name).write_text(text)
        subprocess.run(["git", "add", "--", name], cwd=self.root, check=True)

    def check(self, *args: str) -> tuple[int, str]:
        """Run the script on the throwaway project.

        Args:
            *args: Extra options.

        Returns:
            The exit code and everything printed.
        """
        done = subprocess.run([sys.executable, str(SCRIPT), "--words", str(self.words), *args], cwd=self.root,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout

    def test_clean_files_pass(self) -> None:
        """Clean text passes, and part of a longer word isn't a match."""
        self.stage("a.md", "The home router. Zorbles and dev-12345 are different words.\n")
        self.assertEqual(self.check()[0], 0)

    def test_a_listed_word_is_refused_and_not_shown(self) -> None:
        """Words, phrases and patterns are refused, and the output hides them."""
        for text in ("my ZORBLE here", "zorble_5G", "a blue lamp", "see dev-1234"):
            with self.subTest(text=text):
                self.stage("a.md", f"fine\n{text}\n")
                for option in ([], ["--all"]):
                    code, out = self.check(*option)
                    self.assertEqual(code, 1)
                    self.assertIn("a.md, line 2", out)
                    self.assertNotRegex(out.lower(), "zorble|blue lamp|dev-1234")

    def test_a_file_name_is_checked(self) -> None:
        """A listed word in a file name is refused, and the name is hidden."""
        self.stage("zorble-notes.md", "fine\n")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertNotIn("zorble", out.lower())

    def test_it_reads_what_will_be_committed(self) -> None:
        """A clean file on disk doesn't hide a private word that is ready to commit."""
        self.stage("a.md", "Zorble\n")
        (self.root / "a.md").write_text("fine\n")
        self.assertEqual(self.check()[0], 1)

    def test_a_message_is_checked(self) -> None:
        """A commit message is checked."""
        message = self.root / "message.txt"
        for text, code in (("fix: the home router", 0), ("fix: the Zorble", 1)):
            message.write_text(text)
            self.assertEqual(self.check("--message", str(message))[0], code)

    def test_a_missing_or_broken_list_stops_the_commit(self) -> None:
        """No list, an empty list and a broken pattern are never a pass."""
        self.stage("a.md", "fine\n")
        for text in ("# only a comment\n", "re:(\n"):
            self.words.write_text(text)
            self.assertEqual(self.check()[0], 2)
        self.words.unlink()
        self.assertEqual(self.check()[0], 2)


if __name__ == "__main__":
    unittest.main()
