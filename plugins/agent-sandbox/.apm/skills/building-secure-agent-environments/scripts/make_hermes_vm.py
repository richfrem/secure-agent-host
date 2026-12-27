#!/usr/bin/env python3
"""Make the practice VM 'hermes-vm' again, from the saved Hermes image. For the rehearsal only (decision 0010).

Run it in Terminal from the owner's account. macOS asks for the test account's password, and this script never sees it.
It deletes the old hermes-vm, restarts the practice gateway and the VM trial1, and downloads nothing.

Purpose:
    OpenShell loads an image file only while the setting allow_driver_config is on, and Hermes needs more memory
    than the other practice VM. This script turns both on, makes the VM, then puts the settings file back.
    The running gateway keeps the changed settings until its next stop and start.

Usage Examples:
    python3 scripts/make_hermes_vm.py

Key Input Dependencies:
    - trial_vm.py in the same folder, and a practice trial that it has already made
    - images/hermes.tar.gz and images/SHA256SUMS in the shared folder: references/installing-the-agent.md
    - assets/hermes-vm-policy.yaml: which folders the VM may read and write
    - The 'su' command, and Python's standard library

Key Functions:
    settings_for_hermes() - Turn on image files and raise the memory limit in the gateway's settings.
    checksum_ok() - Compare the saved image with its saved checksum.
    restart() - Stop the practice gateway, then start it with the given settings.
    make() - Make hermes-vm and ask Hermes for its version.
    inner() - Test account's side: check, restart, make the VM and put the settings file back.
    owner() - Owner's side: copy the files the test account needs, then run the other side as that account.
    main() - Choose the side.
"""
from __future__ import annotations

import os
import pwd
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # Python's safe mode (-I) leaves this folder out
import trial_vm as trial  # noqa: E402

VM = "hermes-vm"
IMAGE = trial.SHARED / "images" / "hermes.tar.gz"
POLICY = "hermes-vm-policy.yaml"
MEMORY_MB = 4096


def settings_for_hermes(text: str) -> str:
    """Turn on image files and raise the memory limit. The disk size stays, or trial1 couldn't start again.

    Args:
        text: The gateway's settings, as trial_vm.py wrote them.

    Returns:
        The changed settings.

    Raises:
        trial.Failed: If a setting isn't there exactly once, or the trial has the old, smaller disks.
    """
    if f"overlay_disk_mib = {trial.DISK_MB}" not in text.splitlines():
        raise trial.Failed("this practice trial has smaller disks. Run trial_vm.py remove, then trial, then this again")
    for old, new in ((r"^\[openshell\.drivers\.vm\]$", "[openshell.drivers.vm]\nallow_driver_config = true"),
                     (r"^mem_mib = \d+$", f"mem_mib = {MEMORY_MB}")):
        text, count = re.subn(old, new, text, flags=re.M)
        if count != 1:
            raise trial.Failed(f"the gateway's settings aren't as expected: {old}")
    return text


def checksum_ok() -> bool:
    """Compare the saved image with its saved checksum.

    Returns:
        True when the image is listed in SHA256SUMS and matches.
    """
    lines = (line.split() for line in (IMAGE.parent / "SHA256SUMS").read_text().splitlines())
    return [trial.sha256(IMAGE)] == [parts[0] for parts in lines if len(parts) == 2 and Path(parts[1]).name == IMAGE.name]


def restart(runner: trial.Runner, settings: str) -> None:
    """Stop the practice gateway, then start it with the given settings.

    Args:
        runner: Runs the OpenShell commands.
        settings: The text for gateway.toml.

    Raises:
        trial.Failed: If it doesn't stop or start.
    """
    if not trial.stop_all():
        raise trial.Failed("the practice gateway didn't stop")
    (trial.WORK / "gateway.toml").write_text(settings)
    runner.launch_gateway()


