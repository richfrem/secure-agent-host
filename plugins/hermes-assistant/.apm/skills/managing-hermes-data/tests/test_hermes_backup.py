#!/usr/bin/env python3
"""Unit tests for backup, recreation and the timer. MOCK_ONLY: no sandbox, launchd or OpenShell is contacted.

Purpose:
    Checks that a bad backup is never kept or trusted, that nothing is deleted without a proven backup, and that a
    job which stops working is reported.

Usage Examples:
    python3 tests/test_hermes_backup.py

Key Input Dependencies:
    - scripts/hermes_backup.py, the project's scripts/provision_agenthost_sandbox.py and scripts/workspace_schedule.py
    - Python standard library only

Key Functions:
    make_parts() - Make the archive a sandbox would send.
    Backup.setUp() - Use a temporary backup folder and a pretend sandbox.
    Backup.fetch() - Pretend to copy the parts out.
    Backup.make() - Make one backup.
    Backup.test_good_backup_verifies() - Keep a good backup, private to the owner.
    Backup.test_bad_backups_are_not_kept() - Refuse damage, missing data, links and jobs that could run.
    Backup.test_changed_file_is_refused() - Notice a change after the backup was made.
    Backup.test_differences_are_reported() - Notice lost rows, files and running jobs.
    Backup.test_failed_restore_restarts_and_names_the_safety_copy() - Recover from a failed import.
    Backup.test_prune_keeps_labelled_backups() - Delete only old automatic backups.
    Recreate.test_failed_backup_deletes_nothing() - Stop before deleting.
    Recreate.test_backup_comes_before_delete() - Keep the order.
    Recreate.test_no_answer_is_not_no_sandbox() - Stop when OpenShell doesn't answer.
    Recreate.test_nothing_prunes_podman() - Never clean up containers in general.
    Schedule.setUp() - Use a temporary folder and catch messages.
    Schedule.run_with() - Run a job with a chosen outcome.
    Schedule.test_results_and_messages() - Report a change once, and a crash as a failure.
    Schedule.test_late_jobs_are_reported() - Notice a job that stopped.
    Schedule.test_timers_run_as_the_owner() - Check the launchd settings.
    InstalledCopy.setUp() - Make a project whose reviewed branch holds the real programs.
    InstalledCopy.git() - Run git in the throwaway project.
    InstalledCopy.point_timers() - Write both timer files.
    InstalledCopy.test_only_the_reviewed_version_is_installed() - Ignore unfinished and unreviewed edits.
    InstalledCopy.test_it_runs_when_the_project_changes_branch() - Start the copy with the project's scripts gone.
    InstalledCopy.test_problems_are_reported() - Notice a missing copy, an old timer and a changed program.
    InstalledCopy.test_a_failed_install_keeps_the_old_copy() - Replace nothing on failure.
    InstalledCopy.test_install_refuses_before_touching_the_timers() - Leave working timers alone.
"""
from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import subprocess
import sys
import tarfile
import subprocess
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hermes_backup as backup  # noqa: E402
sys.path.append(str(backup.sync.ROOT / "scripts"))
import provision_agenthost_sandbox as provision  # noqa: E402
import workspace_schedule as schedule  # noqa: E402


# The arguments break one thing at a time.
def make_parts(target: Path, database: bytes = b"", enabled: bool = False, leave_out: str = "", link: bool = False) -> None:
    """Make the archive a sandbox would send.

    Args:
        target: The file to write.
        database: Bytes to use as the database. Empty means a good one with two messages.
        enabled: True leaves the scheduled job on.
        leave_out: A part or file to leave out.
        link: True adds a link to the work files.
    """
    folder = target.parent / "making"
    folder.mkdir(exist_ok=True)
    store = folder / "state.db"
    store.unlink(missing_ok=True)
    base = sqlite3.connect(store)
    base.executescript("create table messages(t); insert into messages values('a'),('b');")
    base.close()
    with zipfile.ZipFile(folder / "hermes.zip", "w") as out:
        if leave_out != "state.db":
            out.writestr("state.db", database or store.read_bytes())
        out.writestr("memories/MEMORY.md", "tea")
        out.writestr("cron/jobs.json", json.dumps({"jobs": [{"id": "j1", "name": "briefing", "enabled": enabled}]}))
    with tarfile.open(folder / "work.tar", "w") as out:
        item = tarfile.TarInfo("./inbox/a.md")
        item.size = 4
        out.addfile(item, io.BytesIO(b"idea"))
        if link:
            item = tarfile.TarInfo("./inbox/link.md")
            item.type, item.linkname = tarfile.SYMTYPE, "/etc/passwd"
            out.addfile(item)
    with tarfile.open(target, "w") as out:
        for part in backup.PARTS:
            if part != leave_out:
                out.add(folder / part, arcname=part)


