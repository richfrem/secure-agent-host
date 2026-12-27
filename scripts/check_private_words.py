#!/usr/bin/env python3
"""Stop household details from being committed.

Purpose:
    Compares files, file names or a message with the owner's private word list, and refuses when one matches.
    It says where the match is, never which word it was, so its output is safe to share.

Usage Examples:
    python3 scripts/check_private_words.py                   (what is about to be committed)
    python3 scripts/check_private_words.py --all             (every file git tracks)
    python3 scripts/check_private_words.py --message FILE    (a commit message or pull request text)

Key Input Dependencies:
    - ~/.config/secure-agent-host/private-words.txt: one word or phrase on each line. "re:" starts a pattern, "#" a comment.
      It stays on the owner's computer, because the list itself is private
    - git, to read the files. Pictures and other binary files are checked by name only

Output:
    Exit code 0 when nothing matched, 1 when something did, 2 when the list is missing or broken.

Key Functions:
    load() - Read the word list.
    matches() - Find the lines of a text that hold a private word.
    git() - Run a git command.
    git_files() - Read the files to check from git.
    main() - Check what was asked and say what to do.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterator

WORDS = Path.home() / ".config/secure-agent-host/private-words.txt"


# A list with no words would pass everything, so it counts as broken.
def load(path: Path) -> list[tuple[int, re.Pattern[str]]]:
    """Read the word list.

    Args:
        path: The list.

    Returns:
        Each word's line number in the list and its pattern.

    Raises:
        ValueError: When the list is empty or a pattern is broken. The word itself isn't shown.
    """
    found = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        word = line.strip()
        if not word or word.startswith("#"):
            continue
        pattern = word[3:] if word.startswith("re:") else rf"(?<![^\W_]){re.escape(word)}(?![^\W_])"
        try:
            found.append((number, re.compile(pattern, re.IGNORECASE)))
        except re.error:
            raise ValueError(f"line {number} isn't a valid pattern") from None
    if not found:
        raise ValueError("it has no words")
    return found


def matches(text: str, words: list[tuple[int, re.Pattern[str]]]) -> list[tuple[int, int]]:
    """Find the lines of a text that hold a private word.

    Args:
        text: The text to check.
        words: What load() returned.

    Returns:
        Pairs of the text's line number and the list's line number.
    """
    return [(at, number) for at, line in enumerate(text.splitlines(), 1) for number, word in words if word.search(line)]


def git(*args: str) -> bytes:
    """Run a git command.

    Args:
        *args: The command's words.

    Returns:
        What it printed. A git error stops the check.
    """
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE).stdout


# It reads git's own copy, because the file on disk can differ from what will be committed.
def git_files(everything: bool) -> Iterator[tuple[str, str]]:
    """Read the files to check from git.

    Args:
        everything: True for every tracked file, False for only the files about to be committed.

    Yields:
        Each file's name and text. The text is empty for a binary file.
    """
    listing = ["ls-files", "-z"] if everything else ["diff", "--cached", "--name-only", "--no-renames", "--diff-filter=d", "-z"]
    top = git("rev-parse", "--show-toplevel").decode().strip()
    for name in filter(None, git("-C", top, *listing).decode("utf-8", "replace").split("\0")):
        data = git("-C", top, "cat-file", "blob", f":{name}")
        yield name, "" if b"\0" in data else data.decode("utf-8", "replace")


# File names are checked too. A name that matches is not printed, because it would show the word.
def main() -> int:
    """Check what was asked and say what to do.

    Returns:
        0 when nothing matched, 1 when something did, 2 when the check couldn't run.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0])
    parser.add_argument("--words", type=Path, default=WORDS, help="another word list")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--all", action="store_true", help="check every file git tracks")
    choice.add_argument("--message", type=Path, help="check this text file, such as a commit message")
    args = parser.parse_args()
    try:
        words = load(args.words)
        texts = [("the message", args.message.read_text(encoding="utf-8"))] if args.message else list(git_files(args.all))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Stopped: the private word check couldn't run. {type(error).__name__}: {error}\nWord list: {args.words}")
        return 2
    found = []
    for name, text in texts:
        named = matches(name, words)
        label = "a file whose name matches" if named else name
        found += [f"{label} (list line {number})" for _, number in named]
        found += [f"{label}, line {at} (list line {number})" for at, number in matches(text, words)]
    if found:
        print("Stopped: private details found.\n  " + "\n  ".join(found)
              + f"\nMake the text general, then try again. The word list is {args.words}")
        return 1
    print(f"No private details in {len(texts)} checked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
