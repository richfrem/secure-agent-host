#!/usr/bin/env python3
"""Scan every script for common mistakes, and prove the secret scan finds a planted key.

Purpose:
    Runs ShellCheck on the shell scripts, Semgrep on the Python files, and Gitleaks on a made-up key. A scanner
    that isn't installed shows as not tested, never as a pass. Clean scans don't prove the scripts are safe.

Usage Examples:
    python3 tests/test_scanners.py
    REQUIRE_SCANNERS=1 python3 tests/test_scanners.py    (a missing scanner is a failure; used on GitHub)

Key Input Dependencies:
    - shellcheck, semgrep and gitleaks
    - Semgrep's Python rules, in ~/Library/Caches/secure-agent-host/semgrep-python.yml or the file named by SCAN_RULES.
      To get or update them: curl -fsSL https://semgrep.dev/c/p/python -o THAT_FILE
      They stay out of this project, because their licence limits sharing them
    - git, to list the files

Key Functions:
    listed() - List the project's files of one kind.
    ScannersTest.need() - Skip or fail when something isn't there.
    ScannersTest.test_shell_scripts() - ShellCheck finds nothing in any shell script.
    ScannersTest.test_python_files() - Semgrep reads every Python file and finds nothing.
    ScannersTest.test_a_planted_key_is_found() - Gitleaks refuses a made-up key that is ready to commit, and hides it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = Path(os.environ.get("SCAN_RULES") or Path.home() / "Library/Caches/secure-agent-host/semgrep-python.yml")


def listed(kind: str) -> list[str]:
    """List the project's files of one kind.

    Args:
        kind: A pattern such as "*.py".

    Returns:
        Names of the files git tracks or would track.
    """
    done = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", kind], cwd=ROOT, check=True, capture_output=True, text=True)
    return sorted(name for name in set(done.stdout.splitlines()) if (ROOT / name).is_file())


# Nothing is sent anywhere: Semgrep's reporting is off and its rules are read from a file.
class ScannersTest(unittest.TestCase):
    """The scanners, run on this project."""

    def need(self, there: bool, what: str) -> None:
        """Skip or fail when something isn't there.

        Args:
            there: Whether it was found.
            what: Its name.
        """
        if not there and os.environ.get("REQUIRE_SCANNERS"):
            self.fail(f"{what} is missing")
        if not there:
            self.skipTest(f"{what} is missing. The top of tests/test_scanners.py says what is needed")

    def test_shell_scripts(self) -> None:
        """ShellCheck finds nothing in any shell script."""
        self.need(bool(shutil.which("shellcheck")), "shellcheck")
        names = listed("*.sh")
        self.assertTrue(names)
        done = subprocess.run(["shellcheck", "-f", "gcc", *names], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    # Semgrep leaves out test folders by default, so every file is named and the count is compared.
    def test_python_files(self) -> None:
        """Semgrep reads every Python file and finds nothing."""
        self.need(bool(shutil.which("semgrep")), "semgrep")
        self.need(RULES.is_file(), "Semgrep's rule file")
        names = listed("*.py")
        done = subprocess.run(["semgrep", "scan", "--metrics", "off", "--disable-version-check", "--x-ignore-semgrepignore-files",
                               "--config", str(RULES), "--json", "--quiet", *names], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        result = json.loads(done.stdout)
        self.assertEqual(sorted(result["paths"]["scanned"]), names)
        self.assertEqual(result["errors"], [])
        found = [f"{each['path']}:{each['start']['line']} {each['check_id'].split('.')[-1]}" for each in result["results"]]
        self.assertEqual(found, [])

    # The key is made up and put together here, so this file doesn't set off the scan itself.
    def test_a_planted_key_is_found(self) -> None:
        """Gitleaks refuses a made-up key that is ready to commit, and hides it."""
        self.need(bool(shutil.which("gitleaks")), "gitleaks")
        key = "ghp_" + "x7Kq2mVb9TzR4nWc8YpL" + "1sJd6HfG3aEu"
        with tempfile.TemporaryDirectory() as folder:
            for text, code in (("nothing here\n", 0), (f'token = "{key}"\n', 1)):
                subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
                (Path(folder) / "settings.txt").write_text(text)
                subprocess.run(["git", "add", "settings.txt"], cwd=folder, check=True)
                done = subprocess.run(["gitleaks", "git", "--pre-commit", "--staged", "--redact", "--no-banner", "--verbose", "."],
                                      cwd=folder, capture_output=True, text=True)
                self.assertEqual(done.returncode, code, done.stdout + done.stderr)
                self.assertNotIn(key, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
