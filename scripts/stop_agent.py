#!/usr/bin/env python3
"""Emergency stop: end every program that belongs to the agent's Mac account.

  python3 scripts/stop_agent.py ACCOUNT

It stops the VMs, the OpenShell gateway and anything else that account runs. It deletes nothing.
macOS asks for the owner's password, because only an administrator can stop another account's programs.
Run it from an administrator's account. A standard account is told how.
Timed jobs (cron) are saved to a file in /var/root, then switched off.
It then watches for 15 seconds, or 75 if there were timed jobs, in case anything starts itself again.
Exit 0 means nothing is left running, 1 something is, 2 refused and 3 it couldn't check. It refuses root, system accounts, administrators and yourself.

Purpose:
    Ends every running program of one named Mac account, after checking that the account is safe to stop.
    It stops nothing when a check fails. It re-runs itself under sudo when it is not already root.

Usage Examples:
    python3 scripts/stop_agent.py agenttest
    python3 scripts/stop_agent.py agenttest; echo $?    (0 means nothing is left running)

Key Input Dependencies:
    - Mac tools, by their full paths: dsmemberutil, ps, launchctl, crontab and sudo
    - The account name on the command line
    - /Library/LaunchDaemons, read to find background services that run as the account
    - SUDO_UID, which sudo sets, to find the owner's own account
    - /dev/console, to see who is signed in at the screen
    - Python standard library only: os, plistlib, pwd, shlex, subprocess, sys, time

Key Functions:
    run() - Runs a program and returns what it prints.
    is_admin() - Says whether an account is an administrator, or None when that isn't clear.
    refusal() - Says why an account must not be stopped, or None if it may be.
    running() - Lists an account's live programs as (process ID, command) pairs.
    daemons() - Lists the Mac's background services that run as an account.
    timers_off() - Saves the account's timed jobs, then switches them off.
    unload() - Unloads the account's background services until the next restart.
    end() - Sends one signal to every program of an account, as that account.
    stop() - Asks the account's programs to end, forces any that stay, and returns what still runs.
    stays_stopped() - Watches for programs that start themselves again, and ends them.
    main() - Runs the stop from the command line and returns the exit code.
"""
from __future__ import annotations

import os
import plistlib
import pwd
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

DAEMONS = Path("/Library/LaunchDaemons")
SAVED = Path("/var/root")  # only root can read or change what is saved here
WATCH, WATCH_TIMERS = 15, 75  # seconds. macOS can wait about 10 before it starts a service again, and cron up to 60
# Full paths, so a planted program with the same name is never run as root.
MEMBER, PS, LAUNCHCTL, CRONTAB, SUDO = ("/usr/bin/dsmemberutil", "/bin/ps", "/bin/launchctl", "/usr/bin/crontab", "/usr/bin/sudo")


def run(*command: str) -> str:
    """Run a program and return what it prints.

    Args:
        *command: The program name and its arguments.

    Returns:
        The program's standard output as text. Its error output is hidden and its exit code is not checked.
    """
    return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace").stdout


def is_admin(name: str) -> Optional[bool]:
    """Say whether an account is an administrator.

    Args:
        name: The account name.

    Returns:
        True or False, or None when macOS gives no clear answer.
    """
    answer = run(MEMBER, "checkmembership", "-U", name, "-G", "admin")
    return False if "is not a member" in answer else True if "is a member" in answer else None


# Each check refuses when in doubt, and the admin check counts an unclear answer as a refusal.
def refusal(name: str, owner: int) -> Optional[str]:
    """Say why this account must not be stopped, or return None if it may be.

    Args:
        name: The account name to check.
        owner: The user ID of the person running the script.

    Returns:
        The reason as text, or None when the account may be stopped.
    """
    try:
        user = pwd.getpwnam(name)
    except KeyError:
        return "there is no account named '%s'" % name
    if not 501 <= user.pw_uid < 2 ** 31:  # 'nobody' has a huge number
        return "'%s' is a system account" % name
    if user.pw_uid == owner:
        return "'%s' is your own account" % name
    if user.pw_uid == os.stat("/dev/console").st_uid:  # the owner's everyday account, when this runs from the admin one
        return "'%s' is signed in at the screen. If that is the agent, shut down the Mac" % name
    if is_admin(name) is not False:  # an unclear answer is a refusal too
        return "'%s' is an administrator, or that couldn't be checked" % name
    return None


