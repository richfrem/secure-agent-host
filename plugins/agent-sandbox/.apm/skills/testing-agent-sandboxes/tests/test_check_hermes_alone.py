"""The Hermes test uses only the pinned image, turns extras off, and never starts Hermes in a container that isn't sealed.

Purpose:
    Checks check_hermes_alone.py without Podman, a model or Hermes.

Usage Examples:
    python3 tests/test_check_hermes_alone.py         run these tests alone
    python3 -m unittest discover -s tests           run every test in the skill

Key Input Dependencies:
    - scripts/check_hermes_alone.py in this skill folder
    - Python standard library only

Key Functions:
    sealed() - Run the sealed check on made-up answers.
    HermesAlone.test_only_a_pinned_image() - Checks that an image without a fingerprint is refused.
    HermesAlone.test_extras_are_off() - Checks the settings Hermes gets.
    HermesAlone.test_every_limit_counts() - Checks that one broken limit is enough to stop.
    HermesAlone.test_hermes_needs_a_sealed_container() - Checks that Hermes isn't started otherwise.
    HermesAlone.test_new_refusals_fail() - Checks that an unknown setting is noticed.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_hermes_alone as alone  # noqa: E402
from report import Report  # noqa: E402

INSIDE = "blocked a\nblocked b\nblocked c\nblocked d\nnetworks lo\nuser 10000\nshared False\n"
AROUND = "REACHED example.com\nnetworks lo eth0\nuser 501\nshared False\n"
BOX = {"EffectiveCaps": [], "HostConfig": {"Privileged": False, "Memory": 2 << 30, "PidsLimit": 256},
       "Mounts": [{"Destination": "/opt/data", "RW": True}, {"Destination": "/line", "RW": False}]}


# Each made-up answer takes the place of one real command.
def sealed(inside: str = INSIDE, around: str = AROUND, box: dict = BOX) -> bool:
    """Run the sealed check on made-up answers.

    Args:
        inside: What the harmless script says inside the container.
        around: What it says outside.
        box: The container's settings.

    Returns:
        Whether the container counts as sealed.
    """
    def podman(*args: str, **_: object) -> subprocess.CompletedProcess:
        """Answer for Podman.

        Args:
            *args: The command.
            **_: Not used.

        Returns:
            A finished command.
        """
        return subprocess.CompletedProcess([], 0, json.dumps([box]) if args[0] == "inspect" else inside)
    outside = subprocess.CompletedProcess([], 0, around)
    with mock.patch.object(alone, "podman", podman), mock.patch.object(alone.subprocess, "run", return_value=outside), \
            contextlib.redirect_stdout(io.StringIO()):
        return bool(alone.check_sealed(Report()))


# These run on every change, because the real test needs a large image and is run by hand.
class HermesAlone(unittest.TestCase):
    """The parts that keep Hermes contained."""

    def test_only_a_pinned_image(self) -> None:
        """Checks that an image without a fingerprint is refused."""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "agent").mkdir()
            file = Path(tmp, "agent/Containerfile")
            file.write_text("# note\nFROM a/b:v1@sha256:" + "0" * 64 + "\n")
            self.assertEqual(alone.image(Path(tmp)), "docker.io/a/b@sha256:" + "0" * 64)
            for bad in ("FROM a/b:latest\n", "FROM a/b:v1@sha256:123\n"):
                file.write_text(bad)
                self.assertRaises(alone.rules.NotTested, alone.image, Path(tmp))

    def test_extras_are_off(self) -> None:
        """Checks the settings Hermes gets."""
        found = json.loads(alone.settings("pass"))
        self.assertEqual((found["security"]["allow_lazy_installs"], found["updates"]["check"], found["model_catalog"]["enabled"],
                          found["plugins"]["auto_apply"], found["plugins"]["auto_update_check_hours"]), (False, False, False, False, 0))
        self.assertTrue(found["model"]["base_url"].startswith("http://127.0.0.1:"))

    # Hermes must not start when any single limit is missing, so each one is broken by itself.
    def test_every_limit_counts(self) -> None:
        """Checks that one broken limit is enough to stop."""
        self.assertTrue(sealed())
        for changed in (INSIDE.replace("blocked a", "REACHED a"), INSIDE.replace("lo", "lo eth0"), INSIDE.replace("10000", "0"), ""):
            self.assertFalse(sealed(inside=changed), changed)
        self.assertFalse(sealed(around="blocked example.com\nshared False\n"))
        self.assertFalse(sealed(around=AROUND.replace("False", "True")))
        for change in ({"EffectiveCaps": ["CAP_CHOWN"]}, {"Mounts": [*BOX["Mounts"], {"Destination": "/x", "RW": False}]},
                       {"HostConfig": {**BOX["HostConfig"], "Memory": 0}}, {"HostConfig": {**BOX["HostConfig"], "Privileged": True}}):
            self.assertFalse(sealed(box={**copy.deepcopy(BOX), **change}), change)

    # Everything around the check is replaced, so any command at all means Hermes was being prepared.
    def test_hermes_needs_a_sealed_container(self) -> None:
        """Checks that Hermes isn't started otherwise."""
        def nothing(*_: object, **__: object) -> contextlib.AbstractContextManager:
            """Take the place of the model, relay, line and container.

            Args:
                *_: Not used.
                **__: Not used.

            Returns:
                A block that does nothing.
            """
            return contextlib.nullcontext(1)
        report = Report()
        with mock.patch.object(alone.big, "serving", nothing), mock.patch.object(alone.join4, "relay", nothing), \
                mock.patch.object(alone, "line", nothing), mock.patch.object(alone, "container", nothing), \
                mock.patch.object(alone, "image", return_value="x"), mock.patch.object(alone, "check_sealed", return_value=False), \
                mock.patch.object(alone, "podman") as podman, contextlib.redirect_stdout(io.StringIO()):
            alone.run(Path("/x"), Path("/x"), report)
        podman.assert_not_called()
        self.assertEqual(report.exit_code(), 3)

    def test_new_refusals_fail(self) -> None:
        """Checks that an unknown setting is noticed."""
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            log = Path(tmp, "log")
            for extra, code in (("t REFUSED bad_header\n", 0), ("t REFUSED unknown_field\n", 1)):
                report = Report()
                log.write_text("t SENT\n" * 4 + extra)
                alone.refusals(log, report)
                self.assertEqual(report.exit_code(), code)


if __name__ == "__main__":
    unittest.main()
