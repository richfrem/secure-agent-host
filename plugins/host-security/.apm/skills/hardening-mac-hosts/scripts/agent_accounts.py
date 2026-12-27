#!/usr/bin/env python3
"""Create and check the four Mac accounts that keep the agent's programs apart, on the real host.

  agent_accounts.py            look only: does each account exist, is it standard, and is its folder closed
  agent_accounts.py create     the owner, in Terminal: add the missing ones, one at a time
  agent_accounts.py prove      the owner, in Terminal: try to open each other's folders and the owner's, which must fail

Purpose:
    The names and reasons are in decision 0012. macOS lets standard accounts look inside each other's home folders
    by default, so this closes each one. It never sees a password, never changes an account it didn't create, apart
    from closing a home folder after asking, and never deletes anything. Exit 0 is good, 1 is wrong, and 3 means
    something is missing or wasn't tested.

Usage Examples:
    python3 scripts/agent_accounts.py
    python3 scripts/agent_accounts.py create
    python3 scripts/agent_accounts.py prove

Key Input Dependencies:
    - macOS commands: dsmemberutil, sysadminctl, createhomedir, chmod, sudo, su and ls
    - For create and prove: an administrator's own Terminal
    - Python standard library only

Key Functions:
    find() - Return an account's record, or None.
    is_admin() - Say whether an account is an administrator, or None when macOS doesn't answer clearly.
    closed() - Say whether only its owner can open a home folder.
    look() - Check one account without changing anything.
    check() - Check all four accounts and the owner's own folder.
    ask() - Ask a yes or no question. Anything but yes is no.
    close_home() - Close an account's home folder to everyone else.
    add() - Create one account, close its folder and check its password.
    create() - Add the missing accounts, one at a time.
    opens() - Try to list a folder as another account.
    prove() - Check that no account can open another's folder or the owner's.
    main() - Choose what to do.
"""
from __future__ import annotations

import os
import pwd
import stat
import subprocess
import sys
from pathlib import Path
from typing import Optional

ACCOUNTS = {
    "agenthost": "runs OpenShell and the agent's VMs",
    "agentguard": "runs the Guard, the front door for remote access",
    "agentrelay": "runs the request checker, which holds the model's key",
    "agentmodel": "runs the local model",
}


def find(name: str) -> Optional[pwd.struct_passwd]:
    """Return an account's record, or None.

    Args:
        name: The account's short name.

    Returns:
        The record, or None when there is no such account.
    """
    try:
        return pwd.getpwnam(name)
    except KeyError:
        return None


# "is a member" is not inside "is not a member", but an error or an empty answer must not look like either.
def is_admin(name: str) -> Optional[bool]:
    """Say whether an account is an administrator, or None when macOS doesn't answer clearly.

    Args:
        name: The account's short name.

    Returns:
        True, False, or None when it couldn't be read.
    """
    done = subprocess.run(["dsmemberutil", "checkmembership", "-U", name, "-G", "admin"], capture_output=True, text=True)
    return {"user is a member of the group": True, "user is not a member of the group": False}.get(done.stdout.strip())


def closed(home: str, owner: int) -> Optional[bool]:
    """Say whether only its owner can open a home folder.

    Args:
        home: The folder's path.
        owner: The user number that must own it.

    Returns:
        True or False, or None when the folder can't be read.
    """
    try:
        found = os.lstat(home)
    except OSError:
        return None
    return stat.S_ISDIR(found.st_mode) and found.st_uid == owner and stat.S_IMODE(found.st_mode) & 0o077 == 0


# Unknown is never reported as right, so an unreadable account can't pass.
def look(name: str) -> int:
    """Check one account without changing anything.

    Args:
        name: The account's short name.

    Returns:
        0 when it is right, 1 when something is wrong, and 3 when it is missing or couldn't be checked.
    """
    user = find(name)
    if not user:
        print(f"TO DO       {name} doesn't exist yet. It {ACCOUNTS[name]}")
        return 3
    admin, private = is_admin(name), closed(user.pw_dir, user.pw_uid)
    if admin is None or private is None:
        print(f"NOT TESTED  {name}: macOS didn't give a clear answer about its " + ("rights" if admin is None else "home folder"))
        return 3
    print(f"{'NOT WORKING' if admin else 'WORKS      '} {name} is {'an administrator. It must be a Standard account' if admin else 'a standard account'}")
    print(f"{'WORKS      ' if private else 'NOT WORKING'} {name}'s home folder is {'closed to other accounts' if private else 'open to other accounts. Run create to close it'}")
    return 1 if admin or not private else 0


def check() -> int:
    """Check all four accounts and the owner's own folder.

    Returns:
        1 when anything is wrong, otherwise 3 when anything is missing or unknown, otherwise 0.
    """
    codes = [look(name) for name in ACCOUNTS]
    mine = closed(str(Path.home()), os.getuid())
    print({True: "WORKS       your own home folder is closed to other accounts", None: "NOT TESTED  your own home folder couldn't be read",
           False: "NOT WORKING your own home folder is open to other accounts. To close it: chmod 700 ~"}[mine])
    codes.append({True: 0, None: 3, False: 1}[mine])
    return 1 if 1 in codes else 3 if 3 in codes else 0


def ask(question: str) -> bool:
    """Ask a yes or no question. Anything but yes is no.

    Args:
        question: The question.

    Returns:
        True only for y or yes.
    """
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def close_home(user: pwd.struct_passwd) -> bool:
    """Close an account's home folder to everyone else.

    Args:
        user: The account's record.

    Returns:
        True when it is closed afterwards.
    """
    if not Path(user.pw_dir).exists():
        subprocess.run(["sudo", "createhomedir", "-c", "-u", user.pw_name], stdout=subprocess.DEVNULL)
    if closed(user.pw_dir, user.pw_uid) is False and os.lstat(user.pw_dir).st_uid == user.pw_uid:
        subprocess.run(["sudo", "chmod", "-h", "700", user.pw_dir])
    return closed(user.pw_dir, user.pw_uid) is True