# The real user counts too: a program such as ping runs as root, whoever started it.
# An empty answer must never read as 'nothing is running', so the list has to show a program of root's to count.
def running(uid: int) -> Optional[list[tuple[int, str]]]:
    """List the account's live programs. A zombie has already ended.

    Args:
        uid: The user ID of the account.

    Returns:
        Pairs of (process ID, command text), one for each live program of that account, or None when the
        list couldn't be read.
    """
    rows = run(PS, "-axo", "uid=,ruid=,pid=,stat=,command=").splitlines()
    parts = [row.split(None, 4) for row in rows]
    if not any(p and p[0] == "0" for p in parts):  # root always has programs running
        return None
    # A program can hide its name, which leaves four columns instead of five. It still counts.
    return [(int(p[2]), p[4] if len(p) == 5 else "") for p in parts
            if len(p) >= 4 and str(uid) in p[:2] and not p[3].startswith("Z")]


def daemons(name: str) -> list[str]:
    """List the Mac's background services that run as this account. Homebrew can make one.

    Args:
        name: The account name.

    Returns:
        Each service's label. A file that can't be read is skipped, and stays_stopped() catches what it starts.
    """
    found = []
    for path in sorted(DAEMONS.glob("*.plist")):
        try:
            service = plistlib.loads(path.read_bytes())
            if service.get("UserName") == name:
                found.append(str(service["Label"]))
        except Exception:  # damaged files are common, and one must never end an emergency stop
            continue
    return found


