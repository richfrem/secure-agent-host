#!/usr/bin/env python3
"""Check agent_accounts.py without creating an account or asking for a password.

Purpose:
    Uses pretend accounts, temporary folders and pretend commands. The real accounts are never touched.

Usage Examples:
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/agent_accounts.py
    - Python standard library only

Key Functions:
    person() - Make a pretend account record.
    AgentAccounts.setUp() - Hide what the script prints.
    AgentAccounts.test_only_a_clear_answer_about_admin_counts() - Checks yes, no, an error and an empty answer.
    AgentAccounts.test_a_folder_open_to_the_group_is_not_closed() - Checks folder modes, a wrong owner, a link and a missing folder.
    AgentAccounts.test_look_and_check_report_the_worst() - Checks missing, unclear, administrator, open and right accounts.
    AgentAccounts.test_create_stops_without_a_yes_or_an_administrator() - Checks that nothing runs before the owner agrees.
    AgentAccounts.test_create_stops_at_the_first_problem() - Checks that one failure isn't repeated for each account.
    AgentAccounts.test_the_new_password_never_reaches_a_command() - Checks the commands that add an account.
    AgentAccounts.test_opens_needs_a_real_refusal() - Checks that only 'Permission denied' counts as refused.
    AgentAccounts.test_prove_needs_a_working_control() - Checks a pass, a way in, an unclear answer and a test that never ran.
    AgentAccounts.test_the_plan_has_the_same_names() - Checks the script against the plan, when the project is here.
"""
from __future__ import annotations

import os
import pwd
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import agent_accounts as a  # noqa: E402


def person(name: str, home: str = "/nowhere") -> pwd.struct_passwd:
    """Make a pretend account record.

    Args:
        name: The account's name.
        home: Its home folder.

    Returns:
        The record, with this user's own number.
    """
    return pwd.struct_passwd((name, "*", os.getuid(), 20, name, home, "/bin/zsh"))


