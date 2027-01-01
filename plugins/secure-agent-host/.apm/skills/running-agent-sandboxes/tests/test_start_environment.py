#!/usr/bin/env python3
"""Focused regression tests for plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py.

Purpose:
    Verifies idempotent startup orchestration, duplicate startup prevention, missing
    prerequisites (BLOCKED), wrong/unauthorized runtime identity (CONFLICT without killing
    existing processes), partial startup failure reporting, and startup report generation.
    Uses synthetic fixtures ONLY (MOCK_ONLY).

Usage Examples:
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/tests/test_start_environment.py

Key Input Dependencies:
    - plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py
    - Python standard library only

Key Functions:
    StartEnvironmentTests.test_duplicate_startup_reuses_verified_services() - All running returns READY.
    StartEnvironmentTests.test_missing_prerequisites_returns_blocked() - Failed preflight returns BLOCKED.
    StartEnvironmentTests.test_wrong_runtime_identity_returns_conflict_without_killing() - Ollama triggers CONFLICT.
    StartEnvironmentTests.test_cold_start_plans_exact_dependency_order() - Plans podman->inference->relay->gateway->hermes.
    StartEnvironmentTests.test_non_loopback_listener_triggers_conflict() - 0.0.0.0 triggers CONFLICT.
    StartEnvironmentTests.test_startup_report_writes_json_and_markdown() - Persists timestamped report safely.
    StartEnvironmentTests.test_request_id_sanitizes_untrusted_headers() - model_relay.request_id rejects unsafe headers.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(HERE))
import project  # noqa: E402

SCRIPTS = project.root() / "scripts"
sys.path.insert(0, str(SCRIPTS))
import start_environment as se  # noqa: E402

GOOD_SHA = "7753b80cb1d28880069e09c339eff2cc03e9329fb00c305c97e7d417dd56bedf"
BAD_SHA = "0" * 64


# Exercises startup planner, conflict detection, and evidence generation using synthetic state.
class StartEnvironmentTests(unittest.TestCase):
    """Regression tests for plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py (MOCK_ONLY)."""

    # Proves calling startup twice never schedules duplicate service launches.
    def test_duplicate_startup_reuses_verified_services(self) -> None:
        """Running startup when all approved services are verified returns READY with empty to_start."""
        readiness = {
            "preflight": {"status": "PASS", "backend": "llama-server"},
            "services": {
                "inference": {"state": "REUSE_VERIFIED"},
                "relay": {"state": "REUSE_VERIFIED"},
                "gateway": {"state": "REUSE_VERIFIED"},
                "podman_up": True,
                "hermes_up": True,
            },
        }
        decision, to_start, errors = se.plan_startup_actions(readiness)
        self.assertEqual((decision, to_start, errors), ("READY", [], []))

    def test_missing_prerequisites_returns_blocked(self) -> None:
        """Failed preflight (e.g. missing binary or wrong chip) returns BLOCKED without starting anything."""
        readiness = {
            "preflight": {"status": "BLOCKED", "blockers": ["required backend binary 'splash' is not installed on PATH"]},
            "services": {},
        }
        decision, to_start, errors = se.plan_startup_actions(readiness)
        self.assertEqual(decision, "BLOCKED")
        self.assertEqual(to_start, [])
        self.assertTrue(errors)

    def test_wrong_runtime_identity_returns_conflict_without_killing(self) -> None:
        """Unexpected Ollama process on port 18001 produces CONFLICT and halts startup."""
        res = se.inspect_existing_service(
            18001, "llama-server", GOOD_SHA,
            listeners_fn=lambda _: [{"pid": 999, "address": "127.0.0.1:18001"}],
            proc_fn=lambda _: {"pid": 999, "user": "owner", "lstart": "now",
                               "exe_path": "/Applications/Ollama.app/Contents/Resources/ollama",
                               "version": "ollama version is 0.40.26", "exe_sha256": BAD_SHA, "args": "ollama serve"},
        )
        self.assertEqual(res["state"], "CONFLICT")
        self.assertIn("unexpected_backend", res["reason"])

    # Proves cold start schedules all five layers in strict dependency order.
    def test_cold_start_plans_exact_dependency_order(self) -> None:
        """Cold start schedules podman -> inference -> relay -> gateway -> hermes in order."""
        readiness = {
            "preflight": {"status": "PASS", "backend": "llama-server"},
            "services": {
                "inference": {"state": "ABSENT"},
                "relay": {"state": "ABSENT"},
                "gateway": {"state": "ABSENT"},
                "podman_up": False,
                "hermes_up": False,
            },
        }
        decision, to_start, errors = se.plan_startup_actions(readiness)
        self.assertEqual(decision, "START_NEEDED")
        self.assertEqual(to_start, ["podman", "inference", "relay", "gateway", "hermes"])
        self.assertEqual(errors, [])

    def test_non_loopback_listener_triggers_conflict(self) -> None:
        """A service listening on 0.0.0.0 triggers CONFLICT."""
        res = se.inspect_existing_service(
            18001, "llama-server", GOOD_SHA,
            listeners_fn=lambda _: [{"pid": 123, "address": "*:18001"}],
            proc_fn=lambda _: {},
        )
        self.assertEqual(res["state"], "CONFLICT")
        self.assertEqual(res["reason"], "non_loopback_listener")

    def test_startup_report_writes_json_and_markdown(self) -> None:
        """Startup report creates a timestamped directory with JSON and Markdown artifacts."""
        with tempfile.TemporaryDirectory() as tmp:
            readiness = {"services": {"podman_up": True}, "rows": [("Architecture profile", "READY", "mac-apple-silicon-dev")]}
            rdir = se.write_startup_report(Path(tmp), "mac-apple-silicon-dev", readiness, "READY", [], [])
            data = json.loads((rdir / "startup-report.json").read_text())
            self.assertEqual(data["profile"], "mac-apple-silicon-dev")
            self.assertTrue((rdir / "startup-report.md").is_file())

    def test_request_id_sanitizes_untrusted_headers(self) -> None:
        """model_relay.request_id preserves safe caller IDs and replaces unsafe headers."""
        import email.message
        import model_relay as mr
        good = email.message.Message()
        good["X-Request-Id"] = "owner-req_01"
        bad = email.message.Message()
        bad["X-Request-Id"] = "bad\ninjected value"
        self.assertEqual(mr.request_id(good), "owner-req_01")
        self.assertRegex(mr.request_id(bad), r"^[0-9a-f]{12}$")


if __name__ == "__main__":
    unittest.main()
