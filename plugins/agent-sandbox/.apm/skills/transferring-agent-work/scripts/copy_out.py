#!/usr/bin/env python3
"""Check the agent's returned work as data, and turn it into a patch the owner can read.

  python3 scripts/copy_out.py FOLDER [--approved FILE:CODE ...]

FOLDER holds sent.tar (from copy_in.py) and returned.tar (from the VM). It writes review.txt, with the
riskiest changes first and hidden characters shown. It writes changes.patch only if nothing was refused.
A file with hidden characters that could disguise code is blocked until you approve it with --approved FILE:CODE,
as printed. The code stops working if the file changes.
It never unpacks, opens or runs a returned file, and never touches the real project.
Exit 0 means nothing was refused, with a patch if anything changed, 1 refused, 2 a wrong command. A clean result doesn't prove the code is harmless.

Purpose:
    Compares the returned archive with the sent one, without unpacking it. It refuses unsafe names, links,
    special files, programs that became runnable, and binary or damaged files. For changes it accepts, it
    builds a patch in a throwaway git store and checks that the patch gives back exactly the returned files.
    It writes review.txt with the risky changes first, and changes.patch only when nothing was refused.

Usage Examples:
    python3 scripts/copy_out.py ~/agent-tasks/task-1
    python3 scripts/copy_out.py ~/agent-tasks/task-1 --approved docs/arabic.md:3f9a0c12be47
    (then read ~/agent-tasks/task-1/review.txt, and only then apply ~/agent-tasks/task-1/changes.patch by hand)

Key Input Dependencies:
    - FOLDER/sent.tar, written by copy_in.py, and FOLDER/returned.tar, written by the VM
    - git on the PATH, used only inside a temporary store that is deleted afterwards
    - The real project is never read or changed
    - Python standard library only: argparse, hashlib, os, re, shlex, subprocess, sys, tarfile, tempfile, unicodedata, fnmatch, pathlib

Key Functions:
    hidden() - Tells whether a character is invisible or changes how text is shown.
    disguising() - Lists the characters in a line that could make code look like something else.
    approval() - Makes the text that approves one file exactly as it is now.
    shown() - Replaces each hidden character with a visible <U+XXXX> code.
    fold() - Turns a path into the form a Mac would treat as the same name.
    refusal() - Says why one entry of the archive isn't allowed, or None when it is.
    read() - Reads a tar archive without unpacking it, and records each file as (bytes, runnable).
    clashes() - Finds names a Mac would mix up, and names used as both a file and a folder.
    is_text() - Tells whether a file's bytes are UTF-8 text with no zero bytes.
    make_patch() - Builds the patch from the two versions and proves it gives back exactly the returned files.
    warnings() - Lists the risky changes first, then new lines with hidden characters or very long lines.
    disguises() - Says which added lines could disguise code, and how the owner can approve the file.
    change_problems() - Lists why changed files are refused: newly runnable, not text, or able to disguise code.
    write_private() - Creates a new 0600 file safely without following symlinks.
    review() - Writes review.txt and, if nothing was refused, changes.patch. Returns the exit code.
    main() - Checks the command line and runs the review.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
from fnmatch import fnmatchcase
from pathlib import Path

MAX_TAR, MAX_FILE, MAX_FILES = 200 * 2 ** 20, 5 * 2 ** 20, 20000
RISKS = (  # names are compared in lower case, against every part of the path
    ("RUNS BY ITSELF, or tells a tool or agent what to do", """.husky .githooks hooks .pre-commit-config.y*ml lefthook*.y*ml .lefthook* .claude .mcp.json mcp.json
     .apm .cursor .cursorrules .codex .gemini .agent .agents .windsurf .kiro agents*.md claude*.md gemini*.md skill.md copilot-instructions.md *.instructions.md .clinerules*
     .roo* .aider* .continue* .junie* opencode.json* .vscode *.code-workspace .idea .cargo .yarn .pnp.cjs .pnp.loader.mjs .pip pip.conf .curlrc .wgetrc
     .devcontainer .envrc mise.toml .mise.toml .tool-versions .npmrc .yarnrc* .pnpmfile.cjs .gitattributes .gitmodules
     .gitconfig .env .env.* *.env .direnv .lldbinit .gdbinit .vimrc .nvimrc .exrc .nvim.lua .bashrc .bash_profile .zshrc .zshenv .zprofile .profile conftest.py sitecustomize.py usercustomize.py *.pth *.command *.plist *.xcodeproj *.xcconfig
     *.app *.scpt *.scptd *.applescript *.terminal *.webloc *.mobileconfig *.workflow *.pkg"""),
    ("CI: runs with the repository's secrets once pushed", """.github .gitlab-ci.yml .circleci .buildkite azure-pipelines*.yml .gitea .forgejo .woodpecker*
     cloudbuild.y*ml buildspec.y*ml jenkinsfile* bitbucket-pipelines.yml .travis.yml .drone.yml"""),
    ("DEPENDENCIES: installing them can run code", """package.json *lock *.lock package-lock.json pnpm-lock.yaml npm-shrinkwrap.json *.lockb
     requirements*.txt requirements*.in constraints*.txt pyproject.toml setup.cfg pipfile* environment.y*ml go.mod go.sum cargo.toml
     gemfile* *.gemspec pom.xml packages.config *.csproj composer.json package.swift podfile* brewfile apm.yml bunfig.toml .mvn gradle-wrapper.properties"""),
    ("BUILD FILES and scripts: run when you build, test or start", """makefile gnumakefile *.mk makefile.am configure configure.ac cmakelists.txt *.cmake meson.build sconstruct build.ninja
     *.gradle *.gradle.kts gradle.properties gradlew* mvnw* build.rs setup.py dockerfile* containerfile* *compose*.y*ml justfile rakefile taskfile.y*ml noxfile.py tox.ini *.config.* vagrantfile procfile* .bazelrc
     build.bazel module.bazel workspace workspace.bazel turbo.json nx.json .eslintrc* .prettierrc* .babelrc* .stylelintrc* .mocharc* tsconfig*.json flake.nix shell.nix default.nix *.tf *.hcl .terraform*
     *.targets *.props *.sh *.bash *.zsh *.fish *.bat *.ps1"""),
)


class Refused(Exception):
    """The archive can't be read safely at all."""


