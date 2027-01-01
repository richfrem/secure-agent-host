#!/usr/bin/env python3
"""Run the workspace export and the daily backup on a timer, and say when one stops working.

Purpose:
    Uses the Mac's own timer (launchd), as the owner and without a password. The export runs every 15 minutes
    and the backup once a day; a time missed while the Mac sleeps is run when it wakes. Each run records its
    result, so a job that stops working is noticed. Nothing here runs as root or inside the sandbox.
    The timers never run the project's own files, which change with each branch. install takes the programs from the
    reviewed branch, origin/main, and puts a copy in the owner's protected folder. After a merge, run it again.

Usage Examples:
    python3 scripts/workspace_schedule.py install      # copy the reviewed programs, and turn both on
    python3 scripts/workspace_schedule.py status       # when each last worked
    python3 scripts/workspace_schedule.py run backup   # what the timer runs
    python3 scripts/workspace_schedule.py uninstall    # turn both off, keeping files and backups

Key Input Dependencies:
    - git, and the programs in RUNTIME as they are on origin/main. The installed copy needs neither this skill nor the project's branch
    - The project's temp/ folder, for the OpenShell program and settings. Moving the project means running install again
    - launchctl and osascript, which come with macOS
    - Python 3.12 or newer. Standard library only

Key Functions:
    label() - Name one job for launchd.
    plist_path() - Say where a job's timer file goes.
    timer() - Describe one job's timer.
    runtime_dir() - Say where the installed copy goes.
    reviewed_files() - Read the programs from the reviewed branch.
    install_runtime() - Put the reviewed programs in the protected folder.
    runtime_problems() - Say whether the timers run an unchanged installed copy.
    newer() - Say whether the reviewed branch holds a newer version.
    launchctl() - Run launchctl for the owner's session.
    install() - Install the reviewed programs, and turn the timers on.
    uninstall() - Turn the timers off.
    load_results() - Read the recorded results.
    notify() - Show a fixed message on the Mac.
    run_job() - Run one job and record its result.
    problems() - Say which jobs are late or failing.
    status() - Print when each job last worked.
    main() - Read the command line.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Optional

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import hermes_workspace_sync as sync  # noqa: E402

AGENTS = Path.home() / "Library" / "LaunchAgents"
# What each job runs, when, the longest it may take, and how old its last success may be, in seconds.
JOBS: dict[str, dict[str, Any]] = {
    "export": {"command": ["hermes_workspace_sync.py", "export"], "when": {"StartInterval": 900}, "limit": 600, "late": 3 * 3600},
    "backup": {"command": ["hermes_backup.py", "create"], "when": {"StartCalendarInterval": {"Hour": 3, "Minute": 30}}, "limit": 1800,
               "late": 36 * 3600},
}
MESSAGES = {"look": "The workspace export left something out. Run workspace_schedule.py status.",
            "failed": "A Hermes export or backup failed. Run workspace_schedule.py status."}
MAX_LOG = 500_000
SKILL = "plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts"
# Each installed program, and the folder in the project it comes from.
RUNTIME = {"workspace_schedule.py": SKILL, "hermes_workspace_sync.py": SKILL, "hermes_backup.py": SKILL, "content_rules.py": "scripts"}
REVIEWED = "origin/main"  # GitHub lets nothing onto it without a pull request and passing checks


def label(job: str) -> str:
    """Name one job for launchd.

    Args:
        job: "export" or "backup".

    Returns:
        Its label.
    """
    return f"local.secure-agent-host.{job}"


def plist_path(job: str) -> Path:
    """Say where a job's timer file goes.

    Args:
        job: The job.

    Returns:
        A path in the owner's LaunchAgents folder.
    """
    return AGENTS / f"{label(job)}.plist"


def timer(job: str, folder: Path) -> dict[str, Any]:
    """Describe one job's timer.

    Args:
        job: The job.
        folder: The installed copy.

    Returns:
        The launchd settings.
    """
    homebrew = Path("/opt/homebrew/bin/python3")
    python = str(homebrew if homebrew.exists() else sys.executable)
    return {"Label": label(job), "ProgramArguments": [python, str(folder / "workspace_schedule.py"), "run", job],
            "ProcessType": "Background", "Umask": 0o077, "RunAtLoad": False, **JOBS[job]["when"]}


def launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    """Run launchctl for the owner's session.

    Args:
        args: Its arguments.

    Returns:
        The finished command.
    """
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, timeout=30)


def runtime_dir(state: Path) -> Path:
    """Say where the installed copy goes.

    Args:
        state: The owner's protected folder.

    Returns:
        The folder the timers run from. It stays the same when the project changes branch.
    """
    return state / "runtime"


# Read from the commit, not the working folder, so unfinished or unreviewed edits can't be installed.
def reviewed_files(project: Path, ref: str) -> tuple[str, dict[str, bytes]]:
    """Read the programs from the reviewed branch.

    Args:
        project: The project's folder.
        ref: The branch or commit to read.

    Returns:
        The commit, and each program's content by name.

    Raises:
        RuntimeError: When git can't find the commit or one of the files.
    """
    def git(*args: str) -> bytes:
        """Run git in the project.

        Args:
            args: Its arguments.

        Returns:
            What it printed.
        """
        done = subprocess.run(["git", "-C", str(project), *args], capture_output=True, timeout=30)
        if done.returncode:
            raise RuntimeError(f"git can't read {ref}: {done.stderr.decode('utf-8', 'replace').strip()[:300]}")
        return done.stdout
    commit = git("rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()
    return commit, {name: git("show", f"{commit}:{folder}/{name}") for name, folder in RUNTIME.items()}


# The new copy is complete before it replaces the old one, so a failure leaves the old one working.
def install_runtime(state: Path, project: Path, ref: str = REVIEWED) -> Path:
    """Put the reviewed programs in the protected folder.

    Args:
        state: The owner's protected folder.
        project: The project's folder.
        ref: The branch or commit to install from.

    Returns:
        The installed copy's folder.
    """
    commit, files = reviewed_files(project, ref)
    target, new, old = runtime_dir(state), state / "runtime.new", state / "runtime.old"
    for leftover in (new, old):
        shutil.rmtree(leftover, ignore_errors=True)
    new.mkdir(mode=0o700)
    for name, content in files.items():
        sync.write_atomic(new / name, content)
    note = {"commit": commit, "project": str(project), "sha256": {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}}
    sync.write_atomic(new / "installed.json", json.dumps(note, indent=1).encode())
    if target.exists():
        target.rename(old)
    new.rename(target)
    shutil.rmtree(old, ignore_errors=True)
    return target


# A timer from before this copy existed is reported too, because it still runs whatever branch is checked out.
def runtime_problems(state: Path) -> list[str]:
    """Say whether the timers run an unchanged installed copy.

    Args:
        state: The owner's protected folder.

    Returns:
        One line for each problem. Empty means both timers run the programs that were installed.
    """
    folder, found = runtime_dir(state), []
    for job in JOBS:
        try:
            runs = plistlib.loads(plist_path(job).read_bytes())["ProgramArguments"][1]
        except (OSError, ValueError, KeyError, IndexError):
            continue  # status() reports a timer that is off
        if runs != str(folder / "workspace_schedule.py"):
            found.append(f"{job}: the timer runs the project's own files, which change with each branch. Run install")
    try:
        wanted = json.loads((folder / "installed.json").read_text(encoding="utf-8"))["sha256"]
        changed = [name for name in RUNTIME if hashlib.sha256((folder / name).read_bytes()).hexdigest() != wanted[name]]
    except (OSError, ValueError, KeyError):
        return found or ["the installed copy is missing or damaged. Run install"]
    return found + [f"{name} has changed since it was installed. Run install" for name in changed]


# A note, not a problem: the installed version was reviewed too.
def newer(state: Path) -> bool:
    """Say whether the reviewed branch holds a newer version of the programs.

    Args:
        state: The owner's protected folder.

    Returns:
        True when they differ, as far as this copy of the project knows. False also when that can't be read.
    """
    try:
        note = json.loads((runtime_dir(state) / "installed.json").read_text(encoding="utf-8"))
        files = reviewed_files(Path(note["project"]), REVIEWED)[1]
        return any(hashlib.sha256(files[name]).hexdigest() != note["sha256"][name] for name in RUNTIME)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
        return False


# Replaces an older timer of ours, so running it twice is safe. The timers are off while the copy is replaced.
def install() -> int:
    """Install the reviewed programs, and turn the timers on.

    Returns:
        0 when both are on, otherwise 1.
    """
    if os.geteuid() == 0:
        print("Run this without sudo: the timers belong to the owner's account.")
        return 1
    state = sync.state_dir()
    try:
        if not sync.OSHELL_BIN.is_file():
            raise RuntimeError(f"{sync.ROOT} has no OpenShell program in temp/, so the jobs couldn't run")
        reviewed_files(sync.ROOT, REVIEWED)
    except RuntimeError as error:
        print(f"NOT installed, and nothing was changed: {error}")
        return 1
    AGENTS.mkdir(parents=True, exist_ok=True)
    failed = 0
    for job in JOBS:
        launchctl("bootout", f"gui/{os.getuid()}/{label(job)}")
    folder = install_runtime(state, sync.ROOT)
    print(f"Installed from {REVIEWED}: {folder}")
    for job in JOBS:
        sync.write_atomic(plist_path(job), plistlib.dumps(timer(job, folder)), 0o644)
        done = launchctl("bootstrap", f"gui/{os.getuid()}", str(plist_path(job)))
        failed += done.returncode != 0
        print(f"{job}: {'on' if done.returncode == 0 else 'NOT on: ' + done.stderr.strip()}")
    return 1 if failed else 0


def uninstall() -> int:
    """Turn the timers off.

    Returns:
        0 always. Exported files, backups and results are kept.
    """
    for job in JOBS:
        launchctl("bootout", f"gui/{os.getuid()}/{label(job)}")
        plist_path(job).unlink(missing_ok=True)
        print(f"{job}: off")
    return 0


def load_results(state: Path) -> dict[str, Any]:
    """Read the recorded results.

    Args:
        state: The folder that holds them.

    Returns:
        Each job's last result, or nothing when the file is missing or damaged.
    """
    try:
        found = json.loads((state / "schedule.json").read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def notify(state_name: str) -> None:
    """Show a fixed message on the Mac.

    Args:
        state_name: "look" or "failed". Text from the sandbox is never shown here.
    """
    subprocess.run(["osascript", "-e", f'display notification "{MESSAGES[state_name]}" with title "Secure Agent Host"'],
                   capture_output=True, timeout=20)


# A message is shown only when the result changes, so a job that keeps failing doesn't nag every 15 minutes.
def run_job(job: str, state: Path) -> int:
    """Run one job and record its result.

    Args:
        job: The job.
        state: The folder for the log and the results.

    Returns:
        The job's own exit code, or 2 when it took too long.
    """
    program, *args = JOBS[job]["command"]
    try:
        done = subprocess.run([sys.executable, str(SCRIPTS / program), *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              errors="replace", timeout=JOBS[job]["limit"])
        code, said = done.returncode, done.stdout
    except subprocess.TimeoutExpired:
        code, said = 2, "Took too long and was stopped."
    # Python also exits with 1 when a script crashes, so 1 counts as "left out" only when the export says it finished.
    result = "ok" if code == 0 else "look" if code == 1 and job == "export" and "Exported to" in said else "failed"
    now = time.time()
    with (state / "schedule.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        results = load_results(state)
        before = results.get(job, {})
        last_good = before.get("last_good") if result == "failed" else now
        results[job] = {"time": now, "result": result, "last_good": last_good, "said": said.strip()[-1500:]}
        sync.write_atomic(state / "schedule.json", json.dumps(results, indent=1).encode())
        log = state / "schedule.log"
        old = log.read_text(errors="replace")[-MAX_LOG:] if log.exists() else ""
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now))
        sync.write_atomic(log, f"{old}{stamp} {job} {result} ({code})\n{said.strip()}\n".encode())
    print(said.strip())
    if result != "ok" and result != before.get("result"):
        notify(result)
    return code


def problems(state: Path, now: Optional[float] = None) -> list[str]:
    """Say which jobs are late or failing.

    Args:
        state: The folder that holds the results.
        now: The time to compare with, for tests.

    Returns:
        One line for each problem. Empty means both jobs work.
    """
    found, results = [], load_results(state)
    for job, settings in JOBS.items():
        last = results.get(job, {})
        age = (now or time.time()) - (last.get("last_good") or 0)
        if last.get("result") == "failed":
            found.append(f"{job}: the last run failed")
        if age > settings["late"]:
            found.append(f"{job}: " + (f"last worked {age / 3600:.0f} hours ago" if last.get("last_good") else "has never worked"))
    return found


# The timers are checked as well as the results, because a timer that is off never fails.
def status(state: Path) -> int:
    """Print when each job last worked.

    Args:
        state: The folder that holds the results.

    Returns:
        0 when both timers are on and working, otherwise 1.
    """
    results, bad = load_results(state), problems(state) + runtime_problems(state)
    for job in JOBS:
        on = launchctl("print", f"gui/{os.getuid()}/{label(job)}").returncode == 0
        last = results.get(job)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(last["time"])) if last else "never"
        print(f"{job}: timer {'on' if on else 'OFF'}, last run {when}, result {last['result'] if last else 'none'}")
        if last and last["result"] != "ok":
            print("  " + last["said"].replace("\n", "\n  "))
        if not on:
            bad.append(f"{job}: the timer is off")
    for line in bad:
        print("PROBLEM " + line)
    if newer(state):
        print(f"NOTE {REVIEWED} has a newer version of these programs. To use it, run install")
    print(f"Log: {state / 'schedule.log'}")
    return 1 if bad else 0


# "run" is what launchd calls. The other three are for the owner.
def main(argv: Optional[list[str]] = None) -> int:
    """Read the command line.

    Args:
        argv: The arguments, for tests.

    Returns:
        The exit code.
    """
    parser = argparse.ArgumentParser(description="Run the workspace export and daily backup on a timer.")
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("install", "uninstall", "status"):
        actions.add_parser(name)
    actions.add_parser("run").add_argument("job", choices=JOBS)
    args = parser.parse_args(argv)
    if args.action == "run":
        return run_job(args.job, sync.state_dir())
    if args.action == "status":
        return status(sync.state_dir())
    return install() if args.action == "install" else uninstall()


if __name__ == "__main__":
    sys.exit(main())
