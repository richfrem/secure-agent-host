#!/usr/bin/env python3
"""Pack a clean copy of a project for the agent. Stops if it finds anything that looks like a secret.

  python3 scripts/copy_in.py PROJECT FOLDER [--checked FILE ...]

Writes FOLDER/sent.tar: the committed files only, without git history. FOLDER must be outside PROJECT.
PROJECT can also be one folder inside a project. Then only that folder is sent, and nothing else.
--checked FILE allows a file name you have looked at yourself; its text is still searched. For a false alarm in the
text, --checked FILE:LINE:CODE allows that one line, as printed. Exit 0 means packed, 1 stopped, 2 a wrong command.
It prints where a secret is, never the secret. It can't recognise every secret, so know what you send.

Purpose:
    Packs the committed files of a git project into FOLDER/sent.tar, after scanning the file names and
    text for things that look like secrets. Stops with nothing written when it finds one. Never prints
    the secret itself, only where it is.

Usage Examples:
    python3 scripts/copy_in.py ~/Projects/my-project ~/agent-tasks/task-1
    python3 scripts/copy_in.py ~/Projects/my-project/docs ~/agent-tasks/task-4    (sends only docs)
    python3 scripts/copy_in.py ~/Projects/my-project ~/agent-tasks/task-2 --checked config/site.pem
    python3 scripts/copy_in.py ~/Projects/my-project ~/agent-tasks/task-3 --checked tests/sample.py:12:3f9a

Key Input Dependencies:
    - git on the PATH, and a project that is a git repository with at least one commit
    - The project's committed files, read through 'git archive' of its latest tree
    - The FOLDER path, which must be new or empty and outside the project
    - Python standard library only: argparse, hashlib, io, os, re, subprocess, sys, tarfile, pathlib

Key Functions:
    code() - Makes the short code that ties an allowed line to its exact text.
    committed() - Lists each committed file's git checksum.
    unchanged() - Says whether packed bytes are exactly what git stores.
    scan_lines() - Decodes UTF-16 if present and returns lines to search for secrets.
    problems() - Lists what must not be sent, as 'file: reason' or 'file:line: reason'.
    git() - Runs one git command in the project and returns its output as bytes.
    write_private() - Creates a new 0600 file safely without following symlinks.
    main() - Packs the project into the folder and returns the exit code.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath

SECRET_NAMES = re.compile(
    r"(\.env(\..+)?|.+\.env|\.envrc|\.netrc|\.pgpass|\.npmrc|\.pypirc|\.git-credentials|\.htpasswd|id_(rsa|dsa|ecdsa|ed25519)(_sk)?"
    r"|credentials(\.[^/]+)*|secrets?\.(json|ya?ml|toml|txt|env)|service[-_]account.*\.json|.*\.tfstate(\..+)?|.*\.tfvars"
    r"|kubeconfig|master\.key|auth\.json|.*\.(pem|key|p8|p12|pfx|jks|keystore|kdbx|ppk|age|gpg|asc|mobileprovision))", re.I)
SAFE_NAMES = re.compile(r"\.env\.(example|sample|template)|(example|sample|template)\.env", re.I)  # their contents are still searched
SECRET_FOLDERS = {".aws", ".azure", ".gcloud", ".kube", ".ssh", ".gnupg", ".docker"}
SECRET_TEXT = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY|\bsk-[A-Za-z0-9_-]{20,}|\b[sr]k_(live|test)_[A-Za-z0-9]{16,}|\b(AKIA|ASIA)[0-9A-Z]{16}\b"
    rb"|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_\w{30,}|\bglpat-[\w-]{20,}|\bhf_[A-Za-z0-9]{30,}|\bxox[abprs]-[\w-]{10,}"
    rb"|\bAIza[\w-]{35}|\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}|\btskey-[\w-]{10,}|AccountKey=[A-Za-z0-9+/=]{40,}"
    rb"|\b[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s@/${<]{6,}@"
    rb"|(?i:(password|passwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret)[\"']?\s*[:=]\s*)"
    rb"(?:[\"'](?=[^\s\"']*\d)(?=[^\s\"']*[a-zA-Z])[^\s\"']{16,}[\"']|(?=[\w+/=.~!-]*\d)(?=[\w+/=.~!-]*[a-zA-Z])[\w+/=.~!-]{16,})")


def code(path: str, line: bytes) -> str:
    """Make the short code that ties an allowed line to its exact text, so a changed line stops the pack again.

    Args:
        path: The file's path.
        line: The whole line.

    Returns:
        Four characters. That is too few to work out a secret from.
    """
    return hashlib.sha256(path.encode("utf-8", "surrogateescape") + b"\0" + line).hexdigest()[:4]


def committed(project: Path) -> dict[str, str]:
    """List each committed file's git checksum.

    Args:
        project: The top folder of the git project.

    Returns:
        A dictionary from each file's path to the checksum of the bytes git stores for it.
    """
    rows = [row.split(b"\t", 1) for row in git(project, "ls-tree", "-rz", "--full-tree", "HEAD").split(b"\0") if row]
    return {path.decode("utf-8", "surrogateescape"): about.split()[2].decode() for about, path in rows}


def unchanged(content: bytes, checksum: str) -> bool:
    """Say whether packed bytes are exactly what git stores. Only a change of line endings is allowed.

    Args:
        content: The packed file's bytes.
        checksum: The file's git checksum, or "" when git doesn't list it.

    Returns:
        False when git changed the file while packing it, for example by decrypting it.
    """
    make = hashlib.sha1 if len(checksum) == 40 else hashlib.sha256
    return any(make(b"blob %d\0" % len(data) + data).hexdigest() == checksum for data in (content, content.replace(b"\r\n", b"\n")))


def scan_lines(content: bytes) -> list[bytes]:
    """Decode UTF-16 files to UTF-8 so null-interleaved secrets can't bypass ASCII byte patterns.

    Args:
        content: Raw bytes of one file.

    Returns:
        Lines as UTF-8/raw bytes ready for SECRET_TEXT matching.
    """
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            content = content.decode("utf-16").encode("utf-8")
        except UnicodeDecodeError:
            pass
    return content.split(b"\n")


# Read-only: it checks each file's bytes in memory and never extracts anything to disk.
def problems(archive: tarfile.TarFile, checked: set[str], stored: dict[str, str]) -> list[str]:
    """List what must not be sent, as 'file: reason' or 'file:line: reason'.

    Args:
        archive: The committed files, as an open tar archive.
        checked: What the owner has looked at and allowed. A file name skips only the secret-name test.
            FILE:LINE:CODE skips one line, as long as its text is still the same.
        stored: Each committed file's git checksum, from committed().

    Returns:
        One line for each problem, or an empty list when everything may be sent.
    """
    found = []
    for item in archive:
        path = PurePosixPath(item.name)
        if item.issym() or item.islnk():
            found.append(f"{item.name}: a link, which could point outside the project")
        if not item.isreg():
            continue
        content = archive.extractfile(item).read()
        if not unchanged(content, stored.get(item.name, "")):
            found.append(f"{item.name}: git changes this file as it packs it. It may be stored encrypted, and would be sent readable")
        if item.name not in checked and (SECRET_FOLDERS & {part.lower() for part in path.parts[:-1]} or (
                SECRET_NAMES.fullmatch(path.name) and not SAFE_NAMES.fullmatch(path.name))):
            found.append(f"{item.name}: this kind of file usually holds a secret")
        for number, line in enumerate(scan_lines(content), 1):
            allow = f"{item.name}:{number}:{code(item.name, line)}"
            if SECRET_TEXT.search(line) and allow not in checked:
                found.append(f"{item.name}:{number}: looks like a key or password. Only if you're sure it isn't: --checked '{allow}'")
    return found


def git(project: Path, *args: str) -> bytes:
    """Run one git command in the project and return its output.

    Args:
        project: The folder of the git project.
        *args: The git arguments, such as 'status' or 'archive'.

    Returns:
        The command's standard output as bytes. A failed command raises an error.
    """
    return subprocess.run(["git", "-C", str(project), *args], check=True, stdout=subprocess.PIPE).stdout


def write_private(path: Path, data: bytes) -> None:
    """Create a new owner-only (0600) file without following symlinks.

    Args:
        path: Destination file path, which must not already exist.
        data: Bytes to write.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as handle:
        handle.write(data)


