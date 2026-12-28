#!/usr/bin/env python3
"""Deterministic MOCK_ONLY unit tests for scripts/hermes_workspace_sync.py.

  python3 tests/test_hermes_workspace_sync.py

Purpose:
    Verifies configurable workspace path resolution, workspace directory initialization,
    hidden Unicode/bidi control character rejection, and path-traversal blocking during
    owner-initiated export from hermes-dev.

Usage Examples:
    python3 tests/test_hermes_workspace_sync.py

Key Input Dependencies:
    - scripts/hermes_workspace_sync.py
    - Python standard library only

Key Functions:
    HermesWorkspaceSyncTests.test_init_and_config_resolution() - Checks init and workspace.json resolution.
    HermesWorkspaceSyncTests.test_safe_extract_blocks_traversal_and_hidden_chars() - Rejects bad paths & bidi chars.
"""
from __future__ import annotations

import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import hermes_workspace_sync as hws  # noqa: E402


# Unit tests for configurable workspace sync, path safety, and hidden-character scanning (MOCK_ONLY).
class HermesWorkspaceSyncTests(unittest.TestCase):
    """Unit tests for scripts/hermes_workspace_sync.py (MOCK_ONLY)."""

    # Verifies workspace init creates required folders, starter index, and persists config.
    def test_init_and_config_resolution(self) -> None:
        """init_workspace creates subdirectories, starter index, and resolves from workspace.json."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wdir = root / "hermes-workspace"
            cfg = root / "workspace.json"
            hws.init_workspace(wdir, config_file=cfg)
            self.assertTrue((wdir / "projects-index.json").is_file())
            for sub in ("inbox", "projects", "briefings", "handoffs", "backups"):
                self.assertTrue((wdir / sub).is_dir())
            self.assertEqual(hws.resolve_workspace_dir(config_file=cfg), wdir.resolve())

    # Verifies export rejects path traversal, disallowed roots, and hidden bidi characters.
    def test_safe_extract_blocks_traversal_and_hidden_chars(self) -> None:
        """_safe_extract_export writes clean files and blocks traversal or hidden Unicode."""
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            for name, data in (
                ("inbox/clean.md", b"# Clean idea\n"),
                ("inbox/evil.md", "hidden \u202e text\n".encode("utf-8")),
                ("../escape.md", b"escape"),
                ("other/nope.md", b"disallowed"),
            ):
                ti = tarfile.TarInfo(name)
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
        with tempfile.TemporaryDirectory() as td:
            wdir = Path(td)
            count, rejected = hws._safe_extract_export(buf.getvalue(), wdir)
            self.assertEqual(count, 1)
            self.assertTrue((wdir / "inbox" / "clean.md").is_file())
            self.assertFalse((wdir / "inbox" / "evil.md").exists())
            self.assertTrue(any("hidden_chars:inbox/evil.md:U+202E" in r for r in rejected))
            self.assertTrue(any("disallowed_path:../escape.md" in r for r in rejected))
            self.assertTrue(any("disallowed_path:other/nope.md" in r for r in rejected))


if __name__ == "__main__":
    unittest.main()
