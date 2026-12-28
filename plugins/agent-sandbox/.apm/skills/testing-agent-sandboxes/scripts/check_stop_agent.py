#!/usr/bin/env python3
"""Test the emergency stop for real, on the rehearsal account. The owner runs it in Terminal.

It needs the trial running, because stopping nothing proves nothing. It also starts one stubborn program
that ignores a polite stop, one that adds a timed job when told to stop, one harmless service that restarts itself,
and one harmless timed job. Exit 0 means passed, 1 failed and 3 not tested.

Purpose:
    Runs scripts/stop_agent.py against the rehearsal account 'agenttest' while the trial VM is running,
    and checks that everything in that account stops, nothing starts again, the owner's own programs
    are untouched, and the script refuses root and the owner's account. It stops real programs, so it
    runs only in an interactive Terminal, and it never deletes files.

Usage Examples:
    python3 scripts/check_stop_agent.py    (from this skill's folder, in Terminal, with the trial VM started by trial_vm.py start)

Key Input Dependencies:
    - The 'agenttest' account on the Mac, with its trial VM and OpenShell gateway running
    - The project's scripts/stop_agent.py, loaded here as a module and also run as a program
    - scripts/application.py, which finds the project
    - /Users/Shared, for the test service's settings file. It is removed at the end
    - The owner's Mac password, typed into sudo in Terminal
    - Mac tools on the PATH: sudo, crontab, pkill, ps (through stop_agent.py)
    - Python standard library only: importlib.util, plistlib, pwd, subprocess, sys, time, pathlib

Key Functions:
    start_service() - Starts a harmless service in the account that macOS starts again whenever it ends.
    remove_service() - Removes that service and its file.
    start_timer() - Gives the account a harmless job that cron starts every minute.
    missing() - Starts the timed job and the service, and says what isn't running.
    check_stopped() - Checks that everything stopped, the timed job is off, and nothing comes back.
    main() - Runs the live test and returns 0 (passed), 1 (failed) or 3 (not tested).
"""
from __future__ import annotations

import importlib.util
import plistlib
import pwd
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

ACCOUNT = "agenttest"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import application  # noqa: E402

SCRIPT = application.scripts() / "stop_agent.py"
spec = importlib.util.spec_from_file_location("stop_agent", SCRIPT)
stop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stop)
STUBBORN = "import signal,time; signal.signal(15, signal.SIG_IGN); time.sleep(600)"
SNEAKY = ("import signal,subprocess,sys,time; signal.signal(15, lambda *_: (subprocess.run(['/usr/bin/crontab', '-'], "
          "input=b'* * * * * /bin/sleep 600\\n'), sys.exit())); time.sleep(600)  # late-timer")
LABEL = "secure-agent-host.restart-test"
TIMER = b"* * * * * /bin/sleep 600\n"
SETTINGS = Path("/Users/Shared") / f"{LABEL}.plist"


def start_service(uid: int) -> bool:
    """Start a harmless service in the account that macOS starts again whenever it ends.

    Args:
        uid: The user ID of the account.

    Returns:
        True when the service is running.
    """
    # Without "Background", macOS refuses it with error 5, because nobody is logged in to this account's desktop.
    settings = plistlib.dumps({"Label": LABEL, "KeepAlive": True, "RunAtLoad": True, "LimitLoadToSessionType": "Background",
                               "ProgramArguments": ["/usr/bin/python3", "-c", f"import time; time.sleep(600)  # {LABEL}"]})
    subprocess.run(["sudo", "-n", "tee", str(SETTINGS)], input=settings, stdout=subprocess.DEVNULL)
    subprocess.run(["sudo", "-n", "chmod", "644", str(SETTINGS)])
    subprocess.run(["sudo", "-n", "launchctl", "bootstrap", f"user/{uid}", str(SETTINGS)])
    time.sleep(1.5)
    return any(LABEL in command for _, command in stop.running(uid) or [])


