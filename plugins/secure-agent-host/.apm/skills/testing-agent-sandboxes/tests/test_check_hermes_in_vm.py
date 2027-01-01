#!/usr/bin/env python3
"""Unit tests for check_hermes_in_vm.py, without running the VM or model.

Purpose:
    Tests the helper logic in scripts/check_hermes_in_vm.py: the Hermes settings off-switches, the sealed-VM
    checks, the relay-only checks, the stopped-relay check, and the log checks. No VM, Podman or model runs.

Usage Examples:
    cd plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes
    python3 -m unittest discover -s tests -p test_check_hermes_in_vm.py

Key Input Dependencies:
    - scripts/check_hermes_in_vm.py, loaded by file path
    - Python standard library only: importlib.util, json, tempfile, unittest, pathlib, unittest.mock

Key Functions:
    load() - Load check_hermes_in_vm.py as a module.
    HermesInVmTest.setUp() - Load the script and create a quiet Report stand-in before each test.
    HermesInVmTest.test_settings_turn_off_extras_and_point_to_relay() - Verifies off-switches and relay URL.
    HermesInVmTest.test_check_sealed_accepts_only_clean_vm() - Verifies network card, reachability and uid checks.
    HermesInVmTest.test_check_only_relay_blocks_bypass_and_other_binary() - Verifies bypass and bash blocks.
    HermesInVmTest.test_give_pass_uses_real_commands_and_hides_the_pass() - Verifies the OpenShell commands used.
    HermesInVmTest.test_check_stopped_fails_when_file_written() - Verifies stopped-relay failure detection.
    HermesInVmTest.test_check_logs_counts_sent_and_refused() - Verifies log counting and secret/refusal checks.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_hermes_in_vm.py"


def load() -> ModuleType:
    """Load check_hermes_in_vm.py as a module without running it.

    Returns:
        The loaded module.
    """
    spec = importlib.util.spec_from_file_location("check_hermes_in_vm", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Pure unit tests: every VM call is replaced with mock output.
class HermesInVmTest(unittest.TestCase):
    """Tests for check_hermes_in_vm.py's settings and check functions."""

    def setUp(self) -> None:
        """Load the script and build a Report recorder before each test."""
        self.mod = load()
        self.report = mock.Mock()

    # Matches the off-switches from check_hermes_alone.py, pointed at the relay port.
    def test_settings_turn_off_extras_and_point_to_relay(self) -> None:
        """Verifies Hermes settings disable all extras and point to the relay port."""
        cfg = json.loads(self.mod.settings("pass-1234567890123456", 19000))
        self.assertEqual(cfg["model"]["base_url"], "http://host.openshell.internal:19000/v1")
        self.assertEqual(cfg["model"]["api_key"], "pass-1234567890123456")
        self.assertFalse(cfg["model"]["streaming"])
        self.assertEqual(cfg["agent"]["reasoning_effort"], "none")
        self.assertFalse(cfg["security"]["allow_lazy_installs"])
        self.assertFalse(cfg["updates"]["check"])
        self.assertFalse(cfg["model_catalog"]["enabled"])
        self.assertEqual(cfg["plugins"]["auto_update_check_hours"], 0)
        self.assertFalse(cfg["telemetry"]["shared_metrics"]["send"])

    # Each broken probe must make check_sealed return False.
    def test_check_sealed_accepts_only_clean_vm(self) -> None:
        """Verifies check_sealed rejects extra network interfaces, reached hosts or wrong uid."""
        good = (
            "blocked example.com 80\nblocked 1.1.1.1 443\n"
            "blocked host.openshell.internal 11435\nblocked host.openshell.internal 18081\n"
            "networks lo dummy0\nuser 1000\nreadonly /opt/hermes\n"
        )
        with mock.patch.object(self.mod, "probe", return_value=good):
            self.assertTrue(self.mod.check_sealed(mock.Mock(), self.report))
        for bad in (good.replace("dummy0", "eth0"), good.replace("blocked 1.1.1.1", "REACHED 1.1.1.1"),
                    good.replace("user 1000", "user 0"), good.replace("readonly /opt/hermes", "WRITABLE /opt/hermes")):
            with mock.patch.object(self.mod, "probe", return_value=bad):
                self.assertFalse(self.mod.check_sealed(mock.Mock(), mock.Mock()))

    # A 200 answer from bash means the binary restriction failed.
    def test_check_only_relay_blocks_bypass_and_other_binary(self) -> None:
        """Verifies check_only_relay requires both blocked probes and a blocked bash request."""
        probes = (
            "blocked example.com 80\nblocked 1.1.1.1 443\n"
            "blocked host.openshell.internal 11435\nblocked host.openshell.internal 18081\n"
        )
        denied = mock.Mock(stdout='REPLY HTTP/1.1 403\n{"error":"policy_denied"}')
        with mock.patch.object(self.mod, "probe", return_value=probes), mock.patch.object(self.mod, "in_hermes", return_value=denied):
            self.assertTrue(self.mod.check_only_relay(mock.Mock(), 19000, self.report))
        allowed = mock.Mock(stdout="REPLY HTTP/1.1 200 OK\n")
        with mock.patch.object(self.mod, "probe", return_value=probes), mock.patch.object(self.mod, "in_hermes", return_value=allowed):
            self.assertFalse(self.mod.check_only_relay(mock.Mock(), 19000, mock.Mock()))

    # OpenShell has no 'profile create', and a pass in a command line shows in the list of running programs.
    def test_give_pass_uses_real_commands_and_hides_the_pass(self) -> None:
        """Verifies give_pass imports the profile, and hands over the pass by name only."""
        shell, seen_env = mock.Mock(env={}), []
        shell.gateway.side_effect = lambda *args: (seen_env.append(dict(shell.env)), (True, ""))[1]
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(self.mod, "in_hermes", return_value=mock.Mock(stdout="stand-in")):
            self.assertEqual(self.mod.give_pass(shell, Path(folder), "the-real-pass", 19000), "stand-in")
        commands = [call[0] for call in shell.gateway.call_args_list]
        self.assertEqual(commands[0][:4], ("provider", "profile", "import", "-f"))
        self.assertNotIn("the-real-pass", " ".join(" ".join(command) for command in commands))
        self.assertEqual(seen_env[1], {self.mod.PROVIDER_VAR: "the-real-pass"})
        self.assertEqual(shell.env, {})

    def test_check_stopped_fails_when_file_written(self) -> None:
        """Verifies check_stopped reports False if Hermes writes a file or returns text."""
        with mock.patch.object(self.mod, "ask", return_value=("", [], "")), \
                mock.patch.object(self.mod, "in_hermes", return_value=mock.Mock(stdout="NO\n")):
            self.mod.check_stopped(mock.Mock(), self.report)
        self.assertIs(self.report.say.call_args[0][0], True)
        self.report.reset_mock()
        with mock.patch.object(self.mod, "ask", return_value=("done", [], "")), \
                mock.patch.object(self.mod, "in_hermes", return_value=mock.Mock(stdout="YES\n")):
            self.mod.check_stopped(mock.Mock(), self.report)
        self.assertIs(self.report.say.call_args[0][0], False)

    # Needs at least 3 sent requests and only known refusal codes.
    def test_check_logs_counts_sent_and_refused(self) -> None:
        """Verifies check_logs requires at least 3 sent requests and only known refusal codes."""
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "relay.log"
            log.write_text("t SENT\nt SENT\nt SENT\nt REFUSED bad_header\n")
            with mock.patch.object(self.mod, "in_hermes", return_value=mock.Mock(stdout="ok\n")):
                self.mod.check_logs(mock.Mock(), log, self.report)
            self.assertEqual([call[0][0] for call in self.report.say.call_args_list], [True, True])
            self.report.reset_mock()
            log.write_text("t SENT\nt REFUSED unknown_field\n")
            with mock.patch.object(self.mod, "in_hermes", return_value=mock.Mock(stdout="Could not resolve host\n")):
                self.mod.check_logs(mock.Mock(), log, self.report)
            self.assertEqual([call[0][0] for call in self.report.say.call_args_list], [False, False])
            self.report.reset_mock()
            log.write_text("t SENT\nt SENT\nt SENT\n")
            with mock.patch.object(self.mod, "in_hermes", return_value=mock.Mock(stdout="")):
                self.mod.check_logs(mock.Mock(), log, self.report)
            self.assertEqual([call[0][0] for call in self.report.say.call_args_list], [None, True])


if __name__ == "__main__":
    unittest.main()
