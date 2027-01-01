#!/usr/bin/env python3
"""Unit tests for manage_hermes_skills.py using a mocked OpenShell/SSH runner.

Purpose:
    Verifies skill slug validation, host-boundary content checks, size limits,
    and list/search/read/push/pull/remove operations with SHA-256 read-back
    verification and 0o600 ephemeral SSH config cleanup, without a live sandbox.

Usage Examples:
    python3 -m unittest discover -s plugins/secure-agent-host/.apm/skills/authoring-hermes-skills/tests -v

Key Input Dependencies:
    - ../scripts/manage_hermes_skills.py
    - Python 3.12+ standard library only

Key Functions:
    MockSshHarness.__init__() - Initialize an in-memory fake sandbox filesystem.
    MockSshHarness._handle_list() - Simulate top-level skill listing with nested counts.
    MockSshHarness._handle_search() - Simulate nested SKILL.md search skipping hidden dirs.
    MockSshHarness.__call__() - Simulate openshell ssh-config and ssh commands.
    ManageHermesSkillsTests.test_validate_skill_name_accepts_slug_and_rejects_traversal() - Verify slug regex rules.
    ManageHermesSkillsTests.test_validate_skill_text_rejects_host_paths_and_oversized() - Verify content & size rules.
    ManageHermesSkillsTests.test_list_read_push_pull_with_mock_runner() - Verify list, read, push+SHA-256, and pull.
    ManageHermesSkillsTests.test_search_skills_includes_nested_and_skips_hidden() - Verify search across nested categories.
    ManageHermesSkillsTests.test_remove_skill_requires_yes_and_deletes() - Verify --yes guard and removal.
    ManageHermesSkillsTests.test_scaffold_all_kinds_and_overwrite_refusal() - Verify template scaffolding and overwrite guard.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Optional

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import manage_hermes_skills as mhs  # noqa: E402


# Simulates openshell ssh-config and ssh commands against an in-memory skill store.
class MockSshHarness:
    """In-memory mock for OpenShell SSH subprocess calls."""

    def __init__(self, initial_skills: Optional[dict[str, bytes]] = None) -> None:
        """Initialize an in-memory fake sandbox filesystem.

        Args:
            initial_skills: Mapping of relative SKILL.md paths to bytes.
        """
        self.skills: dict[str, bytes] = dict(initial_skills or {})
        self.ssh_configs_seen: list[tuple[Path, int]] = []

    # Builds top-level directory entries with nested SKILL.md counts, skipping hidden dirs.
    def _handle_list(self) -> list[dict[str, Any]]:
        """Simulate top-level skill listing with nested counts.

        Returns:
            List of top-level skill summary dicts.
        """
        top_names = sorted({p.split("/")[0] for p in self.skills if not p.startswith(".")})
        items = []
        for name in top_names:
            has_md = f"{name}/SKILL.md" in self.skills
            nested = sum(
                1 for p in self.skills
                if p.startswith(f"{name}/") and p != f"{name}/SKILL.md" and not any(pt.startswith(".") for pt in p.split("/"))
            )
            items.append({"name": name, "has_skill_md": has_md, "nested_skill_count": nested})
        return items

    # Searches non-hidden SKILL.md paths up to depth 3 using frontmatter/heading metadata.
    def _handle_search(self, remote_cmd: str) -> list[dict[str, str]]:
        """Simulate nested SKILL.md search skipping hidden dirs.

        Args:
            remote_cmd: Remote python3 -c command containing the quoted query.

        Returns:
            List of matching skill metadata dicts.
        """
        query = shlex.split(remote_cmd)[-1].lower()
        results = []
        for rel, raw in sorted(self.skills.items()):
            parts = rel.split("/")
            if len(parts) > 4 or any(pt.startswith(".") for pt in parts):
                continue
            txt = raw.decode("utf-8", "replace")
            fm = txt.split("---", 2)[1] if txt.startswith("---") and txt.count("---") >= 2 else ""
            nm = (re.search(r"^name:\s*(.+)$", fm, re.M) or [None, parts[-2]])[1].strip()
            dm = re.search(r"^description:\s*(.+)$", fm, re.M) or re.search(r"^#\s+(.+)$", txt, re.M)
            ds = dm.group(1).strip() if dm else ""
            if query in rel.lower() or query in nm.lower() or query in ds.lower() or query in txt.lower():
                results.append({"path": rel, "name": nm, "description": ds})
        return results

    # Handles both 'openshell sandbox ssh-config' and 'ssh ... remote_cmd'.
    def __call__(
        self,
        cmd: list[str],
        input: Optional[bytes] = None,
        capture_output: bool = True,
        text: bool = False,
        env: Optional[dict[str, str]] = None,
        timeout: int = 60,
    ) -> subprocess.CompletedProcess[Any]:
        """Simulate openshell ssh-config and ssh commands.

        Args:
            cmd: Subprocess command argument list.
            input: Optional stdin bytes for remote writes.
            capture_output: Unused; always captures output.
            text: Unused; determined by command type.
            env: Environment dictionary passed to subprocess.
            timeout: Command timeout in seconds.

        Returns:
            Simulated CompletedProcess result.
        """
        if Path(cmd[0]).name == "openshell":
            return subprocess.CompletedProcess(cmd, 0, stdout="Host openshell-hermes-dev.default\n  HostName 127.0.0.1\n", stderr="")
        conf_path = Path(cmd[cmd.index("-F") + 1])
        self.ssh_configs_seen.append((conf_path, stat.S_IMODE(os.stat(conf_path).st_mode)))
        remote_cmd = cmd[-1]
        if "nested_skill_count" in remote_cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=(json.dumps(self._handle_list()) + "\n").encode("utf-8"), stderr=b"")
        if "out.append" in remote_cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=(json.dumps(self._handle_search(remote_cmd)) + "\n").encode("utf-8"), stderr=b"")
        if remote_cmd.startswith("test -f "):
            slug = re.search(r"/skills/([a-z0-9-]+)/SKILL\.md", remote_cmd).group(1)
            key = f"{slug}/SKILL.md"
            if key in self.skills:
                return subprocess.CompletedProcess(cmd, 0, stdout=self.skills[key], stderr=b"")
            return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"No such file")
        if "mv " in remote_cmd and input is not None:
            slug = re.search(r"/skills/([a-z0-9-]+)/SKILL\.md", remote_cmd).group(1)
            self.skills[f"{slug}/SKILL.md"] = input
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")
        if "rm -rf -- " in remote_cmd:
            slug = re.search(r"/skills/([a-z0-9-]+)$", remote_cmd).group(1)
            matches = [k for k in self.skills if k == f"{slug}/SKILL.md" or k.startswith(f"{slug}/")]
            if not matches:
                return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"No such directory")
            for k in matches:
                del self.skills[k]
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")
        return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"Unsupported mock command")


# Unit tests for manage_hermes_skills.py.
class ManageHermesSkillsTests(unittest.TestCase):
    """Test suite for host-side Hermes skill management."""

    # Ensures valid slugs pass and path traversal / invalid characters fail.
    def test_validate_skill_name_accepts_slug_and_rejects_traversal(self) -> None:
        """Verify slug regex rules."""
        self.assertEqual(mhs.validate_skill_name("daily-ai-digest"), "daily-ai-digest")
        self.assertEqual(mhs.validate_skill_name("a"), "a")
        bad_names = ["", "../etc", "foo/bar", "foo bar", "foo.bar", "-leading-dash", "UpperCase", "a" * 65, "ok\n"]
        for bad in bad_names:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    mhs.validate_skill_name(bad)

    # Ensures host-boundary leaks, oversized payloads, and invalid UTF-8 are rejected.
    def test_validate_skill_text_rejects_host_paths_and_oversized(self) -> None:
        """Verify content & size rules."""
        valid = b"---\nname: ok-skill\ndescription: Safe skill.\n---\n# Ok\n"
        self.assertEqual(mhs.validate_skill_text(valid), valid.decode("utf-8"))
        for leak in ("~/DigitalBrain", "brain.sqlite", "exporting-and-backing-up-hermes", "managing-digital-brain", "managing-hermes-data",
                     "managing-hermes-knowledge", "/Users/alice"):
            with self.subTest(leak=leak):
                with self.assertRaises(ValueError):
                    mhs.validate_skill_text(f"---\nname: bad\n---\nUse {leak} here.\n".encode("utf-8"))
        with self.assertRaises(ValueError):
            mhs.validate_skill_text(b"")
        with self.assertRaises(ValueError):
            mhs.validate_skill_text(b"x" * (mhs.MAX_SKILL_BYTES + 1))
        with self.assertRaises(ValueError):
            mhs.validate_skill_text(b"\xff\xfe\xfd")

    # Exercises list, read, push (with SHA-256 verify), pull, and 0o600 temp config cleanup.
    def test_list_read_push_pull_with_mock_runner(self) -> None:
        """Verify list, read, push+SHA-256, and pull."""
        harness = MockSshHarness({
            "daily-ai-digest/SKILL.md": b"# Daily AI Digest\n",
            "research/topic-a/SKILL.md": b"# Topic A\n",
        })
        listed = mhs.list_skills(runner=harness)
        self.assertEqual(listed, [
            {"name": "daily-ai-digest", "has_skill_md": True, "nested_skill_count": 0},
            {"name": "research", "has_skill_md": False, "nested_skill_count": 1},
        ])
        self.assertEqual(mhs.read_skill("daily-ai-digest", runner=harness), b"# Daily AI Digest\n")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src = tmp_dir / "SKILL.md"
            src.write_bytes(b"---\nname: new-skill\ndescription: Test.\n---\n# New Skill\n")
            sha = mhs.push_skill("new-skill", src, runner=harness)
            self.assertEqual(len(sha), 64)
            self.assertEqual(harness.skills["new-skill/SKILL.md"], src.read_bytes())

            dest = tmp_dir / "pulled" / "SKILL.md"
            out = mhs.pull_skill("new-skill", dest, runner=harness)
            self.assertEqual(out, dest)
            self.assertEqual(dest.read_bytes(), src.read_bytes())

        self.assertTrue(harness.ssh_configs_seen)
        for conf_path, mode in harness.ssh_configs_seen:
            self.assertEqual(mode, 0o600)
            self.assertFalse(conf_path.exists())

    # Exercises search across top-level and nested categories while skipping .hub.
    def test_search_skills_includes_nested_and_skips_hidden(self) -> None:
        """Verify search across nested categories."""
        harness = MockSshHarness({
            "daily-ai-digest/SKILL.md": b"---\nname: daily-ai-digest\ndescription: AI news.\n---\n",
            "research/paper-scout/SKILL.md": b"# Paper Scout\nFinds AI papers.\n",
            ".hub/hidden-skill/SKILL.md": b"---\nname: hidden-skill\ndescription: AI hidden.\n---\n",
        })
        matches = mhs.search_skills("AI", runner=harness)
        self.assertEqual(matches, [
            {"path": "daily-ai-digest/SKILL.md", "name": "daily-ai-digest", "description": "AI news."},
            {"path": "research/paper-scout/SKILL.md", "name": "paper-scout", "description": "Paper Scout"},
        ])

    # Ensures remove refuses without --yes, rejects bad slugs, and removes existing skills.
    def test_remove_skill_requires_yes_and_deletes(self) -> None:
        """Verify --yes guard and removal."""
        harness = MockSshHarness({"old-skill/SKILL.md": b"# Old\n"})
        with self.assertRaises(ValueError):
            mhs.remove_skill("old-skill", yes=False, runner=harness)
        self.assertIn("old-skill/SKILL.md", harness.skills)
        with self.assertRaises(ValueError):
            mhs.remove_skill("../bad", yes=True, runner=harness)
        self.assertEqual(mhs.remove_skill("old-skill", yes=True, runner=harness), {"removed": "old-skill"})
        self.assertNotIn("old-skill/SKILL.md", harness.skills)
        with self.assertRaises(RuntimeError):
            mhs.remove_skill("old-skill", yes=True, runner=harness)

    # Verifies scaffold renders all 3 template kinds validly and refuses overwrite without --force.
    def test_scaffold_all_kinds_and_overwrite_refusal(self) -> None:
        """Verify template scaffolding and overwrite guard."""
        for kind in ("research", "digest", "workspace-search"):
            with self.subTest(kind=kind):
                rendered = mhs.scaffold_skill("my-topic", kind, "Test skill description.", category="testing")
                self.assertIn("name: my-topic", rendered)
                self.assertIn("# My Topic", rendered)
                self.assertIn("category: testing", rendered)
                self.assertNotIn("__NAME__", rendered)
                mhs.validate_skill_text(rendered.encode("utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "SKILL.md"
            mhs.scaffold_skill("my-topic", "research", "First.", output_path=out)
            self.assertTrue(out.is_file())
            with self.assertRaises(FileExistsError):
                mhs.scaffold_skill("my-topic", "research", "Second.", output_path=out)
            mhs.scaffold_skill("my-topic", "research", "Forced.", output_path=out, force=True)
            self.assertIn("Forced.", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