# cron starts jobs as root on the minute, so ending programs isn't enough. The jobs are kept as evidence, not thrown away.
def timers_off(name: str) -> int:
    """Save the account's timed jobs (its crontab) to a file only root can read, then switch them off.

    Args:
        name: The account name.

    Returns:
        How many seconds to watch afterwards. It is longer when there were timed jobs, or when that isn't clear.
    """
    done = subprocess.run([CRONTAB, "-u", name, "-l"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode and b"no crontab" in done.stderr:
        return WATCH
    if done.returncode == 0:
        try:
            number, saved = tempfile.mkstemp(".txt", "stopped-timers-%s-%d-" % (name, time.time()), str(SAVED))  # only root can read it
            with open(number, "wb") as handle:
                handle.write(done.stdout)
            if subprocess.run([CRONTAB, "-u", name, "-r"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                print("Timed jobs were found. They are switched off, and saved in %s." % saved)
                return WATCH_TIMERS
        except OSError:
            pass
    print("The account's timed jobs couldn't be read or switched off. Watching for longer. Shut down the Mac if anything comes back.")
    return WATCH_TIMERS


def unload(uid: int) -> None:
    """Unload the account's background services, so macOS doesn't start them again. Nothing is deleted.

    They load again when the Mac restarts or the account logs in.

    Args:
        uid: The user ID of the account.
    """
    services = ["system/" + label for label in daemons(pwd.getpwuid(uid).pw_name)]
    for target in [*services, "gui/%d" % uid, "user/%d" % uid]:
        subprocess.run([LAUNCHCTL, "bootout", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# The child becomes the account before it signals, so the kernel limits the signal to its programs. Its errors are hidden.
def end(uid: int, sign: int) -> None:
    """Signal every program of the account in one go, as that account, so none can slip past by copying itself.

    Args:
        uid: The user ID of the account.
        sign: The signal number to send, such as 15 (ask to end) or 9 (force).
    """
    child = os.fork()
    if child == 0:
        try:
            os.setgroups([])  # keep none of root's groups
            os.setgid(pwd.getpwuid(uid).pw_gid)
            os.setuid(uid)
            os.kill(-1, sign)
        finally:
            os._exit(0)
    os.waitpid(child, 0)


# It asks politely first, so the VM can save its files, then forces in rounds for anything that ignores it.
def stop(uid: int) -> Optional[list[tuple[int, str]]]:
    """Ask the account's programs to end, force any that stay, and report what still runs.

    It prints how many programs were running at the start, and unloads the account's background
    services (launchctl bootout) and timed jobs before it signals anything.

    Args:
        uid: The user ID of the account.

    Returns:
        The programs still running after the last try, as (process ID, command) pairs. Empty when all stopped,
        and None when that couldn't be checked. The programs are signalled either way.
    """
    before, name = running(uid), pwd.getpwuid(uid).pw_name
    print("The list of programs couldn't be read. Stopping them anyway." if before is None else "%d programs are running." % len(before))
    watch = timers_off(name)
    unload(uid)
    end(uid, 15)  # ask politely first, so the VM can save its files
    deadline = time.monotonic() + 5
    while running(uid) != [] and time.monotonic() < deadline:
        time.sleep(0.25)
    for _ in range(10):
        if running(uid) == []:
            break
        end(uid, 9)
        time.sleep(0.5)
    watch = max(watch, timers_off(name))  # again, because a program can add a timed job or service as it is told to end
    unload(uid)
    print("Watching for %d seconds, in case anything starts itself again." % watch, flush=True)
    return stays_stopped(uid, name, watch)


# Each restart is ended and starts the wait again. A service that keeps coming back is reported, never called stopped.
def stays_stopped(uid: int, name: str, watch: int = WATCH) -> Optional[list[tuple[int, str]]]:
    """Watch for programs that start themselves again, and end them.

    Args:
        uid: The user ID of the account.
        name: The account name.
        watch: How many quiet seconds in a row count as stopped.

    Returns:
        Empty when nothing ran for that long. Otherwise the programs that kept coming back, or None
        when the list couldn't be read.
    """
    left = running(uid)
    for _ in range(3):
        deadline = time.monotonic() + watch
        while time.monotonic() < deadline:
            left = running(uid)
            if left != []:
                break
            time.sleep(0.5)
        else:
            return []
        end(uid, 9)
        time.sleep(0.5)
        watch = max(watch, timers_off(name))  # what came back could have added a new one
        unload(uid)
    return left


# Refusals come before the password prompt, so a refused account never asks for one.
def main() -> int:
    """Run the stop from the command line.

    When it is not root, it replaces itself with sudo and does not return.

    Returns:
        0 when nothing is left running, 1 when programs are still running, 2 when the account is refused or missing,
        and 3 when the list of programs couldn't be read.
    """
    if len(sys.argv) != 2:
        print(__doc__.split("\n\nPurpose:")[0])
        return 2
    name = sys.argv[1]
    caller = os.environ.get("SUDO_UID", "")
    owner = int(caller) if caller.isdigit() else os.getuid()
    reason = refusal(name, owner)
    if reason:
        print("Refused: %s. Nothing was stopped." % reason)
        return 2
    if os.getuid() != 0:
        command = [SUDO, "/usr/bin/python3", "-I", os.path.abspath(__file__), name]
        if is_admin(pwd.getpwuid(os.getuid()).pw_name) is False:
            print("Nothing was stopped yet: this account isn't an administrator. Run this, with your administrator account's name:\n"
                  "  su - ADMIN -c %s\nIf that takes too long, shut down the Mac." % shlex.quote(" ".join(map(shlex.quote, command))))
            return 2
        sys.stdout.flush()
        # Safe: a fixed program with a list of words and no shell, and refusal() has checked the name.
        os.execv(SUDO, command)  # nosemgrep: dangerous-os-exec-tainted-env-args
    left = stop(pwd.getpwnam(name).pw_uid)
    if left is None:
        print("NOT CHECKED: everything was told to stop, but the list of programs couldn't be read. Shut down the Mac to be sure.")
        return 3
    if left:
        print("NOT STOPPED: %d programs are still running, or keep starting again:" % len(left))
        for pid, command in left:
            print("  %d %s" % (pid, ascii(command[:100])[1:-1]))  # a program can put screen codes in its name
        print("Shut down the Mac to stop them.")
        return 1
    print("Stopped. '%s' has nothing running. Its files are kept." % name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