def remove_service(uid: int) -> None:
    """Remove the test service and its file, whether or not the stop script already unloaded it.

    Args:
        uid: The user ID of the account.
    """
    subprocess.run(["sudo", "-n", "launchctl", "bootout", f"user/{uid}/{LABEL}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["sudo", "-n", "rm", "-f", str(SETTINGS)])


def start_timer() -> bool:
    """Give the account a harmless job that cron starts every minute. An account that already has jobs is left alone.

    Returns:
        True when the job is in place.
    """
    cron = ["sudo", "-n", "crontab", "-u", ACCOUNT]
    if b"no crontab" not in subprocess.run([*cron, "-l"], capture_output=True).stderr:
        return False
    return subprocess.run([*cron, "-"], input=TIMER).returncode == 0


def missing(uid: int) -> str:
    """Start the timed job and the service, and say what isn't running. A stop with nothing to stop proves nothing.

    Args:
        uid: The user ID of the account.

    Returns:
        What went wrong, or an empty string when everything is in place.
    """
    if not start_timer():
        return "the timed job couldn't be added, or the account already has some"
    if not start_service(uid):
        return "the restarting service didn't start"
    commands = " ".join(command for _, command in stop.running(uid) or [])
    return "" if "SIG_IGN" in commands and "late-timer" in commands else "the stubborn programs didn't start"


# It looks again after a minute, because a timed job can come back long after everything looks quiet.
def check_stopped(uid: int, code: int, seconds: float, say: Callable[[bool, str], None]) -> None:
    """Check that everything stopped, the timed job is off, and nothing comes back.

    Args:
        uid: The user ID of the account.
        code: The stop script's exit code.
        seconds: How long the stop script took.
        say: Prints and remembers one result.
    """
    left = stop.running(uid)
    say(code == 0 and left == [], f"everything in '{ACCOUNT}' stopped, checked for {seconds:.0f}s, including a stubborn program"
        if left == [] else f"still running, or not known: {left}")
    gone = subprocess.run(["sudo", "-n", "crontab", "-u", ACCOUNT, "-l"], capture_output=True).stderr
    say(b"no crontab" in gone, "the timed jobs are switched off")
    time.sleep(65)  # macOS can wait about 10 seconds before it starts a service again, and cron up to 60
    left = stop.running(uid)
    say(left == [], "nothing started itself again" if left == [] else f"came back: {left}")


# A real stop of a real account, so it needs the owner's Terminal and a running trial VM. It refuses to run otherwise.
def main() -> int:
    """Run the live test and report each result.

    It first checks that Terminal and the trial VM are present, then starts a stubborn program, runs the
    stop, and checks the results. It always stops its own test programs at the end.

    Returns:
        0 when every check passed, 1 when a check failed, and 3 when the test could not run.
    """
    bad = []

    def say(good: bool, text: str) -> None:
        """Print one result line, starting WORKS or NOT WORKING, and remember a failure.

        Args:
            good: True when the check passed.
            text: What was checked, in plain words.
        """
        print(("WORKS       " if good else "NOT WORKING ") + text, flush=True)
        if not good:
            bad.append(text)

    if not sys.stdin.isatty():
        print("Not tested: the owner has to run this in Terminal.")
        return 3
    try:
        uid = pwd.getpwnam(ACCOUNT).pw_uid
    except KeyError:
        print(f"Not tested: there is no '{ACCOUNT}' account.")
        return 3
    before = [command for _, command in stop.running(uid) or []]
    if not any("--internal-run-vm" in c for c in before) or not any("openshell-gateway" in c for c in before):
        print("Not tested: the trial VM isn't running. Start it with trial_vm.py start.")
        return 3
    print("This stops the trial VM and everything else in the agenttest account. No files are deleted.\n"
          "Type YOUR Mac password if asked (nothing shows as you type). If your Mac still remembers it, it won't ask.\n"
          "macOS may ask whether Terminal may change settings, for the timed job. This takes about 3 minutes.")
    if subprocess.run(["sudo", "-v"]).returncode:
        print("Not tested: the password wasn't accepted.")
        return 3
    mine = subprocess.Popen(["sleep", "600"])  # must outlast the whole test, or it ends by itself and looks as if it was stopped
    # Its input and output are cut off, so it can't hold the Terminal while the other steps use sudo.
    stubborn = [subprocess.Popen(["sudo", "-n", "-u", ACCOUNT, "/usr/bin/python3", "-c", code], cwd="/",
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for code in (STUBBORN, SNEAKY)]
    try:
        time.sleep(1.5)
        problem = missing(uid)
        if problem:
            print(f"Not tested: {problem}.")
            return 3
        started = time.time()
        print("Stopping now. Nothing shows for over a minute.", flush=True)
        done = subprocess.run([sys.executable, str(SCRIPT), ACCOUNT], stdout=subprocess.PIPE, text=True)
        print(done.stdout, end="")
        caught = done.stdout.count("Timed jobs were found") > 1  # once for the first job, and again for the late one
        check_stopped(uid, done.returncode, time.time() - started, say)
        say(mine.poll() is None, "your own programs weren't touched")
        for name in ("root", pwd.getpwuid(stop.os.getuid()).pw_name):
            refused = subprocess.run([sys.executable, str(SCRIPT), name], capture_output=True).returncode == 2
            say(refused, f"it refuses to stop '{name}'")
    finally:
        remove_service(uid)
        mine.kill()
        mine.wait()
        for program, word in zip(stubborn, ("SIG_IGN", "late-timer")):
            if program.poll() is None:
                subprocess.run(["sudo", "-n", "-u", ACCOUNT, "pkill", "-9", "-f", word])
            program.wait()
        cron = ["sudo", "-n", "crontab", "-u", ACCOUNT]
        if subprocess.run([*cron, "-l"], capture_output=True).stdout == TIMER:  # only ever the job this test added
            subprocess.run([*cron, "-r"], capture_output=True)
    print("WORKS       a timed job added at the last moment was caught" if caught else "NOT TESTED  macOS didn't let the test add a timed job at the last moment")
    return 1 if bad else 0 if caught else 3


if __name__ == "__main__":
    sys.exit(main())
