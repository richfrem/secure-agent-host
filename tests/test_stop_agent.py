"""Test the stop script's refusals and its list of running programs. Stops nothing.

Purpose:
    Tests the refusal rules and the list of running programs in scripts/stop_agent.py, with the Mac's
    account and process tools replaced by stand-ins. It proves that the script refuses root, system accounts,
    administrators and the owner's account, accepts only a clear standard account, lists only one account's
    live programs, and stops nothing when it refuses.

Usage Examples:
    python3 tests/test_stop_agent.py
    python3 -m unittest discover -s tests    (runs every test in the repository)

Key Input Dependencies:
    - scripts/stop_agent.py, loaded from its file path
    - Python standard library only: importlib.util, os, plistlib, pwd, tempfile, unittest, pathlib, unittest.mock
    - No real account, process or signal is used. The tests stop nothing

Key Functions:
    StopTest.test_refuses_accounts_it_must_never_stop() - Proves root, system accounts, the owner's account and an empty name are refused.
    StopTest.test_only_a_clear_standard_account_is_accepted() - Proves only a clear, non-admin standard account is accepted.
    StopTest.test_lists_only_that_accounts_live_programs() - Proves the program list keeps one account's live programs and drops zombies.
    StopTest.test_odd_program_names_are_still_counted() - Proves a program with no name, or with broken text in it, is still listed.
    StopTest.test_an_unreadable_list_is_never_stopped() - Proves an empty program list isn't read as 'nothing is running'.
    StopTest.clock() - Makes a pretend clock, so no test has to wait.
    StopTest.test_a_service_that_keeps_coming_back_is_reported() - Proves a program that restarts itself isn't called stopped.
    StopTest.test_a_slow_restart_is_caught() - Proves a program that comes back after 10 seconds is ended.
    StopTest.test_a_timed_job_added_at_the_last_moment_is_caught() - Proves the timed jobs are switched off again after the programs end.
    StopTest.test_finds_background_services_of_the_account() - Proves only that account's background services are unloaded.
    StopTest.test_refusal_stops_nothing() - Proves a refused account never reaches sudo or the stop.
    StopTest.test_the_person_at_the_screen_is_never_stopped() - Proves the account signed in at the screen is refused.
    StopTest.test_timed_jobs_are_saved_and_switched_off() - Proves timed jobs are saved, then switched off.
    StopTest.test_a_standard_account_is_told_how() - Proves a standard account gets the command to run.
    StopTest.test_a_missing_account_name_is_a_refusal() - Proves a mistyped command isn't read as 'still running'.
"""
from __future__ import annotations

import importlib.util
import os
import plistlib
import pwd
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "stop_agent.py"
spec = importlib.util.spec_from_file_location("stop_agent", SCRIPT)
stop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stop)