# The pretend sandbox answers only "describe", which create() asks first.
class Backup(unittest.TestCase):
    """Making, checking and restoring a backup."""

    def setUp(self) -> None:
        """Use a temporary backup folder and a pretend sandbox."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder, self.broken = Path(temporary.name), {}
        live = {"jobs": {"j1": {"name": "briefing", "enabled": True}}, "databases": {"state.db": {"messages": 2}}}
        for name, value in (("backup_dir", mock.Mock(return_value=self.folder)), ("fetch", self.fetch), ("run_remote", mock.Mock(return_value=live))):
            patch = mock.patch.object(backup, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def fetch(self, _sandbox: str, target: Path) -> list[str]:
        """Pretend to copy the parts out.

        Args:
            _sandbox: Not used.
            target: The file to write.

        Returns:
            No notes.
        """
        make_parts(target, **self.broken)
        return []

    def make(self, label: str = "") -> Path:
        """Make one backup.

        Args:
            label: Its label.

        Returns:
            The file.
        """
        with contextlib.redirect_stdout(io.StringIO()):
            return backup.create("pretend", label)

    def test_good_backup_verifies(self) -> None:
        """Keep a good backup, private to the owner."""
        made = self.make()
        manifest = backup.verify(made)
        self.assertEqual(manifest["holds"]["databases"]["state.db"], {"messages": 2})
        self.assertEqual(manifest["jobs_that_were_on"], ["j1"])
        self.assertEqual(made.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.folder.iterdir()), [made])

    def test_bad_backups_are_not_kept(self) -> None:
        """Refuse damage, missing data, links and jobs that could run."""
        for broken in ({"database": b"not a database" * 99}, {"enabled": True}, {"leave_out": "state.db"}, {"leave_out": "work.tar"}, {"link": True}):
            self.broken = broken
            with self.subTest(broken=str(broken)[:40]), self.assertRaises(RuntimeError):
                self.make()
            self.assertEqual(list(self.folder.iterdir()), [])

    def test_changed_file_is_refused(self) -> None:
        """Notice a change after the backup was made."""
        made = self.make()
        made.write_bytes(made.read_bytes().replace(b"idea", b"IDEA"))
        with self.assertRaisesRegex(RuntimeError, "has changed"):
            backup.verify(made)

    def test_differences_are_reported(self) -> None:
        """Notice lost rows, files and running jobs."""
        holds = backup.verify(self.make())["holds"]
        self.assertEqual(backup.differences(holds, {**holds, "damaged": []}), [])
        found = {"damaged": ["kanban.db"], "databases": {"state.db": {"messages": 1}}, "memories": {}, "work": {}, "jobs": {"j1": {"enabled": True}}}
        self.assertEqual(len(backup.differences(holds, found)), 5)

    def test_failed_restore_restarts_and_names_the_safety_copy(self) -> None:
        """Recover from a failed import."""
        made, said = self.make(), io.StringIO()
        with mock.patch.object(backup, "send_and_import", side_effect=RuntimeError("no space")), \
                mock.patch.object(backup.sync, "sandbox_ssh", return_value=(["ssh"], {})), \
                mock.patch.object(backup.subprocess, "run", return_value=mock.Mock(returncode=0)) as started, \
                contextlib.redirect_stdout(said), self.assertRaisesRegex(RuntimeError, "before-restore"):
            backup.restore(made, "pretend")
        self.assertIn("start-webapp.sh", started.call_args.args[0][-1])
        self.assertIn("running again", said.getvalue())

    def test_prune_keeps_labelled_backups(self) -> None:
        """Delete only old automatic backups."""
        names = [f"hermes-2026010{d}T000000Z.tar" for d in range(1, 6)] + ["hermes-20250101T000000Z-before-recreate.tar", "mine.tar"]
        for name in names:
            (self.folder / name).touch()
        backup.prune(keep=2)
        self.assertEqual({p.name for p in self.folder.iterdir()}, set(names[3:]))


# OpenShell and the backup tool are replaced, and every command is recorded.
class Recreate(unittest.TestCase):
    """Deleting the sandbox."""

    def test_failed_backup_deletes_nothing(self) -> None:
        """Stop before deleting."""
        with mock.patch.object(provision, "run_backup_tool", side_effect=RuntimeError("failed")), \
                mock.patch.object(provision.subprocess, "run") as ran, self.assertRaises(RuntimeError):
            provision.delete_sandbox({}, "owner", False)
        ran.assert_not_called()

    # Records the backup and the delete in the order they happen.
    def test_backup_comes_before_delete(self) -> None:
        """Keep the order."""
        steps: list[Any] = []

        def save(*args: str) -> str:
            """Pretend to make a backup.

            Args:
                args: Its arguments.

            Returns:
                What the tool prints.
            """
            steps.append(args[1:])
            return "Backed up: /safe/hermes-x.tar (1 bytes)\n"

        with mock.patch.object(provision, "run_backup_tool", side_effect=save), mock.patch.object(provision, "sandbox_exists", return_value=False), \
                mock.patch.object(provision.subprocess, "run", side_effect=lambda args, **_: steps.append(args[1:])):
            self.assertEqual(provision.delete_sandbox({}, "owner", False), "/safe/hermes-x.tar")
        self.assertEqual(steps, [("create", "--label", "before-recreate", "--rehearse"), ["sandbox", "delete", "hermes-dev"]])

    def test_no_answer_is_not_no_sandbox(self) -> None:
        """Stop when OpenShell doesn't answer."""
        with mock.patch.object(provision, "OSHELL_BIN", "/usr/bin/false"), self.assertRaises(subprocess.CalledProcessError):
            provision.sandbox_exists({})
        listed = mock.Mock(stdout="NAME PHASE\nhermes-dev-old Ready\n")
        with mock.patch.object(provision.subprocess, "run", return_value=listed):
            self.assertFalse(provision.sandbox_exists({}))

    def test_nothing_prunes_podman(self) -> None:
        """Never clean up containers in general."""
        self.assertFalse('"system", "prune"' in Path(provision.__file__).read_text())