# Nothing is written until every check passes, so a stopped run leaves no folder behind.
def main() -> int:
    """Pack the project into the folder, or stop and say why.

    Returns:
        0 when the files are packed, 1 when a secret or link stops the pack, and 2 for a wrong command.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--checked", action="append", default=[], metavar="FILE or FILE:LINE:CODE")
    options = parser.parse_args()
    try:
        given = options.project.resolve()
        project = Path(git(given, "rev-parse", "--show-toplevel").decode().rstrip("\n")).resolve()
        part = git(given, "rev-parse", "--show-prefix").decode().rstrip("\n")  # "" for the whole project
        only = ["--", f":(literal){part}"] if part else []
        # Naming the tree, not the commit, keeps the commit's number out of the archive.
        data = git(project, "archive", "--format=tar", "HEAD^{tree}", *only)
        stored = committed(project)
        unsaved = git(project, "status", "--porcelain", *only)
    except (OSError, subprocess.CalledProcessError):
        print("Stopped: that isn't a git project, or a folder in one, with committed files.")
        return 2
    if options.folder.is_symlink():
        print("Stopped: choose a real folder, not a link.")
        return 2
    folder = options.folder.resolve()
    if folder == project or project in folder.parents or (folder.exists() and not folder.is_dir()):
        print("Stopped: choose a folder outside the project.")
        return 2
    if folder.exists() and (folder.stat().st_uid != os.getuid() or any(folder.iterdir())):
        print("Stopped: that folder isn't empty or isn't yours. Use a new one for each task.")
        return 2
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        count = sum(item.isreg() for item in archive)
        strays = [item.name for item in archive if item.isreg() and not item.name.startswith(part)]
        found = problems(archive, set(options.checked), stored) + [f"{name}: outside the folder you picked" for name in strays]
    if found:
        print("STOPPED. Nothing was packed, because of:")
        for line in found:
            print("  " + ascii(line)[1:-1])
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)  # an existing folder may be open to other accounts, the agent's included
    write_private(folder / "sent.tar", data)
    print(f"Packed {count} files into {folder / 'sent.tar'}")
    print(f"Only this folder was sent: {ascii(part)[1:-1]}" if part else "The whole project was sent.")
    if unsaved:
        print("Note: your uncommitted changes were NOT included.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
