"""Check save_hermes_image.py without Podman, a download or the real shared folder.

Purpose:
    A pretend Podman stands in for the real one. The tests prove that a failure keeps the old file, that another
    Podman machine is never stopped, and that nothing is downloaded without the owner's yes.

Usage Examples:
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/save_hermes_image.py and scripts/make_hermes_vm.py
    - The 'tar' command, and Python's standard library

Key Functions:
    packed() - Make a small image file.
    SaveHermesImage.setUp() - Point every path into a temporary folder.
    SaveHermesImage.save() - Save with a pretend machine and a pretend export.
    SaveHermesImage.test_the_saved_file_is_accepted_by_make_hermes_vm() - Proves the two scripts agree on the checksum.
    SaveHermesImage.test_a_failure_keeps_the_old_file() - Proves damaged or wrong files never replace a good one.
    SaveHermesImage.test_an_old_file_needs_replace() - Proves the old file isn't replaced without the option.
    SaveHermesImage.test_another_machine_is_never_stopped() - Proves the script stops instead.
    SaveHermesImage.test_the_machine_goes_back_to_how_it_was() - Proves it is turned off only if this turned it on.
    SaveHermesImage.test_no_download_without_a_yes() - Proves a missing image isn't fetched by itself.
    SaveHermesImage.test_a_folder_others_can_change_is_refused() - Proves an open or linked folder is refused.
    SaveHermesImage.test_looking_tells_missing_changed_and_good_apart() - Proves the three exit codes.
"""
from __future__ import annotations

import contextlib
import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import make_hermes_vm as maker  # noqa: E402
import save_hermes_image as s  # noqa: E402


def packed(name: str = s.PROGRAM) -> bytes:
    """Make a small image file.

    Args:
        name: The one file it holds.

    Returns:
        The file's bytes.
    """
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        archive.addfile(tarfile.TarInfo(name))
    return out.getvalue()


# Every path points into a temporary folder, so the real saved image is never touched.
class SaveHermesImage(unittest.TestCase):
    """Saving the image, with a pretend Podman."""

    def setUp(self) -> None:
        """Point every path into a temporary folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.shared = Path(folder.name) / "shared"
        self.images = self.shared / "images"
        for target, name, value in ((s, "FOLDER", self.images), (s.trial, "SHARED", self.shared),
                                    (s.trial, "MIN_FREE_DISK_GB", 0), (maker, "IMAGE", self.images / s.NAME)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, content: bytes, replace: bool = False) -> None:
        """Save with a pretend machine and a pretend export.

        Args:
            content: What the pretend export writes.
            replace: True when the old file may be replaced.
        """
        with mock.patch.object(s, "machine_on", contextlib.nullcontext), mock.patch.object(s, "fetch"), \
                mock.patch.object(s, "export", lambda image, target: target.write_bytes(content)), \
                contextlib.redirect_stdout(io.StringIO()):
            s.save("image", False, replace)

    def test_the_saved_file_is_accepted_by_make_hermes_vm(self) -> None:
        """Proves the checksum matches, other files stay listed, and both files are read-only."""
        self.images.mkdir(parents=True)
        (self.images / s.SUMS).write_text("abc  /x/alpine.tar\n")
        self.save(packed())
        self.assertTrue(maker.checksum_ok())
        self.assertEqual(s.listed()["alpine.tar"], "abc")
        self.assertEqual({path.stat().st_mode & 0o777 for path in self.images.iterdir()}, {0o444})
        self.assertEqual({path.name for path in self.images.iterdir()}, {s.NAME, s.SUMS})

    def test_a_failure_keeps_the_old_file(self) -> None:
        """Proves a cut-off file, or one without Hermes, never replaces a good one, and nothing is left behind."""
        self.save(packed())
        for bad in (packed()[:-20], packed("etc/passwd"), b""):
            with self.assertRaises(s.trial.Failed):
                self.save(bad, replace=True)
            self.assertTrue(maker.checksum_ok())
            self.assertEqual(len(list(self.images.iterdir())), 2)

    def test_an_old_file_needs_replace(self) -> None:
        """Proves the old file isn't replaced without the option."""
        self.save(packed())
        with self.assertRaisesRegex(s.trial.Failed, "--replace"):
            self.save(packed())

    def test_another_machine_is_never_stopped(self) -> None:
        """Proves the script stops with an explanation, and runs no Podman command."""
        with mock.patch.object(s, "machines", return_value={"mine": True, s.alone.MACHINE: False}), \
                mock.patch.object(s.subprocess, "run") as run:
            with self.assertRaisesRegex(s.trial.Failed, "podman machine stop mine"), s.machine_on():
                self.fail("it went on")
        run.assert_not_called()

    def test_the_machine_goes_back_to_how_it_was(self) -> None:
        """Proves it is made only when missing, and turned off only if this script turned it on."""
        for found, expected in (({s.alone.MACHINE: True}, []), ({s.alone.MACHINE: False}, ["start", "stop"]),
                                ({}, ["init", "start", "stop"])):
            with mock.patch.object(s, "machines", return_value=found), mock.patch.object(s.subprocess, "run") as run:
                with s.machine_on():
                    pass
            self.assertEqual([call.args[0][2] for call in run.call_args_list], expected)

    def test_no_download_without_a_yes(self) -> None:
        """Proves a missing image is fetched only with --download."""
        with mock.patch.object(s.alone, "podman", return_value=SimpleNamespace(returncode=1)) as podman:
            with self.assertRaisesRegex(s.trial.Failed, "--download"):
                s.fetch("image", False)
            self.assertEqual([call.args[0] for call in podman.call_args_list], ["image"])

    def test_a_folder_others_can_change_is_refused(self) -> None:
        """Proves a folder that others can write in, or a link, is refused."""
        self.images.mkdir(parents=True)
        with mock.patch.object(s.os, "getuid", return_value=-1), self.assertRaisesRegex(s.trial.Failed, "another account"):
            s.safe_folder()
        self.images.rmdir()
        self.images.symlink_to(self.shared.parent)
        with self.assertRaisesRegex(s.trial.Failed, "another account"):
            s.safe_folder()

    def test_looking_tells_missing_changed_and_good_apart(self) -> None:
        """Proves the exit codes: 3 for no file, 0 for a good one and 1 for a changed one."""
        with mock.patch.object(s, "machines", return_value={}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(s.look("image"), 3)
            self.save(packed())
            self.assertEqual(s.look("image"), 0)
            (self.images / s.NAME).chmod(0o600)
            (self.images / s.NAME).write_bytes(b"changed")
            self.assertEqual(s.look("image"), 1)


if __name__ == "__main__":
    unittest.main()