# Every command is replaced, so a mistake here can't add an account.
class AgentAccounts(unittest.TestCase):
    """The four accounts, with pretend commands."""

    def setUp(self) -> None:
        """Hide what the script prints."""
        patch = mock.patch("builtins.print")
        patch.start()
        self.addCleanup(patch.stop)

    def test_only_a_clear_answer_about_admin_counts(self) -> None:
        """Checks yes, no, an error and an empty answer."""
        for text, want in (("user is a member of the group\n", True), ("user is not a member of the group\n", False), ("", None),
                           ("Unable to find user\n", None)):
            with self.subTest(text=text), mock.patch.object(a.subprocess, "run", return_value=mock.Mock(stdout=text)):
                self.assertIs(a.is_admin("x"), want)

    def test_a_folder_open_to_the_group_is_not_closed(self) -> None:
        """Checks folder modes, a wrong owner, a link and a missing folder."""
        for mode, want in ((0o40700, True), (0o40750, False), (0o40701, False)):
            with self.subTest(mode=oct(mode)), mock.patch.object(a.os, "lstat", return_value=mock.Mock(st_mode=mode, st_uid=501)):
                self.assertIs(a.closed("/Users/x", 501), want)
        with tempfile.TemporaryDirectory() as home:  # Python makes this folder closed to everyone else
            self.assertIs(a.closed(home, os.getuid()), True)
            self.assertIs(a.closed(home, os.getuid() + 1), False)
            os.symlink(home, f"{home}/link")
            self.assertIs(a.closed(f"{home}/link", os.getuid()), False)
            self.assertIsNone(a.closed(f"{home}/missing", os.getuid()))

    def test_look_and_check_report_the_worst(self) -> None:
        """Checks missing, unclear, administrator, open and right accounts."""
        for user, admin, private, want in ((None, False, True, 3), (person("x"), None, True, 3), (person("x"), False, None, 3),
                                           (person("x"), True, True, 1), (person("x"), False, False, 1), (person("x"), False, True, 0)):
            with self.subTest(want=want, admin=admin, private=private), mock.patch.object(a, "find", return_value=user), \
                    mock.patch.object(a, "is_admin", return_value=admin), mock.patch.object(a, "closed", return_value=private):
                self.assertEqual(a.look("agenthost"), want)
        for codes, want in (([0, 0, 0, 0], 0), ([0, 3, 0, 0], 3), ([3, 0, 1, 0], 1)):
            with mock.patch.object(a, "look", side_effect=codes), mock.patch.object(a, "closed", return_value=True):
                self.assertEqual(a.check(), want)

    def test_create_stops_without_a_yes_or_an_administrator(self) -> None:
        """Checks that nothing runs before the owner agrees."""
        for admin, answer in ((False, "y"), (None, "y"), (True, ""), (True, "n")):
            with self.subTest(admin=admin, answer=answer), mock.patch.object(a, "is_admin", return_value=admin), \
                    mock.patch("builtins.input", return_value=answer), mock.patch.object(a.subprocess, "run") as run:
                self.assertEqual(a.create(), 3)
                run.assert_not_called()

    def test_create_stops_at_the_first_problem(self) -> None:
        """Checks that one failure isn't repeated for each account."""
        with mock.patch.object(a, "is_admin", return_value=True), mock.patch.object(a, "find", return_value=None), \
                mock.patch("builtins.input", return_value="y"), mock.patch.object(a, "add", side_effect=[0, 1]) as add:
            self.assertEqual(a.create(), 1)
        self.assertEqual(add.call_count, 2)

    def test_the_new_password_never_reaches_a_command(self) -> None:
        """Checks the commands that add an account: macOS asks for the password, and -admin is never used."""
        with mock.patch.object(a, "find", return_value=person("agenthost")), mock.patch("builtins.input", return_value="y"), \
                mock.patch.object(a, "look", return_value=0), mock.patch.object(a, "close_home") as close, \
                mock.patch.object(a.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            self.assertEqual(a.add("agenthost"), 0)
        made = run.call_args_list[1][0][0]
        self.assertEqual(made[-2:], ["-password", "-"])
        self.assertNotIn("-admin", made)
        close.assert_called_once()

    def test_opens_needs_a_real_refusal(self) -> None:
        """Checks that only 'Permission denied' counts as refused."""
        for code, error, want in ((0, "", True), (1, "ls: /Users/x: Permission denied", False), (1, "sudo: a password is required", None),
                                  (1, "ls: /Users/x: No such file or directory", None)):
            with self.subTest(error=error), mock.patch.object(a.subprocess, "run", return_value=mock.Mock(returncode=code, stderr=error)):
                self.assertIs(a.opens("agenthost", "/Users/x"), want)

    # The first item says what each account gets for its own folder, the second for everyone else's.
    def test_prove_needs_a_working_control(self) -> None:
        """Checks a pass, a way in, an unclear answer and a test that never ran."""
        for own, others, want in ((True, False, 0), (True, True, 1), (True, None, 3), (None, False, 3), (False, False, 3)):
            with self.subTest(own=own, others=others), mock.patch.object(a, "find", side_effect=lambda n: person(n, f"/Users/{n}")), \
                    mock.patch.object(a.subprocess, "run", return_value=mock.Mock(returncode=0)), \
                    mock.patch.object(a, "opens", side_effect=lambda n, home, own=own, others=others: own if home == f"/Users/{n}" else others):
                self.assertEqual(a.prove(), want)

    def test_the_plan_has_the_same_names(self) -> None:
        """Checks the script against the plan, when the project is here."""
        plan = next((p / "implementation/plan.md" for p in Path(__file__).resolve().parents if (p / "implementation/plan.md").is_file()), None)
        if not plan:
            self.skipTest("this skill is installed without the project")
        text = plan.read_text(encoding="utf-8")
        for name in a.ACCOUNTS:
            self.assertIn(f"| `{name}` |", text)


if __name__ == "__main__":
    unittest.main()