def hidden(char: str) -> bool:
    """True for a character that doesn't show, or that changes how others show.

    Args:
        char: One character of text.

    Returns:
        True when the character is invisible, a format or private-use character, or a space that is not a normal space.
    """
    return char not in "\t\n" and (
        unicodedata.category(char) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") or "\ufe00" <= char <= "\ufe0f"
        or "\U000e0100" <= char <= "\U000e01ef" or char in "\u034f\u115f\u1160\u3164\uffa0\u2800"
        or (char != " " and unicodedata.category(char) == "Zs"))


def disguising(line: str) -> list[str]:
    """List the characters in a line that could make code look like something else.

    That covers text shown in another order, zero-width characters and screen codes. Odd spaces only get a warning.

    Args:
        line: One line of text.

    Returns:
        Each such character once, as a code such as <U+202E>, in the order they appear.
    """
    found = [c for c in line.removesuffix("\r") if c != "\t" and (unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") or c in "\u034f\u115f\u1160\u3164\uffa0")]
    return list(dict.fromkeys(f"<U+{ord(c):04X}>" for c in found))


def approval(path: str, content: bytes) -> str:
    """Make the text that approves one file exactly as it is now. Any later change to the file needs a new one.

    Args:
        path: The file's path.
        content: The file's bytes.

    Returns:
        The path, a colon and a 12-character code.
    """
    return f"{path}:{hashlib.sha256(path.encode() + b'\0' + content).hexdigest()[:12]}"


def shown(text: str) -> str:
    """Replace each hidden character with a visible code such as <U+202E>, so the owner can see it.

    Args:
        text: The text to show.

    Returns:
        The same text, with each hidden character written as <U+XXXX>.
    """
    return "".join(f"<U+{ord(c):04X}>" if hidden(c) else c for c in text)


def fold(path: str) -> str:
    """A Mac treats names that differ only in capitals or accents' encoding as the same file.

    Args:
        path: A file name or path.

    Returns:
        The path in a normal form, with capitals folded, so two names that a Mac would mix up compare equal.
    """
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())


# The order matters: the name is judged first, so a badly named folder is refused before folders are let through.
def refusal(item: tarfile.TarInfo, name: str, files: dict[str, tuple[bytes, bool]]) -> str | None:
    """Say why one entry of the archive isn't allowed.

    Args:
        item: The entry, as listed in the archive.
        name: Its path, without a leading './'.
        files: The files accepted so far, to notice one that is included twice.

    Returns:
        A short reason, or None when the entry is allowed.
    """
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts) or any(hidden(c) or c in "\t\n\\" for c in name):
        return "unsafe name"
    if any(fold(p).rstrip(" .") in (".git", "git~1") for p in parts):
        return "a hidden git folder"
    if item.isdir():
        return None
    if item.issparse():  # a few bytes that claim to be a huge file
        return "a sparse file"
    if item.type not in (tarfile.REGTYPE, tarfile.AREGTYPE):
        return "a link or special file"
    if name in files:
        return "included twice"
    if item.size > MAX_FILE:
        return "too big to review"
    return "special permissions" if item.mode & 0o7000 else None


