#!/usr/bin/env python3
"""Test copy_in.py and copy_out.py with a made-up project and planted problems. Changes nothing outside a temporary folder.

Purpose:
    Tests the two transfer scripts end to end with a made-up git project in a temporary folder. It plants
    secrets, links, bad names, risky files and broken archives, and checks that each one is stopped or
    flagged with the right reason, that the real project is never changed, and that a returned change
    becomes a patch that applies exactly.

Usage Examples:
    python3 tests/test_work_in_and_out.py    (run from the skill folder, or give its full path)

Key Input Dependencies:
    - scripts/copy_in.py and scripts/copy_out.py, which this test runs as separate programs
    - git on the PATH, used to make the made-up project and for the patch checks
    - A temporary folder, deleted after each test
    - Python standard library only: io, re, subprocess, sys, tarfile, tempfile, unittest, pathlib, typing

Key Functions:
    run() - Runs one of the two scripts as a separate program and returns its exit code and output.
    WorkInAndOut.setUp() - Makes a made-up git project with one commit in a temporary folder.
    WorkInAndOut.git() - Runs a git command in the made-up project, with a made-up author.
    WorkInAndOut.write() - Writes one file in the made-up project and returns its path.
    WorkInAndOut.commit() - Stages everything in the made-up project and commits it.
    WorkInAndOut.pack() - Runs copy_in.py and checks that it packs the project.
    WorkInAndOut.give_back() - Builds the returned archive from the sent one with the given changes, then runs copy_out.py.
    WorkInAndOut.refused() - Checks that copy_out.py refuses the returned archive for the given reason, and leaves no patch.
    WorkInAndOut.test_round_trip_gives_an_exact_patch_and_leaves_the_project_alone() - Proves a returned change becomes a patch that applies exactly, and the project is not changed by the check.
    WorkInAndOut.test_no_other_account_can_read_the_work() - Proves the task folder and its files are readable by the owner only.
    WorkInAndOut.test_a_deleted_picture_is_allowed() - Proves deleting a file that isn't text still gives a patch.
    WorkInAndOut.test_unchanged_work_makes_no_patch() - Proves returned work identical to the sent work makes no patch.
    WorkInAndOut.test_copy_in_stops_on_secrets_without_printing_them() - Proves copy_in.py refuses files that look like secrets and never prints the secret itself.
    WorkInAndOut.test_copy_in_allows_ordinary_code_and_a_file_the_owner_checked() - Proves ordinary code and a file the owner has checked both pass copy_in.py.
    WorkInAndOut.test_a_checked_file_or_line_allows_no_more_than_that() - Proves --checked never hides a key added later.
    WorkInAndOut.test_copy_in_stops_when_git_would_decrypt_a_file() - Proves a file git stores scrambled isn't sent readable.
    WorkInAndOut.test_copy_out_refuses_sparse_files_without_reading_them() - Proves a tiny archive can't claim huge files.
    WorkInAndOut.test_copy_in_stops_on_links_and_bad_folders() - Proves copy_in.py refuses a folder inside the project, a file, and a link in the project.
    WorkInAndOut.test_only_the_folder_you_pick_is_sent() - Proves nothing outside the chosen folder is sent, and its patch fits the project.
    WorkInAndOut.test_disguising_characters_are_blocked_until_approved() - Proves such a file is blocked, and approval covers only that exact file.
    WorkInAndOut.test_copy_out_refuses() - Proves copy_out.py refuses each unsafe kind of entry, with its reason.
    WorkInAndOut.test_copy_out_refuses_a_broken_archive_and_drops_git_history() - Proves a cut-short archive is refused, and git history in a returned archive is left out and noted.
    WorkInAndOut.test_risky_changes_come_first_and_hidden_characters_show() - Proves risky files are listed first and hidden characters are shown, not hidden.
"""
from __future__ import annotations

import io
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from typing import Any, Optional

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
FAKE_KEY = "sk-" + "madeup0" * 5  # joined here so this file doesn't look like it holds a key


