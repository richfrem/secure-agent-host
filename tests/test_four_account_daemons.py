#!/usr/bin/env python3
"""Deterministic MOCK_ONLY unit tests for scripts/install_four_account_daemons.py (ADR 0012).

  python3 tests/test_four_account_daemons.py

Purpose:
    Verifies LaunchDaemon plist generation (non-admin UserName, umask 0077, RunAtLoad,
    root-owned immutable paths, zero sudoers/passwordless sudo), fail-closed prerequisite
    and model SHA-256 validation, launchctl error propagation, and fail-closed PID-owner checks.

Usage Examples:
    python3 tests/test_four_account_daemons.py

Key Input Dependencies:
    - scripts/install_four_account_daemons.py
    - scripts/guard_nginx_config.py
    - Python standard library only

Key Functions:
    FourAccountDaemonTests.test_plist_hardening_and_account_mapping() - Checks all 7 plists.
    FourAccountDaemonTests.test_relay_launcher_passes_local_model_flag() - Verifies launch_relay.py passes --local-model for 127.0.0.1:18001.
    FourAccountDaemonTests.test_prerequisites_fail_closed_on_missing_and_bad_hash() - Rejects missing assets & hash mismatch.
    FourAccountDaemonTests.test_prerequisites_fail_closed_on_missing_extra_shard() - Rejects missing split-GGUF shards.
    FourAccountDaemonTests.test_control_daemons_propagates_launchctl_failure() - Fails closed on launchctl error.
    FourAccountDaemonTests.test_repeating_start_or_stop_is_not_a_failure() - A second start or stop succeeds.
    FourAccountDaemonTests.test_verify_fails_on_single_account_processes() - Fails when PIDs are not isolated.
    FourAccountDaemonTests.test_guard_nginx_blocks_terminal_and_admin_routes() - Verifies Guard Nginx hardening.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import guard_nginx_config as gnc  # noqa: E402
import install_four_account_daemons as fad  # noqa: E402


# Verifies ADR 0012 LaunchDaemon plist invariants, preflight, launchctl errors, and owner checks (MOCK_ONLY).
class FourAccountDaemonTests(unittest.TestCase):
    """Unit tests for ADR 0012 four-account LaunchDaemon definitions (MOCK_ONLY)."""

    # Verifies every plist targets the right ADR 0012 non-admin account with umask 0077.
    def test_plist_hardening_and_account_mapping(self) -> None:
        """All 7 plists map to non-admin ADR 0012 accounts with umask 0077 and RunAtLoad."""
        specs = fad.service_specs("/usr/bin/python3")
        self.assertEqual(len(specs), 7)
        by_port = {s["port"]: fad.build_plist(s) for s in specs}
        self.assertEqual(by_port[18001]["UserName"], "agentmodel")
        self.assertEqual(by_port[18085]["UserName"], "agentrelay")
        self.assertEqual(by_port[18086]["UserName"], "agentrelay")
        self.assertEqual(by_port[4180]["UserName"], "agentguard")
        self.assertEqual(by_port[9443]["UserName"], "agentguard")
        self.assertEqual(by_port[18771]["UserName"], "agenthost")
        self.assertEqual(by_port[18772]["UserName"], "agenthost")
        for pl in by_port.values():
            self.assertEqual(pl["Umask"], 0o077)
            self.assertTrue(pl["RunAtLoad"])
            self.assertEqual(pl["GroupName"], "staff")
            self.assertNotIn("sudo", " ".join(pl["ProgramArguments"]))
        model_args = by_port[18001]["ProgramArguments"]
        for flag in ("--alias", fad.MODEL_NAME, "--reasoning", "off", "--flash-attn", "on", "-ctk", "q4_0", "-ctv", "q4_0", "--parallel", "1"):
            self.assertIn(flag, model_args)

    # Verifies the root-owned relay launcher targets 127.0.0.1:18001 and passes --local-model.
    def test_relay_launcher_passes_local_model_flag(self) -> None:
        """launch_relay.py passes --local-model for the local 127.0.0.1:18001 backend."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            fake_oshell = root / "openshell"
            fake_oshelld = root / "openshelld"
            fake_oshell.write_bytes(b"cli")
            fake_oshelld.write_bytes(b"daemon")
            written: dict[Path, bytes] = {}
            with (
                mock.patch.object(fad, "BIN_DIR", bin_dir),
                mock.patch.object(fad, "atomic_write_file", side_effect=lambda dst, content, *_a: written.__setitem__(dst, content)),
            ):
                fad._write_launchers(staff_gid=20, openshelld_bin=fake_oshelld, openshell_cli_bin=fake_oshell)
            relay_script = written[bin_dir / "launch_relay.py"].decode("utf-8")
            self.assertIn("'--provider', 'http://127.0.0.1:18001'", relay_script)
            self.assertIn("'--local-model'", relay_script)

    # Verifies missing Guard config, bad model SHA-256, and unverified archive all fail closed.
    def test_prerequisites_fail_closed_on_missing_and_bad_hash(self) -> None:
        """validate_prerequisites fails closed on missing Guard config or wrong model SHA-256."""
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            fake_model = home / "m.gguf"
            fake_model.write_bytes(b"not-the-approved-model")
            errs = fad.validate_prerequisites(
                home, expected_model_sha="0" * 64, model_path=fake_model,
                openshelld_bin=home / "missing_openshelld", guard_verified_fn=lambda: False,
            )
            self.assertTrue(any("model_sha256_mismatch" in e for e in errs))
            self.assertTrue(any("missing_openshelld" in e for e in errs))
            self.assertTrue(any("missing_guard_config:guard.json" in e for e in errs))
            self.assertTrue(any("missing_or_invalid_oauth2_proxy_archive" in e for e in errs))

    # Verifies split-GGUF validation fails closed when any secondary shard is absent.
    def test_prerequisites_fail_closed_on_missing_extra_shard(self) -> None:
        """validate_prerequisites checks every configured split-GGUF shard when model_path is omitted."""
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            mdir = home / "models" / fad.MODEL_FOLDER
            mdir.mkdir(parents=True)
            shard1 = mdir / fad.MODEL_FILE
            shard1.write_bytes(b"shard-one")
            errs = fad.validate_prerequisites(
                home, expected_model_sha="0" * 64, model_path=None,
                openshelld_bin=home / "missing_openshelld", guard_verified_fn=lambda: False,
            )
            for extra_name, _ in fad.EXTRA_MODEL_SHARDS:
                self.assertTrue(any(f"missing_model:{mdir / extra_name}" == e for e in errs))

    def test_control_daemons_propagates_launchctl_failure(self) -> None:
        """control_daemons returns exit 1 when launchctl returns a non-zero error."""
        fake_fail = lambda *a, **k: subprocess.CompletedProcess(a[0], 5, "", "Input/output error")
        self.assertEqual(fad.control_daemons("stop", run_fn=fake_fail), 1)

    # The codes are launchctl's own: 0 from print means loaded, and 113 means not found.
    def test_repeating_start_or_stop_is_not_a_failure(self) -> None:
        """A second start or stop succeeds, but a service that failed to start still fails."""
        def launchctl(loaded: bool) -> object:
            """Make a pretend launchctl whose start and stop fail.

            Args:
                loaded: Whether print finds the service.

            Returns:
                A stand-in for subprocess.run.
            """
            return lambda command, **_: subprocess.CompletedProcess(command, (0 if loaded else 113) if command[1] == "print" else 5, "", "Input/output error")

        self.assertEqual(fad.control_daemons("start", run_fn=launchctl(True)), 0)
        self.assertEqual(fad.control_daemons("stop", run_fn=launchctl(False)), 0)
        self.assertEqual(fad.control_daemons("start", run_fn=launchctl(False)), 1)
        self.assertEqual(fad.control_daemons("stop", run_fn=launchctl(True)), 1)

    def test_verify_fails_on_single_account_processes(self) -> None:
        """verify_account_isolation fails closed when services run under a single owner account."""
        res = fad.verify_account_isolation(
            listeners_fn=lambda p: [{"pid": 1000 + p, "address": f"127.0.0.1:{p}"}],
            proc_fn=lambda pid: {"user": "owner_personal_acct"},
        )
        self.assertFalse(res["process_owners_ok"])
        self.assertFalse(res["passed"])
        self.assertTrue(any("wrong_process_owner:com.secureagenthost.model" in f for f in res["failures"]))

    # Verifies Guard Nginx blocks host-terminal/admin routes, enforces WS Origin, and binds loopback only.
    def test_guard_nginx_blocks_terminal_and_admin_routes(self) -> None:
        """Guard Nginx denies host-terminal/admin routes, pools upstream ingress, and avoids JS rewriting."""
        conf = gnc.build_guard_nginx_conf(Path("/tmp/guard-test"), "agent.tailnet.example.ts.net")
        self.assertIn("worker_connections 1024;", conf)
        self.assertIn("listen 127.0.0.1:9444;", conf)
        self.assertIn("listen 127.0.0.1:9443 ssl;", conf)
        self.assertIn("absolute_redirect off;", conf)
        self.assertIn("port_in_redirect off;", conf)
        self.assertNotIn("sub_filter", conf)
        self.assertNotIn("0.0.0.0", conf)
        self.assertIn("auth_request /oauth2/auth;", conf)
        self.assertIn("location ^~ /api/host-terminal { return 403; }", conf)
        self.assertIn("location ^~ /api/pty { return 403; }", conf)
        self.assertIn("location ^~ /api/profiles {", conf)
        self.assertIn("if ($request_method != GET) { return 403; }", conf)
        self.assertIn('if ($arg_socket != "gateway") { return 403; }', conf)
        self.assertIn('if ($http_origin = "") { return 403; }', conf)
        self.assertIn("upstream hermes_ingress { server 127.0.0.1:18772; keepalive 8; }", conf)
        self.assertIn("proxy_pass http://hermes_ingress;", conf)
        self.assertIn("limit_req zone=hermes_assets burst=500;", conf)
        self.assertNotIn("18771", conf)
        self.assertNotIn("18001", conf)
        self.assertNotIn("18085", conf)
        self.assertNotIn("18086", conf)


if __name__ == "__main__":
    unittest.main()