# Reads the archive without unpacking it, and refuses anything the review can't trust.
def read(tar_path: Path, bad: list[str], dropped_git: list[str] | None = None) -> dict[str, tuple[bytes, bool]]:
    """Return {path: (content, executable)} without unpacking. Add a line to 'bad' for anything not allowed.

    Git history inside the archive (the .git folder) is skipped on purpose and counted in dropped_git.

    Args:
        tar_path: The archive to read.
        bad: The list of refusals. Each problem found is added to it as one line.
        dropped_git: Optional list recording any skipped top-level .git/ paths for the review notice.

    Returns:
        A dictionary from each allowed file's path to its bytes and whether it may run as a program.

    Raises:
        Refused: When the archive is too big, has too many files, or is cut short or damaged.
    """
    if tar_path.stat().st_size > MAX_TAR:
        raise Refused("the archive is too big")
    files, count, end, total = {}, 0, 0, 0
    with tarfile.open(tar_path, "r:") as archive:  # never compressed, and refusal() stops sparse files, so it can't blow up in size
        for item in archive:
            count += 1
            end = item.offset_data + (item.size + 511) // 512 * 512 if item.isreg() else item.offset_data
            if count > MAX_FILES:
                raise Refused("there are too many files")
            name = item.name[2:] if item.name.startswith("./") else item.name
            if item.isdir() and name in (".", ""):
                continue
            if name.split("/")[0] == ".git":  # git history is left out, but noted for the owner
                if dropped_git is not None:
                    dropped_git.append(name)
                continue
            total += item.size
            if total > MAX_TAR:
                raise Refused("the files are too big in total")
            problem = refusal(item, name, files)
            if problem:
                label = shown(name).replace("\n", "<U+000A>").replace("\t", "<U+0009>")
                bad.append(f"{label}: {problem}")
            elif not item.isdir():
                files[name] = (archive.extractfile(item).read(), bool(item.mode & 0o111))
    with open(tar_path, "rb") as raw:  # a complete archive ends in empty blocks and nothing else
        raw.seek(end)
        rest = raw.read()
    if len(rest) < 1024 or rest.strip(b"\0"):
        raise Refused("the archive is cut short or damaged")
    return files


# Names are compared in folded form, because a Mac would store 'App.py' and 'app.py' as one file.
def clashes(before: dict[str, tuple[bytes, bool]], after: dict[str, tuple[bytes, bool]]) -> list[str]:
    """Find names a Mac would mix up, and names used as both a file and a folder.

    Args:
        before: The sent files, as returned by read().
        after: The returned files, as returned by read().

    Returns:
        One line for each clash, sorted, or an empty list when there are none.
    """
    seen, found, folders = {}, [], set()
    for path in [*before, *after]:
        parts = path.split("/")
        for end in range(1, len(parts) + 1):
            part = "/".join(parts[:end])
            if seen.setdefault(fold(part), part) != part:
                found.append(f"{part}: a Mac can't tell it from {seen[fold(part)]}")
    for path in after:
        parts = path.split("/")
        folders.update("/".join(parts[:end]) for end in range(1, len(parts)))
    return sorted({*found, *(f"{p}: both a file and a folder" for p in after if p in folders)})


def is_text(content: bytes) -> bool:
    """Tell whether a file's bytes are UTF-8 text with no zero bytes.

    Args:
        content: The file's bytes.

    Returns:
        True for text that can be read and reviewed, False for anything else.
    """
    try:
        return "\0" not in content.decode("utf-8")
    except UnicodeDecodeError:
        return False