def run(script: str, *args: Any) -> tuple[int, str]:
    """Run one of the two scripts as a separate program and return its exit code and output.

    Args:
        script: The script's file name, such as 'copy_in.py'.
        *args: The arguments for the script. Each one is turned into text first.

    Returns:
        (exit code, standard output followed by standard error).
    """
    done = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)], capture_output=True, text=True)
    return done.returncode, done.stdout + done.stderr


# Each test builds its own made-up project, so no test depends on what another one left behind.
class WorkInAndOut(unittest.TestCase):
    """The transfer scripts, tested with a made-up project and planted problems."""

    def setUp(self) -> None:
        """Make a made-up git project with one commit in a temporary folder, removed after each test."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project, self.folder = Path(temp.name).resolve() / "project", Path(temp.name).resolve() / "task"
        self.project.mkdir()
        self.git("init", "-q")
        self.write("app.py", "print('hello')\n")
        self.write("run.sh", "echo hi\n").chmod(0o755)
        self.write("notes/read me.txt", "no newline at the end")
        self.commit()

    def git(self, *args: str, **more: Any) -> bytes:
        """Run a git command in the made-up project, with a made-up author.

        Args:
            *args: The git arguments, such as 'status'.
            **more: Extra keyword arguments for subprocess.run, such as input data.

        Returns:
            The command's standard output as bytes.
        """
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                               "-c", "core.hooksPath=/dev/null", *args], cwd=self.project, check=True, capture_output=True, **more).stdout

    def write(self, name: str, text: str) -> Path:
        """Write one file in the made-up project, creating its folders, and return its path.

        Args:
            name: The file's path, relative to the project.
            text: The text to write.

        Returns:
            The path of the file written.
        """
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def commit(self) -> None:
        """Stage every file in the made-up project, including ignored ones, and commit them."""
        self.git("add", "-Af")
        self.git("commit", "-qm", "x")

    def pack(self) -> None:
        """Run copy_in.py on the made-up project and check that it packs the project."""
        code, said = run("copy_in.py", self.project, self.folder)
        self.assertEqual(code, 0, said)

    # Builds the archive the VM would send back, so each test changes one thing.
    def give_back(self, change: Optional[dict[str, Optional[bytes]]] = None, *extra: tuple[str, bytes, dict[str, Any]]) -> tuple[int, str, str]:
        """Build returned.tar as the VM would: the sent files with changes (None deletes), then extra raw entries.

        Args:
            change: Changes by file name. Bytes replace the file's content, and None deletes the file.
                A name that is not in the sent archive is added as a new file.
            *extra: Raw entries to add after the others, each as (name, content, tar fields such as mode or type).

        Returns:
            (exit code of copy_out.py, its output, the review.txt it wrote).
        """
        change = dict(change or {})
        with tarfile.open(self.folder / "sent.tar") as old, tarfile.open(self.folder / "returned.tar", "w") as new:
            def add(name: str, content: bytes, mode: int = 0o644, **more: Any) -> None:
                """Add one file entry to the returned archive.

                Args:
                    name: The entry's name inside the archive.
                    content: The bytes to store.
                    mode: The Unix permission bits to store.
                    **more: Other tar fields to set on the entry, such as type or linkname.
                """
                item = tarfile.TarInfo(name)
                item.size, item.mode = len(content), mode
                for key, value in more.items():
                    setattr(item, key, value)
                new.addfile(item, io.BytesIO(content))
            for item in old:
                if item.isreg():
                    content = change.pop(item.name, old.extractfile(item).read())
                    if content is not None:
                        add("./" + item.name, content, item.mode)
            for name, content in change.items():
                add(name, content)
            for name, content, more in extra:
                add(name, content, **more)
        code, said = run("copy_out.py", self.folder)
        return code, said, (self.folder / "review.txt").read_text()

    def refused(self, reason: str, *args: Any) -> None:
        """Check that copy_out.py refuses the returned archive for the given reason, and leaves no patch.

        Args:
            reason: The text the refusal must contain.
            *args: The arguments for give_back(), such as the changes and any extra entries.
        """
        (self.folder / "changes.patch").write_text("old")
        code, said, _ = self.give_back(*args)
        self.assertEqual(code, 1, said)
        self.assertIn(reason, said)
        self.assertFalse((self.folder / "changes.patch").exists())

    # Checks the whole loop: pack, return a change, apply the patch by hand, then compare the result.
    def test_round_trip_gives_an_exact_patch_and_leaves_the_project_alone(self) -> None:
        """Proves a returned change becomes a patch that applies exactly, and the project is not changed by the check."""
        self.write("draft.txt", "not committed")
        self.pack()
        with tarfile.open(self.folder / "sent.tar") as sent:
            names = sent.getnames()
            self.assertEqual(sent.pax_headers, {})
        self.assertFalse([n for n in names if ".git" in n or "draft" in n], names)
        status = self.git("status", "--porcelain")
        code, said, _ = self.give_back({"app.py": b"print('hello you')\n", 'new "file".txt': "caf\u00e9\r\n".encode(), "notes/read me.txt": None})
        self.assertEqual(code, 0, said)
        self.assertEqual(self.git("status", "--porcelain"), status)
        self.git("apply", str(self.folder / "changes.patch"))
        self.assertEqual((self.project / "app.py").read_text(), "print('hello you')\n")
        self.assertEqual((self.project / 'new "file".txt').read_bytes(), "caf\u00e9\r\n".encode())
        self.assertFalse((self.project / "notes/read me.txt").exists())

    # The folder is made first and left open, as an owner might, so the scripts have to close it.
    def test_no_other_account_can_read_the_work(self) -> None:
        """Proves the task folder and every file in it end up readable by the owner only."""
        self.folder.mkdir()
        self.folder.chmod(0o755)
        self.pack()
        self.folder.chmod(0o755)
        self.assertEqual(self.give_back({"app.py": b"x\n"})[0], 0)
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        for name in ("sent.tar", "review.txt", "changes.patch"):
            self.assertEqual((self.folder / name).stat().st_mode & 0o777, 0o600, name)

    def test_a_deleted_picture_is_allowed(self) -> None:
        """Proves deleting a file that isn't text still gives a patch, because nothing unreadable comes back."""
        (self.project / "a.png").write_bytes(b"\x89PNG\0\xff" * 50)
        self.commit()
        self.pack()
        code, said, _ = self.give_back({"a.png": None})
        self.assertEqual(code, 0, said)
        self.git("apply", str(self.folder / "changes.patch"))
        self.assertFalse((self.project / "a.png").exists())

    def test_unchanged_work_makes_no_patch(self) -> None:
        """Proves returned work identical to the sent work makes no patch."""
        self.pack()
        code, said, _ = self.give_back()
        self.assertEqual((code, said.strip()), (0, "Nothing was changed."))
        self.assertFalse((self.folder / "changes.patch").exists())

    # Each planted secret is tried in turn. The test's own key is built from pieces so this file doesn't look like one.
    def test_copy_in_stops_on_secrets_without_printing_them(self) -> None:
        """Proves copy_in.py refuses files that look like secrets and never prints the secret itself."""
        for name, text, place in ((".env", "A=1", ".env:"), ("prod.env", "A=1", "prod.env:"), ("keys/site.pem", "x", "keys/site.pem:"), (".aws/config", "x", ".aws/config:"),
                                  ("credentials.yml.enc", "x", "credentials.yml.enc:"), (".docker/config.json", "x", ".docker/config.json:"),
                                  ("src/a.py", f"\n\nx='{FAKE_KEY}'", "src/a.py:3:"),
                                  ("b.yaml", "password: madeup12madeup34madeup", "b.yaml:1:"),
                                  ("c.yaml", 'password = "P@ssw0rd!#madeup99"', "c.yaml:1:"),
                                  (".env.example", f"KEY={FAKE_KEY}", ".env.example:1:")):
            with self.subTest(name):
                path = self.write(name, text)
                self.commit()
                code, said = run("copy_in.py", self.project, self.folder)
                self.assertEqual(code, 1, said)
                self.assertIn(place, said)
                self.assertNotIn("madeup", said)
                self.assertFalse(self.folder.exists())
                path.unlink()
                self.commit()
        utf16 = self.project / "secret_u16.txt"
        utf16.write_bytes(f"KEY={FAKE_KEY}\n".encode("utf-16"))
        self.commit()
        code, said = run("copy_in.py", self.project, self.folder)
        self.assertEqual(code, 1, said)
        self.assertIn("secret_u16.txt:1:", said)
        utf16.unlink()
        self.commit()

    def test_copy_in_allows_ordinary_code_and_a_file_the_owner_checked(self) -> None:
        """Proves ordinary code and a file the owner has checked both pass copy_in.py."""
        self.write(".env.example", "API_KEY=\n")
        self.write("c.py", "password = os.environ['DB_PASSWORD']\ntoken = get_token_from_keychain(name)\n")
        self.write("example.env", "API_KEY=\n")
        self.write("site.pem", "made up")
        self.write("crlf.txt", "a\r\nb\r\n")
        self.commit()
        code, said = run("copy_in.py", self.project, self.folder, "--checked", "site.pem")
        self.assertEqual(code, 0, said)

    # Allowing a name must not allow its text, and allowing a line must not allow what the line becomes later.
    def test_a_checked_file_or_line_allows_no_more_than_that(self) -> None:
        """Proves --checked FILE still searches the text, and FILE:LINE:CODE stops working when the line changes."""
        self.write("fake.py", f"a = 1\nkey = '{FAKE_KEY}'\n")
        self.commit()
        code, said = run("copy_in.py", self.project, self.folder, "--checked", "fake.py")
        self.assertEqual(code, 1, said)
        allow = said.split("--checked '")[1].split("'")[0]
        self.assertRegex(allow, r"^fake\.py:2:[0-9a-f]{4}$")
        self.write("fake.py", f"a = 1\nkey = '{FAKE_KEY}changed'\n")
        self.commit()
        self.assertEqual(run("copy_in.py", self.project, self.folder, "--checked", allow)[0], 1)
        self.write("fake.py", f"a = 1\nkey = '{FAKE_KEY}'\n")
        self.commit()
        code, said = run("copy_in.py", self.project, self.folder, "--checked", allow)
        self.assertEqual(code, 0, said)

    # rot13 stands in for a tool such as git-crypt, which stores files scrambled and unscrambles them on the way out.
    def test_copy_in_stops_when_git_would_decrypt_a_file(self) -> None:
        """Proves a file that git stores scrambled isn't packed readable."""
        for way in ("clean", "smudge"):
            self.git("config", f"filter.toy.{way}", "tr A-Za-z N-ZA-Mn-za-m")
        self.write(".gitattributes", "diary.txt filter=toy\n")
        self.write("diary.txt", "made-up private words\n")
        self.commit()
        self.assertNotIn(b"private", self.git("show", "HEAD:diary.txt"))
        code, said = run("copy_in.py", self.project, self.folder)
        self.assertEqual(code, 1, said)
        self.assertIn("diary.txt: git changes this file", said)
        self.assertFalse(self.folder.exists())

    # Files, links and folders inside the project must all be refused.
    def test_copy_in_stops_on_links_and_bad_folders(self) -> None:
        """Proves copy_in.py refuses a folder inside the project, a file, and a link in the project."""
        self.assertEqual(run("copy_in.py", self.project, self.project / "inside")[0], 2)
        a_file = self.project.parent / "a-file"
        a_file.write_text("x")
        self.assertEqual(run("copy_in.py", self.project, a_file)[0], 2)
        (self.project / "link").symlink_to("/etc/hosts")
        self.commit()
        code, said = run("copy_in.py", self.project, self.folder)
        self.assertEqual(code, 1, said)
        self.assertIn("link: a link", said)

    # One row per kind of unsafe entry, so each refusal reason is tested on its own.
    def test_copy_out_refuses(self) -> None:
        """Proves copy_out.py refuses each unsafe kind of entry, with its reason."""
        self.pack()
        link = {"type": tarfile.SYMTYPE, "linkname": "/etc/hosts"}
        for reason, *args in (
                ("link or special", {}, ("a", b"", link)),
                ("link or special", {}, ("a", b"", {"type": tarfile.LNKTYPE, "linkname": "app.py"})),
                ("link or special", {}, ("a", b"", {"type": tarfile.FIFOTYPE})),
                ("newly able to run", {}, ("tool", b"x", {"mode": 0o755})),
                ("newly able to run", {"app.py": None}, ("app.py", b"x", {"mode": 0o755})),
                ("special permissions", {}, ("tool", b"x", {"mode": 0o4644})),
                ("unsafe name", {"../escape": b"x"}), ("unsafe name", {"/etc/x": b"x"}), ("unsafe name", {"a\u202eb": b"x"}),
                ("unsafe name", {"a\x1b[2Jb": b"x"}),
                ("hidden git", {"sub/.git/config": b"x"}), ("hidden git", {".GIT/config": b"x"}), ("hidden git", {".g\u200cit/config": b"x"}),
                ("can't tell it", {"APP.py": b"x"}), ("can't tell it", {"Notes/x": b"x"}),
                ("included twice", {}, ("app.py", b"x", {})), ("both a file and a folder", {"app.py/x": b"x"}),
                ("not text", {"a.png": b"\x89PNG\0"}), ("too big", {"a.txt": b"x" * (5 * 2 ** 20 + 1)}),
                ("could disguise code: <U+202E>", {"app.py": "ok = 1 \u202e# hi\n".encode()}),
                ("could disguise code: <U+200B>", {"app.py": "o\u200bk = 1\n".encode()}),
                ("could disguise code: <U+000D>", {"app.py": b"bad() \rok = 1\n"}),
                ("could disguise code: <U+001B>", {"app.py": b"ok = 1 \x1b[2K# hi\n"})):
            with self.subTest(reason=reason, args=args):
                self.refused("unsafe name" if ".g\u200cit/config" in args[0] else reason, *args)

    # The patch keeps the folder's name in each path, so it fits the real project without any change.
    def test_only_the_folder_you_pick_is_sent(self) -> None:
        """Proves nothing outside the chosen folder is sent, and that its patch fits the whole project."""
        self.write("notes/deep/a.txt", "a\n")
        self.write("notes2/other.txt", "not chosen\n")
        self.write("other/.env", "A=1")  # a secret elsewhere in the project doesn't matter, because it isn't sent
        self.write("no*tes/b.txt", "b\n")
        self.commit()
        code, said = run("copy_in.py", self.project / "notes", self.folder)
        self.assertEqual(code, 0, said)
        self.assertIn("Only this folder was sent: notes/", said)
        with tarfile.open(self.folder / "sent.tar") as sent:
            self.assertEqual(sorted(x.name for x in sent if x.isreg()), ["notes/deep/a.txt", "notes/read me.txt"])
        code, said, _ = self.give_back({"notes/deep/a.txt": b"changed\n"})
        self.assertEqual(code, 0, said)
        self.git("apply", str(self.folder / "changes.patch"))
        self.assertEqual((self.project / "notes/deep/a.txt").read_text(), "changed\n")
        code, said = run("copy_in.py", self.project / "no*tes", self.project.parent / "task2")  # a star is only a letter here
        self.assertEqual(code, 0, said)
        self.assertIn("Packed 1 files", said)
        (self.project / "new").mkdir()
        self.assertEqual(run("copy_in.py", self.project / "new", self.project.parent / "task3")[0], 2)

    # The approval is tied to the file's exact content, so the agent can't use an old one for something new.
    def test_disguising_characters_are_blocked_until_approved(self) -> None:
        """Proves such a file is blocked, and that an approval covers only that exact file and only that problem."""
        self.write("old.txt", "before \u202e here\n")
        self.commit()
        self.pack()
        self.assertEqual(self.give_back({"old.txt": "before \u202e here\nmore\n".encode()})[0], 0)  # it was there already
        text = "\u200fhello\n".encode()
        code, said, review = self.give_back({"a b.txt": text})
        self.assertEqual(code, 1, said)
        self.assertNotIn("\u200f", said + review)
        self.assertFalse((self.folder / "changes.patch").exists())
        option = re.search(r"--approved '(a b\.txt:[0-9a-f]{12})'", said)[1]
        code, said = run("copy_out.py", self.folder, "--approved", option)
        self.assertEqual(code, 0, said)
        self.assertIn("a b.txt:1: hidden characters", said)  # approved, but still pointed out
        self.git("apply", str(self.folder / "changes.patch"))
        self.assertEqual((self.project / "a b.txt").read_bytes(), text)
        self.give_back({"a b.txt": text + b"new\n"})
        self.assertEqual(run("copy_out.py", self.folder, "--approved", option)[0], 1)
        self.give_back({}, ("a b.txt", text, {"mode": 0o755}))
        code, said = run("copy_out.py", self.folder, "--approved", option)
        self.assertEqual(code, 1, said)
        self.assertIn("newly able to run", said)

    def test_copy_out_refuses_sparse_files_without_reading_them(self) -> None:
        """Proves an entry of a few bytes that claims to be 5 MB is refused."""
        self.pack()
        claims = {"GNU.sparse.major": "1", "GNU.sparse.minor": "0", "GNU.sparse.name": "s", "GNU.sparse.realsize": str(5 * 2 ** 20)}
        self.refused("a sparse file", {}, ("s", b"0\n".ljust(512, b"\0"), {"pax_headers": claims}))

    # An empty, junk or cut-short archive must be refused whole, never read in part.
    def test_copy_out_refuses_a_broken_archive_and_drops_git_history(self) -> None:
        """Proves a cut-short archive is refused, and git history in a returned archive is left out and noted."""
        self.pack()
        code, _, text = self.give_back({".git/hooks/pre-commit": b"evil", "app.py": b"x\n"})
        self.assertEqual(code, 0)
        self.assertNotIn("evil", text)
        self.assertIn("DROPPED .git ENTRIES (1)", text)
        whole = (self.folder / "returned.tar").read_bytes()
        for broken in (b"", b"junk" * 500, whole[:1300]):
            (self.folder / "returned.tar").write_bytes(broken)
            code, said = run("copy_out.py", self.folder)
            self.assertEqual(code, 1, said)
            self.assertFalse((self.folder / "changes.patch").exists())

    # The owner reads the top of review.txt first, so the order and the warnings are checked together.
    def test_risky_changes_come_first_and_hidden_characters_show(self) -> None:
        """Proves risky files are listed first and hidden characters are shown, not hidden."""
        self.pack()
        code, said, text = self.give_back({
            ".github/workflows/x.yml": b"x\n", "package.json": b"{}\n", "sub/Makefile": b"x\n", ".vscode/tasks.json": b"{}\n",
            ".gitattributes": b"* binary\n", "run.sh": b"echo new\n", "lefthook.yml": b"x\n", ".mvn/extensions.xml": b"x\n",
            "gradle/wrapper/gradle-wrapper.properties": b"x\n", "AGENTS.override.md": b"x\n", "opencode.json": b"{}\n", ".vimrc": b"x\n",
            ".env": b"x\n", "api/.env.local": b"x\n", "x.terminal": b"x\n", "Tool.app/Contents/run": b"x\n", "tsconfig.json": b"{}\n",
            ".apm/hooks/hooks.json": b"{}\n", ".cargo/config.toml": b"x\n", "app.py": "ok = 1 \u00a0# hi\n".encode(), "far.py": b"x = 1" + b" " * 200 + b"; bad()\n"})
        self.assertEqual(code, 0, said)
        top, _, changes = text.partition("\nCHANGES\n")
        for expected in (".github/workflows/x.yml", "package.json", "sub/Makefile", ".vscode/tasks.json", ".gitattributes",
                         "PROGRAMS: these can be run directly\n  run.sh", "lefthook.yml", ".mvn/extensions.xml", "gradle-wrapper.properties",
                         "AGENTS.override.md", "opencode.json", ".vimrc", "\n  .env\n", "api/.env.local", "x.terminal", "Tool.app/Contents/run",
                         "tsconfig.json", ".apm/hooks/hooks.json", ".cargo/config.toml", "app.py:1: hidden", "far.py:1: a very long line"):
            self.assertIn(expected, top)
        self.assertIn("+ok = 1 <U+00A0># hi", changes)
        self.assertNotIn("\u00a0", text + said)


if __name__ == "__main__":
    unittest.main()