# Only the refusal rules and the program list are tested here. Nothing is stopped.
class StopTest(unittest.TestCase):
    """The stop script's refusals and program list, tested with stand-ins for the Mac's tools."""

    @unittest.skipUnless(sys.platform == "darwin", "asks macOS who is an administrator")
    def test_refuses_accounts_it_must_never_stop(self) -> None:
        """Proves root, system accounts, the owner's account and an empty name are refused."""
        me = pwd.getpwuid(os.getuid()).pw_name
        for name in ("root", "_www", "nobody", "no-such-account", me, ""):
            self.assertIsNotNone(stop.refusal(name, os.getuid()), name)

    def test_only_a_clear_standard_account_is_accepted(self) -> None:
        """Proves only a clear, non-admin standard account is accepted, and an unclear answer is refused."""
        user = mock.Mock(pw_uid=777)
        for answer, accepted in (("user is not a member of the group", True), ("user is a member of the group", False), ("", False)):
            with mock.patch.object(stop.pwd, "getpwnam", return_value=user), mock.patch.object(stop, "run", return_value=answer):
                self.assertEqual(stop.refusal("agent", 501) is None, accepted, answer)

    def test_lists_only_that_accounts_live_programs(self) -> None:
        """Proves the program list keeps one account's live programs and those it started as root, and drops zombies and other accounts."""
        rows = ("    0     0   1 S    /sbin/launchd\n  777   777  10 S    /bin/a b\n  777   777  11 Z    (dead)\n  501   501  12 S    /bin/mine\n"
                " 7770  7770  13 S    /bin/other\n    0   777  14 S    /sbin/ping x\n    0   501  15 S    /sbin/ping y\n")
        with mock.patch.object(stop, "run", return_value=rows):
            self.assertEqual(stop.running(777), [(10, "/bin/a b"), (14, "/sbin/ping x")])

    # The whole script runs here with stand-ins, so no real program is signalled.
    def test_an_unreadable_list_is_never_stopped(self) -> None:
        """Proves an empty program list gives 'not checked', and the programs are still told to stop."""
        with mock.patch.object(stop, "run", return_value=""):
            self.assertIsNone(stop.running(777))
        with mock.patch.object(stop, "refusal", return_value=None), mock.patch.object(stop.os, "getuid", return_value=0), \
                mock.patch.object(stop.pwd, "getpwnam", return_value=mock.Mock(pw_uid=777)), mock.patch.object(stop, "run", return_value=""), \
                mock.patch.object(stop.pwd, "getpwuid"), mock.patch.object(stop, "timers_off", return_value=15), \
                mock.patch.object(stop, "end") as end, mock.patch.object(stop, "unload"), mock.patch.object(stop, "time", self.clock()), \
                mock.patch.object(stop.sys, "argv", ["x", "agent"]), mock.patch("builtins.print"):
            self.assertEqual(stop.main(), 3)
        end.assert_called()

    def clock(self) -> mock.Mock:
        """Make a pretend clock that moves only when the script sleeps, so no test has to wait.

        Returns:
            A stand-in for the time module, starting at 0.
        """
        now = [0.0]
        return mock.Mock(time=lambda: now[0], monotonic=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))

    def test_odd_program_names_are_still_counted(self) -> None:
        """Proves a program with no name, or with broken text in it, is still listed."""
        rows = b"    0     0   1 S    /sbin/launchd\n  777   777  10 S\n  777   777  11 S    bad\xffname\n"
        with tempfile.NamedTemporaryFile() as file:
            file.write(rows)
            file.flush()
            real = stop.run
            with mock.patch.object(stop, "run", side_effect=lambda *_: real("/bin/cat", file.name)):
                self.assertEqual([pid for pid, _ in stop.running(777)], [10, 11])

    def test_a_service_that_keeps_coming_back_is_reported(self) -> None:
        """Proves a program that always restarts is returned as still running."""
        with mock.patch.object(stop, "running", return_value=[(9, "svc")]), mock.patch.object(stop, "end"), \
                mock.patch.object(stop, "unload"), mock.patch.object(stop, "timers_off", return_value=15), mock.patch.object(stop, "time", self.clock()):
            self.assertEqual(stop.stays_stopped(777, "agent"), [(9, "svc")])

    def test_a_slow_restart_is_caught(self) -> None:
        """Proves a program that comes back once, after 10 seconds, is ended and the wait starts again."""
        clock, ended = self.clock(), []
        with mock.patch.object(stop, "time", clock), mock.patch.object(stop, "unload"), mock.patch.object(stop, "timers_off", return_value=15), \
                mock.patch.object(stop, "running", side_effect=lambda _: [(9, "svc")] if clock.time() >= 10 and not ended else []), \
                mock.patch.object(stop, "end", side_effect=lambda *_: ended.append(clock.time())):
            self.assertEqual(stop.stays_stopped(777, "agent"), [])
        self.assertEqual(len(ended), 1)
        self.assertGreaterEqual(clock.time(), 25)

    # The pretend program adds its job when it gets the polite signal, after the first look at the timed jobs.
    def test_a_timed_job_added_at_the_last_moment_is_caught(self) -> None:
        """Proves the timed jobs are switched off again after the programs end, and the longer watch is used."""
        jobs, signals = [], []
        looks = mock.Mock(side_effect=lambda _: 75 if jobs and not jobs.clear() else 15)
        with mock.patch.object(stop, "time", self.clock()), mock.patch.object(stop, "unload"), mock.patch("builtins.print"), \
                mock.patch.object(stop.pwd, "getpwuid"), mock.patch.object(stop, "timers_off", looks), \
                mock.patch.object(stop, "running", side_effect=lambda _: [] if signals else [(9, "x")]), \
                mock.patch.object(stop, "end", side_effect=lambda _, sign: (signals.append(sign), jobs.append("job"))), \
                mock.patch.object(stop, "stays_stopped", return_value=[]) as watching:
            self.assertEqual(stop.stop(777), [])
        self.assertEqual(jobs, [])
        self.assertEqual(watching.call_args[0][2], 75)

    def test_finds_background_services_of_the_account(self) -> None:
        """Proves only services that run as the account are found, and a damaged file is skipped."""
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(stop, "DAEMONS", Path(folder)):
            for label, user in (("a.gateway", "agent"), ("b.other", "someone"), ("c.root", None)):
                Path(folder, label + ".plist").write_bytes(plistlib.dumps({"Label": label, **({"UserName": user} if user else {})}))
            Path(folder, "d.plist").write_text("<?xml version='1.0'?>\n<plist \x01junk")
            self.assertEqual(stop.daemons("agent"), ["a.gateway"])

    def test_refusal_stops_nothing(self) -> None:
        """Proves a refused account never reaches sudo or the stop."""
        with mock.patch.object(stop.sys, "argv", ["x", "root"]), mock.patch.object(stop.os, "execv") as sudo, \
                mock.patch.object(stop, "stop") as stopping, mock.patch("builtins.print"):
            self.assertEqual(stop.main(), 2)
        sudo.assert_not_called()
        stopping.assert_not_called()

    # A user signed in at the screen is most likely the owner, whose everyday account isn't the admin one that runs this.
    def test_the_person_at_the_screen_is_never_stopped(self) -> None:
        """Proves the account signed in at the screen is refused, even when another account runs the script."""
        user = mock.Mock(pw_uid=502)
        with mock.patch.object(stop.pwd, "getpwnam", return_value=user), mock.patch.object(stop.os, "stat", return_value=mock.Mock(st_uid=502)), \
                mock.patch.object(stop, "run", return_value="user is not a member of the group"):
            self.assertIn("at the screen", stop.refusal("everyday", 501))

    # crontab is pretend here. Each row is its exit code, its error text, and whether switching off works.
    def test_timed_jobs_are_saved_and_switched_off(self) -> None:
        """Proves timed jobs are saved before they go, and the watch is longer unless there clearly were none."""
        for code, error, off, saved, seconds in ((1, b"crontab: no crontab for agent", 0, 0, 15), (0, b"", 0, 1, 75), (0, b"", 1, 1, 75), (1, b"not permitted", 0, 0, 75)):
            answers = [mock.Mock(returncode=code, stdout=b"* * * * * x\n", stderr=error), mock.Mock(returncode=off)]
            with tempfile.TemporaryDirectory() as folder, mock.patch.object(stop, "SAVED", Path(folder)), mock.patch("builtins.print"), \
                    mock.patch.object(stop.subprocess, "run", side_effect=answers):
                self.assertEqual(stop.timers_off("agent"), seconds)
                files = list(Path(folder).iterdir())
                self.assertEqual([f.read_bytes() for f in files], [b"* * * * * x\n"] * saved)
                self.assertTrue(all(f.stat().st_mode & 0o777 == 0o600 for f in files))

    def test_a_standard_account_is_told_how(self) -> None:
        """Proves a standard account gets the command to run, and sudo isn't tried."""
        with mock.patch.object(stop.sys, "argv", ["x", "agent"]), mock.patch.object(stop, "refusal", return_value=None), \
                mock.patch.object(stop, "is_admin", return_value=False), mock.patch.object(stop.os, "execv") as sudo, mock.patch("builtins.print") as said:
            self.assertEqual(stop.main(), 2)
        sudo.assert_not_called()
        self.assertIn("su - ADMIN -c", said.call_args[0][0])

    def test_a_missing_account_name_is_a_refusal(self) -> None:
        """Proves a mistyped command doesn't give the exit code for 'programs are still running'."""
        with mock.patch.object(stop.sys, "argv", ["x"]), mock.patch("builtins.print"):
            self.assertEqual(stop.main(), 2)


if __name__ == "__main__":
    unittest.main()
