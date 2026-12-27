"""Check the parts of make_hermes_vm.py that need no VM: the settings it changes, the checksum, and putting the file back.

Purpose:
    Uses temporary folders and a pretend gateway. It starts nothing and asks for no password.

Usage Examples:
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/make_hermes_vm.py and scripts/trial_vm.py
    - Python standard library only: hashlib, pwd, sys, tempfile, unittest, pathlib

Key Functions:
    MakeHermesVm.setUp() - Makes a pretend trial with an image and its checksum.
    MakeHermesVm.test_settings_change_only_what_hermes_needs() - Proves two settings change, and odd settings are refused.
    MakeHermesVm.test_a_changed_image_is_refused() - Proves a changed or unlisted image doesn't match.
    MakeHermesVm.test_the_settings_file_always_goes_back() - Proves the usual settings return after success and failure.
"""
from __future__ import annotations

import hashlib
import pwd
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import make_hermes_vm as m  # noqa: E402

USUAL = '[openshell.drivers.vm]\nvcpus = 2\nmem_mib = 2048\noverlay_disk_mib = 8192\n'


# Every path points into a temporary folder, so the real practice trial is never touched.
class MakeHermesVm(unittest.TestCase):
    """The safe parts of making the VM, with a pretend gateway."""

    # The image is five letters, because only its checksum matters here.
    def setUp(self) -> None:
        """Make a pretend trial with an image and its checksum."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.image = self.work / "hermes.tar.gz"
        self.image.write_bytes(b"image")
        (self.work / "SHA256SUMS").write_text(f"{hashlib.sha256(b'image').hexdigest()}  /x/hermes.tar.gz\n")
        (self.work / "gateway.toml").write_text(USUAL)
        for target, name, value in ((m, "IMAGE", self.image), (m.trial, "WORK", self.work)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_settings_change_only_what_hermes_needs(self) -> None:
        """Proves only two settings change, and settings that look different, or smaller disks, are refused."""
        self.assertEqual(m.settings_for_hermes(USUAL), "[openshell.drivers.vm]\nallow_driver_config = true\nvcpus = 2\n"
                         "mem_mib = 4096\noverlay_disk_mib = 8192\n")
        with self.assertRaises(m.trial.Failed):
            m.settings_for_hermes(USUAL.replace("mem_mib", "memory"))
        with self.assertRaisesRegex(m.trial.Failed, "smaller disks"):
            m.settings_for_hermes(USUAL.replace("8192", "4096"))

    def test_a_changed_image_is_refused(self) -> None:
        """Proves a changed image, or one that isn't listed, doesn't match."""
        self.assertTrue(m.checksum_ok())
        self.image.write_bytes(b"changed")
        self.assertFalse(m.checksum_ok())
        (self.work / "SHA256SUMS").write_text("")
        self.assertFalse(m.checksum_ok())

    def test_the_settings_file_always_goes_back(self) -> None:
        """Proves the usual settings return, whether the VM was made or not."""
        me = mock.Mock(pw_name=m.trial.ACCOUNT)
        for result, code in ((["Hermes 1"], 0), (m.trial.Failed("no"), 1)):
            with self.subTest(code=code), mock.patch.object(pwd, "getpwuid", return_value=me), mock.patch.object(m.os, "chdir"), \
                    mock.patch.object(m.trial, "stop_all", return_value=True), mock.patch.object(m.trial, "Runner") as runner, \
                    mock.patch.object(m, "make", side_effect=result), mock.patch("builtins.print"):
                runner.return_value.bad = code
                runner.return_value.cli.return_value = (True, "")
                self.assertEqual(m.inner(), code)
                self.assertEqual((self.work / "gateway.toml").read_text(), USUAL)


if __name__ == "__main__":
    unittest.main()
