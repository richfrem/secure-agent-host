#!/usr/bin/env python3
"""Deterministic fail-closed unit tests for scripts/verify_inference_runtime.py.

Purpose:
    Uses synthetic fixtures ONLY to prove the runtime verifier itself fails closed under
    misleading conditions: absent backend, wrong backend (Ollama), Python mock server,
    renamed executable, modified binary fingerprint, genuine binary beside a fake listener,
    relay targeting wrong port, stale evidence, mid-run process replacement, and missing
    evidence. Never counts as live architecture or security acceptance evidence (MOCK_ONLY).

Usage Examples:
    python3 tests/test_verify_inference_runtime.py

Key Input Dependencies:
    - scripts/verify_inference_runtime.py
    - scripts/preflight_check.py and architecture/baseline.json
    - Python standard library only

Key Functions:
    VerifierFailClosedTests.setUp() - Create a temporary synthetic model file and baseline.
    VerifierFailClosedTests.good_proc() - Return synthetic OS process metadata for a valid llama-server or relay PID.
    VerifierFailClosedTests.good_listeners() - Return synthetic loopback listener records for ports 18001 and 18085.
    VerifierFailClosedTests.override_proc() - Return a proc lookup function overriding fields for one PID.
    VerifierFailClosedTests.test_valid_attested_runtime_passes() - Genuine matching runtime passes.
    VerifierFailClosedTests.test_expected_backend_absent_blocks() - Missing listener returns BLOCKED.
    VerifierFailClosedTests.test_wrong_backend_ollama_fails_as_unauthorized() - Ollama fails closed.
    VerifierFailClosedTests.test_mock_python_server_fails() - Python mock server fails closed.
    VerifierFailClosedTests.test_renamed_executable_impersonating_llama_fails() - Renamed binary fails.
    VerifierFailClosedTests.test_modified_executable_fingerprint_fails() - Wrong SHA-256 fails.
    VerifierFailClosedTests.test_genuine_binary_alongside_fake_listener_fails() - Fake port owner fails.
    VerifierFailClosedTests.test_relay_connecting_to_wrong_endpoint_fails() - Relay mismatch fails.
    VerifierFailClosedTests.test_stale_or_replayed_evidence_fails() - Expired timestamp fails.
    VerifierFailClosedTests.test_unexpected_process_replacement_fails() - Mid-run PID swap fails.
    VerifierFailClosedTests.test_missing_required_evidence_fails() - Missing hash or model fails.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import preflight_check as pc  # noqa: E402
import verify_inference_runtime as vir  # noqa: E402

GOOD_SHA = "7753b80cb1d28880069e09c339eff2cc03e9329fb00c305c97e7d417dd56bedf"
BAD_SHA = "0" * 64


# Exercises all required fail-closed scenarios using synthetic process/socket fixtures.
class VerifierFailClosedTests(unittest.TestCase):
    """Fail-closed regression tests for scripts/verify_inference_runtime.py (MOCK_ONLY)."""

    def setUp(self) -> None:
        """Create a temporary synthetic model file and load architecture/baseline.json."""
        self.baseline = pc.load_baseline()
        tmp = tempfile.TemporaryDirectory(prefix="vir-test-")
        self.addCleanup(tmp.cleanup)
        self.model = Path(tmp.name) / "Qwen3-0.6B-Q8_0.gguf"
        self.model.write_bytes(b"synthetic-gguf-fixture")
        self.model_resolved = str(self.model.resolve())

    # Provides synthetic process metadata for testing verifier checks without real daemons.
    def good_proc(self, pid: int) -> dict:
        """Return synthetic OS process metadata for a valid llama-server or relay PID.

        Args:
            pid: Synthetic process ID.

        Returns:
            Process metadata dictionary.
        """
        if pid == 1001:
            return {
                "pid": 1001, "ppid": 1, "uid": 501, "gid": 20, "user": "owner",
                "lstart": "Sun Dec 27 12:00:00 2026",
                "exe_path": "/opt/homebrew/Cellar/llama.cpp/1.2.0/bin/llama-server",
                "exe_sha256": GOOD_SHA, "version": "version: 1.2.0 (build 13368, commit 7b923e60a)",
                "args": f"/opt/homebrew/bin/llama-server -m {self.model_resolved} --host 127.0.0.1 --port 18001 --offline",
            }
        return {
            "pid": 2002, "ppid": 1, "uid": 501, "gid": 20, "user": "owner",
            "lstart": "Sun Dec 27 12:00:01 2026", "exe_path": "/usr/bin/python3",
            "exe_sha256": BAD_SHA, "version": "Python 3.13",
            "args": "python3 -I scripts/model_relay.py --port 18085 --provider http://127.0.0.1:18001",
        }

    def good_listeners(self, port: int) -> list[dict]:
        """Return synthetic loopback listener records for ports 18001 and 18085.

        Args:
            port: Local TCP port.

        Returns:
            List of listener records.
        """
        if port == 18001:
            return [{"pid": 1001, "command": "llama-ser", "user": "owner", "address": "127.0.0.1:18001"}]
        if port == 18085:
            return [{"pid": 2002, "command": "Python", "user": "owner", "address": "127.0.0.1:18085"}]
        return []

    def override_proc(self, target_pid: int, patch: dict) -> object:
        """Return a proc lookup callable overriding fields for one PID.

        Args:
            target_pid: PID to override.
            patch: Dictionary of fields to merge.

        Returns:
            Callable accepting a PID and returning a process dict.
        """
        return lambda pid: ({**self.good_proc(pid), **patch} if pid == target_pid else self.good_proc(pid))

    def test_valid_attested_runtime_passes(self) -> None:
        """Genuine matching llama-server, model, and relay pass attestation."""
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model, relay_port=18085,
            listeners_fn=self.good_listeners, proc_fn=self.good_proc, open_files_fn=lambda _: {self.model_resolved},
        )
        self.assertEqual(ev["status"], "PASS")
        self.assertEqual(ev["classification"], "VERIFIED_REAL")
        self.assertTrue(ev["process_stable_pre_post"])

    def test_expected_backend_absent_blocks(self) -> None:
        """No listener on model port returns BLOCKED."""
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model,
            listeners_fn=lambda _: [], proc_fn=self.good_proc, open_files_fn=lambda _: set(),
        )
        self.assertEqual(ev["status"], "BLOCKED")
        self.assertEqual(ev["classification"], "BLOCKED")

    # Proves unauthorized forbidden backends (Ollama) are classified UNAUTHORIZED_SUBSTITUTE.
    def test_wrong_backend_ollama_fails_as_unauthorized(self) -> None:
        """Running Ollama on the model port fails with UNAUTHORIZED_SUBSTITUTE."""
        proc_fn = self.override_proc(1001, {
            "exe_path": "/Applications/Ollama.app/Contents/Resources/ollama",
            "version": "ollama version is 0.40.26", "exe_sha256": BAD_SHA,
        })
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model,
            listeners_fn=self.good_listeners, proc_fn=proc_fn, open_files_fn=lambda _: {self.model_resolved},
        )
        self.assertEqual(ev["status"], "FAIL")
        self.assertEqual(ev["classification"], "UNAUTHORIZED_SUBSTITUTE")

    def test_mock_python_server_fails(self) -> None:
        """A Python mock HTTP server listening on the model port fails closed."""
        proc_fn = self.override_proc(1001, {"exe_path": "/usr/bin/python3", "version": "Python 3.13", "exe_sha256": BAD_SHA})
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model,
            listeners_fn=self.good_listeners, proc_fn=proc_fn, open_files_fn=lambda _: {self.model_resolved},
        )
        self.assertEqual(ev["status"], "FAIL")
        self.assertTrue(any("backend_mismatch" in f for f in ev["failures"]))

    def test_renamed_executable_impersonating_llama_fails(self) -> None:
        """An executable renamed to /tmp/llama-server with wrong version/hash fails closed."""
        proc_fn = self.override_proc(1001, {"exe_path": "/tmp/fake/llama-server", "version": "fake-mock 0.1", "exe_sha256": BAD_SHA})
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model,
            listeners_fn=self.good_listeners, proc_fn=proc_fn, open_files_fn=lambda _: {self.model_resolved},
        )
        self.assertEqual(ev["status"], "FAIL")
        self.assertTrue(any("fingerprint_mismatch" in f for f in ev["failures"]))

    def test_modified_executable_fingerprint_fails(self) -> None:
        """Modified binary with mismatched SHA-256 fails even if path and version match."""
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model,
            listeners_fn=self.good_listeners, proc_fn=self.override_proc(1001, {"exe_sha256": BAD_SHA}),
            open_files_fn=lambda _: {self.model_resolved},
        )
        self.assertEqual(ev["status"], "FAIL")
        self.assertIn("executable_sha256_fingerprint_mismatch", ev["failures"])

    # Proves a genuine llama-server elsewhere cannot mask a fake listener on the target port.
    def test_genuine_binary_alongside_fake_listener_fails(self) -> None:
        """Genuine llama-server PID running elsewhere while fake PID owns port 18001 fails closed."""
        listeners = lambda p: ([{"pid": 9999, "command": "python3", "user": "owner", "address": "127.0.0.1:18001"}] if p == 18001 else self.good_listeners(p))
        fake_p = {"pid": 9999, "ppid": 1, "uid": 501, "gid": 20, "user": "owner", "lstart": "Sun Dec 27 12:00:00 2026",
                  "exe_path": "/usr/bin/python3", "exe_sha256": BAD_SHA, "version": "Python 3.13", "args": "python3 fake.py"}
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model,
            listeners_fn=listeners, proc_fn=lambda pid: fake_p if pid == 9999 else self.good_proc(pid),
            open_files_fn=lambda _: set(),
        )
        self.assertEqual(ev["status"], "FAIL")
        self.assertEqual(ev["observed_backend"], "unknown")

    def test_relay_connecting_to_wrong_endpoint_fails(self) -> None:
        """Model relay configured to forward to a different port fails closed."""
        proc_fn = self.override_proc(2002, {"args": "python3 -I scripts/model_relay.py --port 18085 --provider http://127.0.0.1:11435"})
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model, relay_port=18085,
            listeners_fn=self.good_listeners, proc_fn=proc_fn, open_files_fn=lambda _: {self.model_resolved},
        )
        self.assertEqual(ev["status"], "FAIL")
        self.assertTrue(any("relay_provider_mismatch" in f for f in ev["failures"]))

    def test_stale_or_replayed_evidence_fails(self) -> None:
        """Evidence timestamp older than max_age_seconds fails closed."""
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model, max_age_seconds=60,
            listeners_fn=self.good_listeners, proc_fn=self.good_proc, open_files_fn=lambda _: {self.model_resolved},
            evidence_timestamp="2026-12-25T10:00:00Z",
        )
        self.assertEqual(ev["status"], "FAIL")
        self.assertTrue(any("stale_evidence" in f for f in ev["failures"]))

    # Proves mid-attestation PID replacement is caught by pre/post identity verification.
    def test_unexpected_process_replacement_fails(self) -> None:
        """PID replacement between pre-check and post-check fails closed."""
        calls = {"n": 0}
        listeners = lambda p: (
            [{"pid": (1001 if (calls.__setitem__("n", calls["n"] + 1) or calls["n"] == 1) else 3003),
              "command": "llama-ser", "user": "owner", "address": "127.0.0.1:18001"}]
            if p == 18001 else self.good_listeners(p)
        )
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, GOOD_SHA, self.model,
            listeners_fn=listeners, proc_fn=self.good_proc, open_files_fn=lambda _: {self.model_resolved},
        )
        self.assertEqual(ev["status"], "FAIL")
        self.assertIn("process_replaced_during_attestation", ev["failures"])
        self.assertFalse(ev["process_stable_pre_post"])

    def test_missing_required_evidence_fails(self) -> None:
        """Missing expected SHA-256 fingerprint or missing model file fails closed."""
        ev = vir.attest_runtime(
            self.baseline, "mac-apple-silicon-dev", 18001, "", Path("/nonexistent/model.gguf"),
            listeners_fn=self.good_listeners, proc_fn=self.good_proc, open_files_fn=lambda _: set(),
        )
        self.assertEqual(ev["status"], "FAIL")
        self.assertIn("missing_or_invalid_expected_sha256_fingerprint", ev["failures"])
        self.assertTrue(any("model_file_missing" in f for f in ev["failures"]))


if __name__ == "__main__":
    unittest.main()
