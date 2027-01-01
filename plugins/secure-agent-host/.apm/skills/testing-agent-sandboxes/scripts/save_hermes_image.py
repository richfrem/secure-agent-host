#!/usr/bin/env python3
"""Save the pinned Hermes image as one read-only file with its checksum, for make_hermes_vm.py.

Run it from the owner's account. It needs no password. Without an option it only looks, and changes nothing.
It never starts Hermes: Podman makes a container without running it, and its files are copied out.

Purpose:
    OpenShell makes a VM's disk from an image file. This makes that file from the release pinned in agent/Containerfile,
    in the small Podman machine 'hermes-test', which shares no folders. The new file is finished and checked before
    it takes the old one's place, so a failure leaves the old one working.

Usage Examples:
    python3 scripts/save_hermes_image.py                      (only looks)
    python3 scripts/save_hermes_image.py save --download      (first time: fetches about 1.4 GB, 3.9 GB on disk)
    python3 scripts/save_hermes_image.py save --replace       (makes the saved file again)

Key Input Dependencies:
    - agent/Containerfile in the project: the release and its fingerprint
    - check_hermes_alone.py and trial_vm.py in the same folder
    - The 'podman', 'gzip' and 'tar' commands. Only one Podman machine can run at a time

Key Functions:
    machines() - List the Podman machines, and whether each is running.
    listed() - Read the saved checksums.
    look() - Say what is there and what is missing.
    machine_on() - Turn the Podman machine on, making it if needed, and turn it off again afterwards.
    fetch() - Make sure the machine holds the pinned image.
    export() - Copy the image's files into one compressed file.
    complete() - Check that the new file can be read to its end and holds Hermes.
    safe_folder() - Make the shared folder, and check that only the owner can change it.
    put_in_place() - Swap in the new file and its checksum, both read-only.
    save() - Do every step in order.
    main() - Read the options, then look or save.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_hermes_alone as alone  # noqa: E402
import check_relay_from_vm as join4  # noqa: E402
import trial_vm as trial  # noqa: E402

FOLDER = trial.SHARED / "images"
NAME, SUMS = "hermes.tar.gz", "SHA256SUMS"
CONTAINER = "save-hermes-image"
PROGRAM = alone.HERMES.lstrip("/")  # the file that shows the image really holds Hermes
SETTINGS = ("--cpus", "4", "--memory", "4096", "--disk-size", "20", "--volume", "")


def machines() -> dict[str, bool]:
    """List the Podman machines.

    Returns:
        Each machine's name, and whether it is running.
    """
    found = subprocess.run(["podman", "machine", "list", "--format", "json"], check=True, capture_output=True, text=True)
    return {one["Name"]: bool(one["Running"] or one["Starting"]) for one in json.loads(found.stdout or "[]")}


def listed() -> dict[str, str]:
    """Read the saved checksums.

    Returns:
        Each saved file's name and its checksum. Empty when there is no list.
    """
    path = FOLDER / SUMS
    lines = [line.split() for line in path.read_text().splitlines()] if path.is_file() else []
    return {Path(parts[1]).name: parts[0] for parts in lines if len(parts) == 2}


# The default, so running this by mistake changes nothing.
def look(image: str) -> int:
    """Say what is there and what is missing. It changes nothing.

    Args:
        image: The pinned image.

    Returns:
        0 when the saved file matches its checksum, 1 when it doesn't, 3 when there is none.
    """
    print("Pinned release:", image)
    for name, running in machines().items():
        print(f"Podman machine: {name}, {'on' if running else 'off'}")
    saved = FOLDER / NAME
    if not saved.is_file():
        print(f"TO DO   no saved image in {FOLDER}")
        return 3
    good = trial.sha256(saved) == listed().get(NAME)
    print(f"{'OK      matches' if good else 'FAILED  does not match'} its checksum: {saved}")
    return 0 if good else 1


# Another machine may hold the owner's own containers, so this script never stops it.
@contextlib.contextmanager
def machine_on() -> Iterator[None]:
    """Turn the Podman machine on, making it if needed. If this turned it on, it is turned off again.

    Yields:
        Nothing. The machine is on inside the block.

    Raises:
        trial.Failed: If another Podman machine is running.
    """
    found = machines()
    others = [name for name, running in found.items() if running and name != alone.MACHINE]
    if others:
        raise trial.Failed(f"another Podman machine is on, and only one can run. When you are ready: podman machine stop {others[0]}")
    if found.get(alone.MACHINE):
        yield
        return
    if alone.MACHINE not in found:
        subprocess.run(["podman", "machine", "init", alone.MACHINE, *SETTINGS], check=True)
    try:
        subprocess.run(["podman", "machine", "start", alone.MACHINE], check=True)
        yield
    finally:
        subprocess.run(["podman", "machine", "stop", alone.MACHINE], check=False)


def fetch(image: str, download: bool) -> None:
    """Make sure the machine holds the pinned image. Podman refuses content that doesn't match the fingerprint.

    Args:
        image: The pinned image.
        download: True when the owner agreed to the download.

    Raises:
        trial.Failed: If the image isn't there and may not be fetched, or the download fails.
    """
    if alone.podman("image", "exists", image).returncode == 0:
        return
    if not download:
        raise trial.Failed("the pinned image isn't here yet. Add --download to fetch it (about 1.4 GB)")
    if alone.podman("pull", "--quiet", image, wait=3600).returncode:
        raise trial.Failed("the download didn't work")


# 'podman export' gives only the files. The image's start command and settings are left behind, as OpenShell expects.
def export(image: str, target: Path) -> None:
    """Copy the image's files into one compressed file. The container is made but never started.

    Args:
        image: The pinned image.
        target: The new file.

    Raises:
        trial.Failed: If any part of the copy fails.
    """
    alone.podman("rm", "--force", "--ignore", CONTAINER)
    if alone.podman("create", "--pull", "never", "--network", "none", "--name", CONTAINER, image, wait=600).returncode:
        raise trial.Failed("Podman couldn't open the image")
    try:
        with open(target, "wb") as out, subprocess.Popen(
                ["podman", "-c", alone.MACHINE, "export", CONTAINER], stdout=subprocess.PIPE) as source:
            packed = subprocess.run(["gzip", "-n", "-c"], stdin=source.stdout, stdout=out, check=False)
            source.stdout.close()  # if gzip stopped early, this lets Podman stop too
        if source.returncode or packed.returncode:
            raise trial.Failed("the image wasn't copied completely")
    finally:
        alone.podman("rm", "--force", "--ignore", CONTAINER)


def complete(path: Path) -> bool:
    """Check that the new file can be read to its end and holds Hermes.

    Args:
        path: The new file.

    Returns:
        True when it does.
    """
    names = subprocess.run(["tar", "-tzf", str(path)], capture_output=True, text=True, errors="replace")
    return names.returncode == 0 and PROGRAM in names.stdout.splitlines()


def safe_folder() -> None:
    """Make the shared folder, and check that only the owner can change it. Every account can write next to it.

    Raises:
        trial.Failed: If a folder is a link, belongs to someone else, or others can write in it.
    """
    for folder in (trial.SHARED, FOLDER):
        folder.mkdir(mode=0o755, exist_ok=True)
        facts = folder.lstat()
        if folder.is_symlink() or facts.st_uid != os.getuid() or facts.st_mode & 0o022:
            raise trial.Failed(f"another account could change {folder}, so nothing is saved there")


# Between the two swaps the checksum doesn't match, so make_hermes_vm.py refuses the file. That is the safe way round.
def put_in_place(new: Path) -> str:
    """Swap in the new file and its checksum, both read-only.

    Args:
        new: The finished file, in the same folder tree.

    Returns:
        The new checksum.
    """
    sums = listed() | {NAME: trial.sha256(new)}
    text = "".join(f"{digest}  {FOLDER / name}\n" for name, digest in sorted(sums.items()))
    (new.parent / SUMS).write_text(text)
    for name, path in ((NAME, new), (SUMS, new.parent / SUMS)):
        path.chmod(0o444)
        path.replace(FOLDER / name)
    return sums[NAME]


# The new file is built in a temporary folder beside the old one, so the swap is instant and leftovers are deleted.
def save(image: str, download: bool, replace: bool) -> None:
    """Do every step in order.

    Args:
        image: The pinned image.
        download: True when the owner agreed to the download.
        replace: True when an existing saved file may be replaced.

    Raises:
        trial.Failed: If a step doesn't work. The old file is then unchanged.
    """
    if (FOLDER / NAME).exists() and not replace:
        raise trial.Failed("there is already a saved image. Add --replace to make it again")
    safe_folder()
    free = shutil.disk_usage(FOLDER).free // 10**9
    if free < trial.MIN_FREE_DISK_GB:
        raise trial.Failed(f"only {free} GB free, and this needs {trial.MIN_FREE_DISK_GB} GB")
    with tempfile.TemporaryDirectory(prefix=".new-", dir=FOLDER) as folder:
        new = Path(folder) / NAME
        with machine_on():
            fetch(image, download)
            print("Copying the image into one file. This takes a few minutes.", flush=True)
            export(image, new)
        if not complete(new):
            raise trial.Failed("the new file is damaged or doesn't hold Hermes")
        digest = put_in_place(new)
    print(f"OK      saved {FOLDER / NAME}\n        checksum {digest}\nNext: python3 scripts/make_hermes_vm.py")


# Every expected problem becomes one plain sentence instead of a page of Python.
def main() -> int:
    """Read the options, then look or save.

    Returns:
        0 when it worked, 1 when a step failed, 3 when there is no saved image yet.
    """
    parser = argparse.ArgumentParser(description="Save the pinned Hermes image with its checksum.")
    parser.add_argument("action", nargs="?", choices=("check", "save"), default="check")
    parser.add_argument("--download", action="store_true", help="fetch the image if it isn't here (about 1.4 GB)")
    parser.add_argument("--replace", action="store_true", help="replace the saved image")
    args = parser.parse_args()
    try:
        image = alone.image(join4.relay_script().parents[1])
        if args.action == "check":
            return look(image)
        save(image, args.download, args.replace)
    except (trial.Failed, alone.rules.NotTested, OSError, subprocess.SubprocessError) as problem:
        print(f"FAILED  {problem}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