# Judged by what exists afterwards, because sysadminctl's exit code isn't documented.
def add(name: str) -> int:
    """Create one account, close its folder and check its password.

    Args:
        name: The account's short name.

    Returns:
        0 when it is ready, 1 when something went wrong, and 3 when the owner said no.
    """
    print(f"\n{name}: {ACCOUNTS[name]}.\nChoose a new password for it, and save it in your password manager first.")
    if not ask(f"Create {name}?"):
        return 3
    print("If macOS asks for 'Password:', that is YOUR Mac password.")
    if subprocess.run(["sudo", "-v"]).returncode:
        print("Your Mac password wasn't accepted. Nothing was changed.")
        return 1
    print(f"Now type the NEW password for {name}. Nothing shows as you type.")
    subprocess.run(["sudo", "sysadminctl", "-addUser", name, "-fullName", name, "-password", "-"])
    user = find(name)
    if not user:
        print(f"NOT WORKING macOS didn't create {name}.")
        return 1
    close_home(user)
    if look(name):
        return 1
    print(f"Check it: type the password for {name} once more.")
    if subprocess.run(["su", "-", name, "-c", "true"]).returncode:
        print(f"NOT WORKING that password didn't work. Reset it for {name} in System Settings > Users & Groups, then run this again.")
        return 1
    print("WORKS       the password works")
    return 0


# Stops at the first problem, so one mistake isn't repeated four times.
def create() -> int:
    """Add the missing accounts, one at a time.

    Returns:
        The result of the check at the end, or 1 or 3 when it stopped early.
    """
    if is_admin(pwd.getpwuid(os.getuid()).pw_name) is not True:
        print("Stop: run this from an administrator's account.")
        return 3
    print("This adds up to four standard Mac accounts for the real setup. Each runs one part, so a break-in stays in that part.\n"
          "Do this only on the computer that will run the real setup. To undo it: System Settings > Users & Groups.")
    if not ask("Is this that computer?"):
        print("Nothing was changed.")
        return 3
    for name in ACCOUNTS:
        user = find(name)
        if not user:
            code = add(name)
            if code:
                print("Stopped. Run this again to go on from here.")
                return code
        elif closed(user.pw_dir, user.pw_uid) is not True and ask(f"\n{name} exists, but its home folder isn't closed. Close it?"):
            close_home(user)
    print("\nAll four, checked again:")
    return check()


# sudo -n never asks, so a missing password can't be mistaken for a closed folder.
def opens(name: str, folder: str) -> Optional[bool]:
    """Try to list a folder as another account.

    Args:
        name: The account to act as.
        folder: The folder to list.

    Returns:
        True when it opened, False when macOS refused it, and None for any other answer.
    """
    done = subprocess.run(["sudo", "-n", "-u", name, "/bin/ls", "-A", folder], capture_output=True, text=True, cwd="/", env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    if done.returncode == 0:
        return True
    return False if "Permission denied" in done.stderr else None


# Each account must first open its own folder. Otherwise a refusal could only mean that the test didn't run.
def prove() -> int:
    """Check that no account can open another's folder or the owner's.

    Returns:
        0 when every attempt was refused, 1 when one got in, and 3 when something couldn't be tested.
    """
    users = {name: find(name) for name in ACCOUNTS}
    missing = [name for name, user in users.items() if not user]
    if missing:
        print(f"NOT TESTED  these accounts don't exist yet: {', '.join(missing)}")
        return 3
    print("This only tries to list folders. If macOS asks for 'Password:', that is YOUR Mac password.")
    if subprocess.run(["sudo", "-v"]).returncode:
        print("NOT TESTED  your Mac password wasn't accepted.")
        return 3
    homes, codes = {"your": str(Path.home()), **{name: user.pw_dir for name, user in users.items()}}, []
    for name in ACCOUNTS:
        if opens(name, homes[name]) is not True:
            print(f"NOT TESTED  {name} couldn't open even its own folder")
            codes.append(3)
            continue
        found = {other: opens(name, home) for other, home in homes.items() if other != name}
        inside, unclear = [o for o, got in found.items() if got], [o for o, got in found.items() if got is None]
        if inside:
            print(f"NOT WORKING {name} can open these home folders: {', '.join(inside)}")
        elif unclear:
            print(f"NOT TESTED  {name}: no clear answer for these home folders: {', '.join(unclear)}")
        else:
            print(f"WORKS       {name} opens its own home folder, and not yours or the others'")
        codes.append(1 if inside else 3 if unclear else 0)
    return max(codes, key=(0, 3, 1).index)


# Looking needs no person. Anything that changes or signs in does.
def main() -> int:
    """Choose what to do.

    Returns:
        The exit code, or 2 for an unknown option.
    """
    if sys.platform != "darwin":
        print("Not tested: this needs a Mac.")
        return 3
    if sys.argv[1:] in ([], ["check"]):
        return check()
    if sys.argv[1:] not in (["create"], ["prove"]):
        print(__doc__.split("\n\nPurpose:")[0])
        return 2
    if os.getuid() == 0 or not sys.stdin.isatty():
        print("Stop: the owner runs this in Terminal, without sudo in front.")
        return 3
    try:
        return {"create": create, "prove": prove}[sys.argv[1]]()
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Run it again to go on from here.")
        return 3


if __name__ == "__main__":
    sys.exit(main())
