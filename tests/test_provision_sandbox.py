#!/usr/bin/env python3
"""Unit tests for what provisioning puts in the Hermes image and sandbox. MOCK_ONLY: nothing is built.

Purpose:
    Checks that search by meaning uses pinned packages and the approved model, that the sandbox gets the same
    search files as the Mac, and that none of it lands where the agent can change the model.

Usage Examples:
    python3 tests/test_provision_sandbox.py

Key Input Dependencies:
    - scripts/provision_agenthost_sandbox.py and agent/embedding-requirements.txt
    - Python standard library only

Key Functions:
    Provision.test_image_pins_packages_and_model() - Check the image's instructions.
    Provision.test_packages_match_the_mac() - Compare versions with the Mac's list.
    Provision.test_model_must_be_the_approved_one() - Refuse a changed or missing file.
    Provision.test_sandbox_gets_the_macs_search_files() - Compare the copied files.
"""
from __future__ import annotations

import hashlib
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import provision_agenthost_sandbox as provision  # noqa: E402

MAC_PACKAGES = ROOT / "plugins/hermes-assistant/.apm/skills/managing-hermes-knowledge/requirements.txt"


# The image and the sandbox are two places: packages and model in the first, search files in the second.
class Provision(unittest.TestCase):
    """What search needs inside the sandbox."""

    def test_image_pins_packages_and_model(self) -> None:
        """Check the image's instructions."""
        text = provision.containerfile_text(provision.pinned_agent_image())
        for wanted in ("--require-hashes", "--no-deps", "--only-binary :all:", "COPY model /opt/hermes/embedding-model"):
            self.assertIn(wanted, text)
        self.assertTrue(text.endswith("USER 1000:1000\n"))
        self.assertIn("    - /opt/hermes\n", provision.POLICY.read_text().split("read_write:")[0])

    def test_packages_match_the_mac(self) -> None:
        """Compare versions with the Mac's list."""
        pins = re.findall(r"^([a-z0-9-]+==\S+)", provision.EMBEDDING_PACKAGES.read_text(), re.MULTILINE)
        self.assertIn("fastembed", [pin.split("==")[0] for pin in pins])
        self.assertLessEqual(set(pins), set(re.findall(r"^([a-z0-9-]+==\S+)", MAC_PACKAGES.read_text(), re.MULTILINE)))

    # A pretend model file stands in for the real one.
    def test_model_must_be_the_approved_one(self) -> None:
        """Refuse a changed or missing file."""
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home) / "Library/Application Support/secure-agent-host/fastembed-models" / provision.MODEL_SNAPSHOT
            folder.mkdir(parents=True)
            with mock.patch.object(provision, "MODEL_SHA256", {"m.onnx": hashlib.sha256(b"good").hexdigest()}):
                for data in (None, b"bad"):
                    (folder / "m.onnx").write_bytes(data) if data else None
                    with self.assertRaises(RuntimeError):
                        provision.model_files(Path(home))
                (folder / "m.onnx").write_bytes(b"good")
                self.assertEqual(provision.model_files(Path(home)), {"m.onnx": b"good"})

    def test_sandbox_gets_the_macs_search_files(self) -> None:
        """Compare the copied files."""
        files = {path: text for path, text, _ in provision.sandbox_files("relay", "web", "", "", "UTC")}
        for name in ("knowledge_store.py", "knowledge_vectors.py", "knowledge_search.py"):
            self.assertEqual(files[f"/sandbox/hermes-data/plugins/owner_workspace/shared/{name}"], (ROOT / "scripts" / name).read_text())
        self.assertIn("/sandbox/hermes-data/plugins/owner_workspace/library.py", files)
        for name in ("search", "show"):
            self.assertIn(f"/sandbox/hermes-data/plugins/owner_workspace/skills/{name}/SKILL.md", files)
        self.assertIn("  external_dirs:\n    - plugins/owner_workspace/skills\n", files["/sandbox/hermes-data/config.yaml"])


if __name__ == "__main__":
    unittest.main()