# The folder rules are fixed when a VM is made, so a change to them always needs a new VM.
def make(runner: trial.Runner) -> str:
    """Make hermes-vm and ask Hermes for its version.

    Args:
        runner: Runs the OpenShell commands.

    Returns:
        What Hermes answered.

    Raises:
        trial.Failed: If the VM or Hermes doesn't start.
    """
    runner.cli("--gateway", "trial", "sandbox", "delete", VM)
    if not runner.cli("--gateway", "trial", "sandbox", "create", "--name", VM, "--from", str(IMAGE), "--policy", str(HERE / POLICY),
                      "--detach", "--no-auto-providers", "--timeout", "600", "--", "sleep", "infinity", wait=660)[0]:
        raise trial.Failed(f"{VM} did not start: {runner.tail('cli.log')}")
    command = ("mkdir -p /sandbox/hermes-data && HERMES_HOME=/sandbox/hermes-data HOME=/sandbox/hermes-data "
               "HERMES_DISABLE_LAZY_INSTALLS=1 /opt/hermes/bin/hermes --version 2>&1")
    worked, said = runner.cli("--gateway", "trial", "sandbox", "exec", "-n", VM, "--", "sh", "-c", command, wait=120)
    if not worked:
        raise trial.Failed(f"Hermes did not start: {said[-300:]}")
    return said.splitlines()[0]


# The settings file always goes back, so the next normal start has the usual limits and no image files.
def inner() -> int:
    """Run as the test account: check the image, restart, make the VM, and put the settings file back.

    Returns:
        0 when the VM runs and Hermes answers, 1 when something failed, and 3 when there is no practice trial.
    """
    if pwd.getpwuid(os.getuid()).pw_name != trial.ACCOUNT:
        sys.exit(f"Stop: this part runs only as '{trial.ACCOUNT}'.")
    os.chdir("/")
    settings = trial.WORK / "gateway.toml"
    if not settings.is_file():
        print("There is no practice trial. Run trial_vm.py trial first.")
        return 3
    usual = settings.read_text()
    runner = trial.Runner()
    runner.saving = False  # these lines don't belong in the other trial's results
    try:
        changed = settings_for_hermes(usual)
        if not checksum_ok():
            raise trial.Failed("the image doesn't match its checksum")
        runner.say("WORKS", "the image matches its checksum")
        restart(runner, changed)
        runner.say("WORKS", "the gateway started again. Making the VM takes a few minutes")
        said = make(runner)
        runner.say("WORKS", f"{VM} runs: {said}")
        if not runner.cli("--gateway", "trial", "sandbox", "start", "trial1", wait=120)[0] and not runner.in_vm("true")[0]:
            raise trial.Failed("the other practice VM, trial1, didn't start again. Run trial_vm.py stop, then start")
        runner.say("WORKS", "trial1 runs again")
    except (trial.Failed, OSError) as error:
        runner.say("NOT WORKING", str(error))
    finally:
        settings.write_text(usual)
    return 1 if runner.bad else 0


# The test account can't read the project, so it gets copies that only the owner can change.
def owner() -> int:
    """Copy the files the test account needs, then run the other side as that account.

    Returns:
        The exit code of the test account's run, or 3 when the image isn't there.
    """
    shared = trial.SHARED
    if not IMAGE.is_file() or shared.is_symlink() or shared.stat().st_uid != os.getuid():
        print(f"Stop: {IMAGE} is missing, or its folder belongs to someone else. See references/installing-the-agent.md.")
        return 3
    for source in (HERE / "trial_vm.py", HERE / "make_hermes_vm.py", HERE.parent / "assets" / POLICY):
        part = shared / (source.name + ".part")
        shutil.copyfile(source, part)
        part.chmod(0o644)
        part.replace(shared / source.name)
    print(f"This deletes the old {VM}, if there is one, and makes it again. It takes a few minutes.")
    print(f"Enter the password for '{trial.ACCOUNT}' (nothing shows as you type).")
    command = f"/usr/bin/python3 -I {shlex.quote(str(shared / 'make_hermes_vm.py'))} _inner"
    return subprocess.run(["su", "-", trial.ACCOUNT, "-c", command]).returncode


def main() -> int:
    """Choose the side.

    Returns:
        The exit code of that side, or 2 for an unknown option.
    """
    if sys.argv[1:] == ["_inner"]:
        return inner()
    if sys.argv[1:]:
        print(__doc__.split("\n\nPurpose:")[0])
        return 2
    return owner()


if __name__ == "__main__":
    sys.exit(main())
