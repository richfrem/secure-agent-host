#!/usr/bin/env python3
"""Test that a direct push to main is refused, with a throwaway project and a throwaway remote.

Purpose:
    Proves that scripts/refuse_direct_push.sh stops every way of pushing to main, including a commit that is already
    on the remote under another branch, and that pushing other branches still works.

Usage Examples:
    python3 tests/test_refuse_direct_push.py

Key Input Dependencies:
    - scripts/refuse_direct_push.sh
    - git. Nothing is sent over the network

Key Functions:
    PushTest.git() - Run a git command in the throwaway project.
    PushTest.setUp() - Make a project with the hook, and a remote that already has main.
    PushTest.test_a_branch_can_be_pushed() - Other branches work, even with "main" in the name.
    PushTest.test_main_is_refused() - Every way of naming main is refused, and main doesn't move.
"""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "scripts/refuse_direct_push.sh"


# Each test has its own remote folder, so the real project is never pushed.
class PushTest(unittest.TestCase):
    """Real pushes to a throwaway remote."""

    def git(self, *args: str) -> subprocess.CompletedProcess:
        """Run a git command in the throwaway project.

        Args:
            *args: The command's words.

        Returns:
            The finished command, with its output.
        """
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=self.work,
                              text=True, capture_output=True)

    def setUp(self) -> None:
        """Make a project with the hook, and a remote that already has main."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name) / "work"
        self.work.mkdir()
        subprocess.run(["git", "init", "-q", "--bare", "../remote"], cwd=self.work, check=True)
        for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", "../remote"], ["commit", "-q", "--allow-empty", "-m", "one"],
                     ["push", "-q", "origin", "main"], ["commit", "-q", "--allow-empty", "-m", "two"]):
            self.assertEqual(self.git(*args).returncode, 0)
        (self.work / ".git/hooks/pre-push").symlink_to(HOOK)

    def test_a_branch_can_be_pushed(self) -> None:
        """Other branches work, even with "main" in the name."""
        for name in ("work", "main-menu", "fix/main"):
            self.assertEqual(self.git("push", "origin", f"HEAD:refs/heads/{name}").returncode, 0, name)

    def test_main_is_refused(self) -> None:
        """Every way of naming main is refused, and main doesn't move."""
        self.git("push", "origin", "HEAD:refs/heads/work")  # the commit is on the remote already
        before = self.git("ls-remote", "origin", "refs/heads/main").stdout
        for ways in (["main"], ["HEAD:main"], ["HEAD:refs/heads/work2", "HEAD:refs/heads/main"], ["--force", "main"], [":main"], ["--all"]):
            with self.subTest(push=ways):
                done = self.git("push", "origin", *ways)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("no direct push to main", done.stderr)
        self.assertEqual(self.git("ls-remote", "origin", "refs/heads/main").stdout, before)


if __name__ == "__main__":
    unittest.main()
