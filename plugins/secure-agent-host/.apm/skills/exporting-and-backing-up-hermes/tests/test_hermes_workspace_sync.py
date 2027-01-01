#!/usr/bin/env python3
"""Unit tests for scripts/hermes_workspace_sync.py. MOCK_ONLY: no sandbox is contacted.

Purpose:
    Checks that hostile files stay out of the owner's workspace, that an edited file is never overwritten, and
    that the project list is safe to send in.

Usage Examples:
    python3 tests/test_hermes_workspace_sync.py

Key Input Dependencies:
    - scripts/hermes_workspace_sync.py
    - Python standard library only

Key Functions:
    packed() - Make a tar archive in memory.
    Export.setUp() - Make a temporary workspace.
    Export.place() - Place one version of a file.
    Export.test_only_plain_documents_pass() - Refuse programs, links, tool settings and hidden characters.
    Export.test_limits() - Refuse too much data, and an archive that is cut short.
    Export.test_joined_emoji_pass() - Let ordinary phone emoji through.
    Export.test_owner_edits_survive() - Never overwrite an edited file.
    Export.test_replaced_versions_are_kept() - Keep what an update replaces.
    Export.test_deleted_file_stays_deleted() - Don't bring back a file the owner removed.
    Export.test_link_in_the_workspace_is_refused() - Never write through a link.
    Export.test_one_blocked_path_does_not_stop_the_rest() - Place the other files.
    Export.test_write_receipt_creates_owner_only_files_and_digests() - Write owner-only receipts with digests.
    Export.test_write_receipt_marks_incomplete_on_conflict_or_refusal() - Mark complete False on conflicts or refusals.
    Settings.test_init_and_config_resolution() - Create the folders and remember them.
    Settings.test_index_rules() - Refuse unsafe or ambiguous project lists.
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hermes_workspace_sync as sync  # noqa: E402


# The archive stands in for what the sandbox would send.
def packed(files: dict[str, bytes], links: tuple[str, ...] = ()) -> io.BytesIO:
    """Make a tar archive in memory.

    Args:
        files: The content of each path.
        links: Paths to add as symbolic links to /etc/passwd.

    Returns:
        The archive, ready to read.
    """
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as archive:
        for name, content in files.items():
            item = tarfile.TarInfo(name)
            item.size = len(content)
            archive.addfile(item, io.BytesIO(content))
        for name in links:
            item = tarfile.TarInfo(name)
            item.type, item.linkname = tarfile.SYMTYPE, "/etc/passwd"
            archive.addfile(item)
    out.seek(0)
    return out


# Every test uses its own temporary folders, never the owner's workspace.
class Export(unittest.TestCase):
    """What may leave the sandbox, and how it is placed."""

    def setUp(self) -> None:
        """Make a temporary workspace."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.space, self.state = Path(temporary.name) / "space", Path(temporary.name) / "state"
        self.space.mkdir()
        self.state.mkdir()

    def place(self, content: bytes, name: str = "inbox/a.md") -> str:
        """Place one version of a file.

        Args:
            content: Hermes's version.
            name: The file's path.

        Returns:
            What happened to it.
        """
        return next(iter(sync.place_all({name: content}, self.space, self.state)))

    def test_only_plain_documents_pass(self) -> None:
        """Refuse programs, links, tool settings and hidden characters."""
        bad = {"inbox/a.sh": b"x", "inbox/a.command": b"x", "inbox/a": b"x", "inbox/run.md": b"#!/bin/sh\n", "inbox/zero.md": b"\0",
               "projects/x/CLAUDE.md": b"x", "projects/x/AGENTS.md": b"x", "projects/x/SKILL.md": b"x", "projects/x/package.json": b"{}",
               "projects/.vscode/tasks.json": b"{}", "../out.md": b"x", "/etc/a.md": b"x", "other/a.md": b"x", "top.md": b"x",
               "inbox/bidi.md": "a\u202eb".encode(), "inbox/zw.md": "a\u200bb".encode(), "inbox/na\u202eme.md": b"x",
               "inbox/a.from-hermes.md": b"x", "inbox/big.md": b"a" * (sync.MAX_FILE + 1), "inbox/OK.md": b"x"}
        files, refused = sync.read_export(packed({"inbox/ok.md": b"fine\n", **bad}, links=("inbox/link.md",)))
        self.assertEqual(files, {"inbox/ok.md": b"fine\n"})
        self.assertEqual(len(refused), len(bad) + 1)

    def test_limits(self) -> None:
        """Refuse too much data, and an archive that is cut short."""
        whole = packed({"inbox/a.md": b"a" * 50_000})
        with self.assertRaises(sync.TooBig):
            sync.read_export(sync.Limited(whole, 20_000))
        with self.assertRaises(tarfile.TarError):
            sync.read_export(io.BytesIO(whole.getvalue()[:20_000]))

    def test_joined_emoji_pass(self) -> None:
        """Let ordinary phone emoji through."""
        self.assertEqual(sync.content_problem("\U0001F468\u200d\U0001F469\u200d\U0001F467 \u2764\ufe0f\u200d\U0001F525\n".encode()), "")
        self.assertIn("U+200D", sync.content_problem("pass\u200dword".encode()))

    # Goes through three versions, because the second conflict copy is the easy one to lose.
    def test_owner_edits_survive(self) -> None:
        """Never overwrite an edited file."""
        self.assertEqual(self.place(b"one"), "new")
        (self.space / "inbox/a.md").write_bytes(b"mine")
        self.assertEqual(self.place(b"one"), "same")
        self.assertEqual(self.place(b"two"), "conflict")
        self.assertEqual((self.space / "inbox/a.md").read_bytes(), b"mine")
        self.assertEqual((self.space / "inbox/a.from-hermes.md").read_bytes(), b"two")
        (self.space / "inbox/a.from-hermes.md").write_bytes(b"mine too")
        self.assertEqual(self.place(b"three"), "conflict")
        texts = {p.read_bytes() for p in (self.space / "inbox").iterdir()}
        self.assertEqual(texts, {b"mine", b"mine too", b"three"})

    def test_replaced_versions_are_kept(self) -> None:
        """Keep what an update replaces."""
        self.place(b"one")
        self.assertEqual(self.place(b"two"), "updated")
        kept = [p.read_bytes() for p in (self.state / "versions").rglob("*.md") if p.is_file()]
        self.assertEqual(kept, [b"one"])
        self.assertEqual((self.space / "inbox/a.md").stat().st_mode & 0o777, 0o600)

    def test_deleted_file_stays_deleted(self) -> None:
        """Don't bring back a file the owner removed."""
        self.place(b"one")
        (self.space / "inbox/a.md").unlink()
        self.assertEqual(self.place(b"one"), "same")
        self.assertFalse((self.space / "inbox/a.md").exists())

    def test_link_in_the_workspace_is_refused(self) -> None:
        """Never write through a link."""
        outside = self.state / "outside"
        outside.mkdir()
        (self.space / "inbox").symlink_to(outside)
        self.assertEqual(self.place(b"one"), "refused")
        self.assertEqual(list(outside.iterdir()), [])

    def test_one_blocked_path_does_not_stop_the_rest(self) -> None:
        """Place the other files."""
        (self.space / "projects").mkdir()
        (self.space / "projects/x").write_text("the owner's file")
        done = sync.place_all({"projects/x/a.md": b"1", "research/b.md": b"2"}, self.space, self.state)
        self.assertEqual(done, {"refused": ["projects/x/a.md"], "new": ["research/b.md"]})

    # Verify both the run receipt and latest-receipt.json are owner-only with matching digests.
    def test_write_receipt_creates_owner_only_files_and_digests(self) -> None:
        """Write owner-only receipts with accurate SHA-256 digests and counts."""
        files = {"inbox/ideas.jsonl": b'{"id":"1"}\n', "research/topic.md": b"# Research: topic\n"}
        results = sync.place_all(files, self.space, self.state)
        receipt_path = sync.write_receipt(self.state, self.space, "hermes-dev", files, results, [], True)
        latest_path = self.state / "latest-receipt.json"
        self.assertTrue(receipt_path.is_file())
        self.assertTrue(latest_path.is_file())
        self.assertEqual(receipt_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(latest_path.stat().st_mode & 0o777, 0o600)
        data = json.loads(latest_path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["origin"], "hermes-dev")
        self.assertEqual(data["workspace_dir"], str(self.space.resolve()))
        self.assertTrue(data["complete"])
        self.assertEqual(data["counts"], {"new": 2, "updated": 0, "same": 0, "conflict": 0, "refused": 0})
        self.assertEqual(data["items"]["inbox/ideas.jsonl"]["sha256"], hashlib.sha256(files["inbox/ideas.jsonl"]).hexdigest())
        self.assertEqual(data["items"]["inbox/ideas.jsonl"]["bytes"], len(files["inbox/ideas.jsonl"]))
        self.assertEqual(data["items"]["inbox/ideas.jsonl"]["outcome"], "new")

    def test_write_receipt_marks_incomplete_on_conflict_or_refusal(self) -> None:
        """Mark complete False whenever conflicts or refusals exist."""
        files = {"inbox/a.md": b"one"}
        conflict_path = sync.write_receipt(self.state, self.space, "hermes-dev", files, {"conflict": ["inbox/a.md"]}, [], True)
        conflict_data = json.loads(conflict_path.read_text(encoding="utf-8"))
        self.assertFalse(conflict_data["complete"])
        self.assertEqual(conflict_data["counts"]["conflict"], 1)
        refused_path = sync.write_receipt(self.state, self.space, "hermes-dev", files, {"new": ["inbox/a.md"]}, ["bad.sh: refused"], True)
        refused_data = json.loads(refused_path.read_text(encoding="utf-8"))
        self.assertFalse(refused_data["complete"])
        self.assertEqual(refused_data["counts"]["refused"], 1)


# These read and write settings in a temporary folder only.
class Settings(unittest.TestCase):
    """The folder settings and the project list."""

    def test_init_and_config_resolution(self) -> None:
        """Create the folders and remember them."""
        with tempfile.TemporaryDirectory() as name:
            space, config = Path(name).resolve() / "space", Path(name) / "workspace.json"
            config.write_text('{"state_dir": "/kept"}')
            sync.init_workspace(space, config)
            self.assertTrue(all((space / folder).is_dir() for folder in sync.EXPORT_SUBDIRS))
            self.assertEqual(sync.resolve_workspace_dir(config_file=config), space)
            self.assertEqual(json.loads(config.read_text())["state_dir"], "/kept")
            self.assertEqual(sync.check_index(json.loads((space / "projects-index.json").read_text())), [])

    def test_index_rules(self) -> None:
        """Refuse unsafe or ambiguous project lists."""
        good = {"name": "One", "slug": "one", "aliases": ["first"]}
        self.assertEqual(sync.check_index({"projects": [good]}), [])
        for bad in ([], {"projects": {}}, {"projects": ["x"]}, {"projects": [{"name": "A", "slug": "../a"}]},
                    {"projects": [{"name": "A", "slug": "a", "aliases": "x"}]}, {"projects": [good, {"name": "Two", "slug": "two", "aliases": ["First"]}]}):
            self.assertTrue(sync.check_index(bad), bad)


if __name__ == "__main__":
    unittest.main()