# The jobs themselves are replaced by a chosen exit code and output.
class Schedule(unittest.TestCase):
    """The timer's record of each run."""

    def setUp(self) -> None:
        """Use a temporary folder and catch messages."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name)
        patch = mock.patch.object(schedule, "notify")
        self.notify = patch.start()
        self.addCleanup(patch.stop)

    def run_with(self, job: str, code: int, said: str = "") -> str:
        """Run a job with a chosen outcome.

        Args:
            job: The job.
            code: Its exit code.
            said: Its output.

        Returns:
            The recorded result.
        """
        with mock.patch.object(schedule.subprocess, "run", return_value=mock.Mock(returncode=code, stdout=said)), \
                contextlib.redirect_stdout(io.StringIO()):
            schedule.run_job(job, self.state)
        return schedule.load_results(self.state)[job]["result"]

    def test_results_and_messages(self) -> None:
        """Report a change once, and a crash as a failure."""
        self.assertEqual(self.run_with("export", 0), "ok")
        self.assertEqual(self.run_with("export", 1, "Exported to x: 1 refused."), "look")
        self.assertEqual(self.run_with("export", 1, "Exported to x: 1 refused."), "look")
        self.assertEqual(self.run_with("export", 1, "Traceback"), "failed")
        self.assertEqual(self.run_with("backup", 1, "Exported to"), "failed")
        self.assertEqual([c.args[0] for c in self.notify.call_args_list], ["look", "failed", "failed"])

    def test_late_jobs_are_reported(self) -> None:
        """Notice a job that stopped."""
        self.assertEqual(len(schedule.problems(self.state)), 2)
        self.run_with("export", 0)
        self.run_with("backup", 0)
        self.assertEqual(schedule.problems(self.state), [])
        self.assertEqual(len(schedule.problems(self.state, time.time() + 4 * 3600)), 1)
        self.run_with("backup", 1)
        self.assertIn("failed", schedule.problems(self.state)[0])

    def test_timers_run_as_the_owner(self) -> None:
        """Check the launchd settings."""
        for job in schedule.JOBS:
            settings = schedule.timer(job, Path("/safe/runtime"))
            self.assertEqual(settings["ProgramArguments"][1:], ["/safe/runtime/workspace_schedule.py", "run", job])
            self.assertNotIn("UserName", settings)
            self.assertTrue(str(schedule.plist_path(job)).startswith(str(Path.home())))


# git is real here, in a throwaway project. launchd is never contacted.
class InstalledCopy(unittest.TestCase):
    """The timers run a reviewed copy, whatever the project folder holds."""

    # The reviewed branch is made by hand here, because there is no GitHub to fetch it from.
    def setUp(self) -> None:
        """Make a project whose reviewed branch holds the real programs, and a place for the timer files."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.state, self.project, agents = base / "state", base / "project", base / "agents"
        for folder in (self.state, agents, *(self.project / place for place in set(schedule.RUNTIME.values()))):
            folder.mkdir(parents=True)
        for name, place in schedule.RUNTIME.items():
            (self.project / place / name).write_bytes((schedule.sync.ROOT / place / name).read_bytes())
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "reviewed")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        patch = mock.patch.object(schedule, "AGENTS", agents)
        patch.start()
        self.addCleanup(patch.stop)

    def git(self, *args: str) -> None:
        """Run git in the throwaway project.

        Args:
            args: Its arguments.
        """
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                        *args], cwd=self.project, check=True, capture_output=True)

    def point_timers(self, folder: Path) -> None:
        """Write both timer files.

        Args:
            folder: The folder they run from.
        """
        for job in schedule.JOBS:
            schedule.plist_path(job).write_bytes(schedule.plistlib.dumps(schedule.timer(job, folder)))

    # One bad edit is committed and another isn't, because both must be ignored.
    def test_only_the_reviewed_version_is_installed(self) -> None:
        """Ignore unfinished edits, and commits that aren't on the reviewed branch."""
        program = self.project / "scripts" / "content_rules.py"
        good = program.read_bytes()
        program.write_text("raise SystemExit('unreviewed')")
        self.git("commit", "-qam", "not reviewed")
        program.write_text("raise SystemExit('unfinished')")
        folder = schedule.install_runtime(self.state, self.project)
        self.assertEqual((folder / "content_rules.py").read_bytes(), good)
        self.assertFalse(schedule.newer(self.state))
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertTrue(schedule.newer(self.state))

    def test_it_runs_when_the_project_changes_branch(self) -> None:
        """Start every installed program with the project's own scripts gone."""
        folder = schedule.install_runtime(self.state, self.project)
        for name, place in schedule.RUNTIME.items():
            (self.project / place / name).unlink()
        for name in list(schedule.RUNTIME)[:3]:
            done = subprocess.run([sys.executable, "-I", str(folder / name), "--help"], capture_output=True, text=True, cwd="/")
            self.assertEqual(done.returncode, 0, done.stderr)
        found = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(folder)!r}); import hermes_workspace_sync as s; print(s.ROOT)"],
                               capture_output=True, text=True, cwd="/").stdout.strip()
        self.assertEqual(found, str(self.project))

    def test_problems_are_reported(self) -> None:
        """Notice a missing copy, an old timer and a changed program."""
        self.assertIn("missing", schedule.runtime_problems(self.state)[0])
        folder = schedule.install_runtime(self.state, self.project)
        self.point_timers(self.project / "scripts")
        self.assertEqual(len(schedule.runtime_problems(self.state)), 2)
        self.point_timers(folder)
        self.assertEqual(schedule.runtime_problems(self.state), [])
        (folder / "hermes_backup.py").write_text("changed")
        self.assertIn("hermes_backup.py has changed", schedule.runtime_problems(self.state)[0])

    def test_a_failed_install_keeps_the_old_copy(self) -> None:
        """Replace nothing when the reviewed branch lacks a program."""
        folder = schedule.install_runtime(self.state, self.project)
        before = (folder / "installed.json").read_bytes()
        self.git("rm", "-q", f"{schedule.SKILL}/hermes_backup.py")
        self.git("commit", "-qm", "gone")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        with self.assertRaises(RuntimeError):
            schedule.install_runtime(self.state, self.project)
        self.assertEqual((folder / "installed.json").read_bytes(), before)

    def test_install_refuses_before_touching_the_timers(self) -> None:
        """Leave working timers alone when the project can't run the jobs."""
        with mock.patch.object(schedule.sync, "OSHELL_BIN", self.project / "none"), mock.patch.object(schedule.sync, "state_dir", return_value=self.state), \
                mock.patch.object(schedule, "launchctl") as launchctl, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(schedule.install(), 1)
        launchctl.assert_not_called()


if __name__ == "__main__":
    unittest.main()