# Git does the comparing in a throwaway store, so the patch is produced the same way git would show it.
def make_patch(before: dict[str, tuple[bytes, bool]], after: dict[str, tuple[bytes, bool]]) -> bytes:
    """Let git compare the two versions inside an empty, temporary store, then prove the patch is exact.

    Args:
        before: The sent files, as returned by read().
        after: The returned files, as returned by read().

    Returns:
        The patch as bytes, which is empty when nothing changed.

    Raises:
        Refused: When applying the patch to the sent files does not give exactly the returned files.
    """
    with tempfile.TemporaryDirectory() as home:
        env = {"PATH": "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin", "HOME": home, "GIT_DIR": home + "/store",
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ATTR_NOSYSTEM": "1"}

        def git(*args: str, data: bytes = b"") -> bytes:
            """Run one git command with the throwaway settings, and return its output.

            Args:
                *args: The git arguments.
                data: Anything to send to git on standard input.

            Returns:
                The command's standard output as bytes.
            """
            return subprocess.run(["git", *args], env=env, cwd=home, input=data, check=True, capture_output=True).stdout

        git("init", "-q", "--bare", home + "/store")
        stream = []
        for name, files in (("before", before), ("after", after)):
            stream.append(b"commit refs/heads/%s\ncommitter x <x> 0 +0000\ndata 0\n" % name.encode())
            for path, (content, executable) in files.items():
                quoted = path.replace("\\", "\\\\").replace('"', '\\"').encode()
                stream.append(b'M %s inline "%s"\ndata %d\n%s\n' % (b"100755" if executable else b"100644", quoted, len(content), content))
        git("fast-import", "--quiet", data=b"".join(stream))
        patch = git("diff-tree", "-p", "--full-index", "--no-renames", "--no-ext-diff", "--no-textconv", "--no-color", "before", "after")
        git("read-tree", "before")
        if patch:
            git("apply", "--cached", "--whitespace=nowarn", data=patch)
        if git("write-tree") != git("rev-parse", "after^{tree}"):
            raise Refused("the patch doesn't match the returned files")
        return patch


# Risky names are listed first, then text that could hide something in lines the change added.
def warnings(changed: list[str], before: dict[str, tuple[bytes, bool]], after: dict[str, tuple[bytes, bool]]) -> list[str]:
    """List the risky changes first, then new lines with hidden characters or very long lines.

    Args:
        changed: The paths that differ between the sent and returned files.
        before: The sent files, as returned by read().
        after: The returned files, as returned by read().

    Returns:
        The lines for review.txt, with the most urgent section first. Empty when nothing is flagged.
    """
    lines = []
    programs = [f"  {p}" for p in changed if p in after and after[p][1]]
    if programs:
        lines += ["PROGRAMS: these can be run directly"] + programs
    for title, names in RISKS:
        patterns = names.split()
        hits = [p for p in changed if any(fnmatchcase(part, n) for part in fold(p).split("/") for n in patterns)]
        if hits:
            lines += [title] + [f"  {p}" for p in hits]
    odd = []
    for path in changed:
        old = set(before.get(path, (b"",))[0].decode("utf-8", "replace").split("\n"))
        for number, line in enumerate(after.get(path, (b"",))[0].decode("utf-8").split("\n"), 1):
            if line in old:
                continue
            if any(hidden(c) for c in line.removesuffix("\r")):
                odd.append(f"  {path}:{number}: hidden characters, shown below as <U+...>")
            if len(line) > 300 or re.search(r"\S?[ \t]{40,}\S", line):
                odd.append(f"  {path}:{number}: a very long line, or text pushed far to the right")
    return (["TEXT THAT COULD HIDE SOMETHING"] + odd if odd else []) + lines


# Only lines the agent added are judged, so text that was already in the project never blocks its work.
def disguises(path: str, old: bytes, new: bytes) -> list[str]:
    """Say which added lines hold characters that could disguise code, and how the owner can approve the file.

    Args:
        path: The file's path.
        old: The file as it was sent, or b"" when it is new.
        new: The file as it came back, which must be text.

    Returns:
        One line for each of the first five places, then the option that approves the file. Empty when there are none.
    """
    known = set(old.decode("utf-8", "replace").split("\n"))
    places = [(number, line, codes) for number, line in enumerate(new.decode("utf-8").split("\n"), 1)
              if line not in known and (codes := disguising(line))]
    if not places:
        return []
    found = [f"{path}:{number}: could disguise code: {' '.join(codes)} in: {line.strip()[:120]}" for number, line, codes in places[:5]]
    more = f" ({len(places)} lines in all)" if len(places) > 5 else ""
    return [*found, f"{path}: blocked until you approve it{more}. Only if you've looked and they belong there: --approved {shlex.quote(approval(path, new))}"]


# Approval covers disguising characters only. A new program or an unreadable file is refused whatever the owner approves.
def change_problems(changed: list[str], before: dict[str, tuple[bytes, bool]],
                    after: dict[str, tuple[bytes, bool]], approved: set[str]) -> list[str]:
    """List why changed files are refused: newly runnable, not text, or able to disguise code.

    Args:
        changed: The paths that differ between the sent and returned files.
        before: The sent files, as returned by read().
        after: The returned files, as returned by read().
        approved: What the owner approved, each as approval() makes it.

    Returns:
        One line for each reason, or an empty list when nothing is refused.
    """
    found = []
    for path in (p for p in changed if p in after):
        data, runnable = after[path]
        old, was_runnable = before.get(path, (b"", False))
        if runnable and not was_runnable:
            found.append(f"{path}: newly able to run as a program")
        if not is_text(data):
            found.append(f"{path}: not text, so it can't be read")
        elif approval(path, data) not in approved:
            found += disguises(path, old, data)
    return found


def write_private(path: Path, data: bytes) -> None:
    """Create a new owner-only (0600) file without following symlinks.

    Args:
        path: Destination file path, which must not already exist.
        data: Bytes to write.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as handle:
        handle.write(data)


# An old patch is deleted first, so a refused run can never leave one that looks like the new answer.
def review(folder: Path, approved: set[str]) -> int:
    """Write review.txt and, if nothing was refused, changes.patch. Nothing is applied to the project.

    Args:
        folder: The folder that holds sent.tar and returned.tar.
        approved: The files the owner approved, each as approval() makes it.

    Returns:
        0 when no refusal was made, and 1 when the review refused the returned work.
    """
    patch_file, bad, dropped_git = folder / "changes.patch", [], []
    if folder.is_symlink() or folder.stat().st_uid != os.getuid():
        print("REFUSED: task folder must be a real folder owned by you.")
        return 1
    folder.chmod(0o700)  # no other account may read the work, or swap the patch
    patch_file.unlink(missing_ok=True)  # an old patch must never look like the new answer
    (folder / "review.txt").unlink(missing_ok=True)
    try:
        before = read(folder / "sent.tar", problems := [])
        if problems:
            raise Refused("sent.tar isn't what copy_in.py makes")
        after = read(folder / "returned.tar", bad, dropped_git)
        changed = sorted(p for p in {*before, *after} if before.get(p) != after.get(p))
        bad += clashes(before, after) + change_problems(changed, before, after, approved)
        patch = b"" if bad else make_patch(before, after)
    except (Refused, tarfile.TarError, subprocess.CalledProcessError, OSError, ValueError, OverflowError, EOFError) as error:
        bad, patch, changed = [*bad, str(error) if isinstance(error, Refused) else f"it couldn't be checked ({type(error).__name__})"], b"", []
    if bad:
        text = "REFUSED. No patch was made, because of:\n" + "".join(f"  {line}\n" for line in bad)
    elif not changed:
        text = "Nothing was changed.\n"
    else:
        first = warnings(changed, before, after)
        if dropped_git:
            first = [f"DROPPED .git ENTRIES ({len(dropped_git)}): git history and hooks are never copied back", *first]
        text = f"{len(changed)} files changed.\n\n" + ("LOOK AT THESE FIRST\n" + "\n".join(first) if first else "Nothing on the risky list.")
        text += "\n\nCHANGES\n\n" + patch.decode("utf-8", "replace")
    write_private(folder / "review.txt", shown(text).encode("utf-8"))
    if patch:
        write_private(patch_file, patch)
    print(shown(text).split("\nCHANGES\n")[0].rstrip())
    if patch:
        print(f"\nRead {folder / 'review.txt'} first. The patch is {patch_file.name}. Nothing was applied.")
    return 1 if bad else 0


def main() -> int:
    """Check the command line, then run the review on the folder given.

    Prints the usage text and returns 2 when the folder is missing sent.tar or returned.tar.

    Returns:
        The exit code from review(), or 2 for a wrong command.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--approved", action="append", default=[], metavar="FILE:CODE")
    options = parser.parse_args()
    if not all((options.folder / name).is_file() for name in ("sent.tar", "returned.tar")):
        parser.print_help()
        return 2
    return review(options.folder.resolve(), set(options.approved))


if __name__ == "__main__":
    sys.exit(main())
