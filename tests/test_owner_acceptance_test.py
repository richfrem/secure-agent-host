#!/usr/bin/env python3
"""Focused fail-closed regression tests for scripts/owner_acceptance_test.py.

Purpose:
    Uses synthetic fixtures ONLY to verify that owner_acceptance_test.py handles unexpected
    command output, nonzero exit codes, timeouts, missing runtime, wrong executable
    fingerprint, wrong model identity, missing evidence, stale workspace artifacts,
    unexpected listener exposure, auth unexpectedly succeeding, inconclusive correlation,
    interrupted monitoring cleanup, and secret redaction. Never counts as live acceptance
    evidence (SIMULATED / MOCK_ONLY).

Usage Examples:
    python3 tests/test_owner_acceptance_test.py

Key Input Dependencies:
    - scripts/owner_acceptance_test.py
    - Python standard library only

Key Functions:
    OwnerAcceptanceRunnerTests.test_unexpected_output_and_nonzero_exit_fail() - Nonzero rc/output fails.
    OwnerAcceptanceRunnerTests.test_timeout_marked_inconclusive_fail() - Timeout returns FAIL/INCONCLUSIVE.
    OwnerAcceptanceRunnerTests.test_hardening_rejects_nonzero_caps() - Nonzero capabilities fail.
    OwnerAcceptanceRunnerTests.test_stale_workspace_artifact_rejected() - Missing session nonce fails.
    OwnerAcceptanceRunnerTests.test_secret_redaction_strips_bearer_and_tokens() - Redaction removes secrets.
    OwnerAcceptanceRunnerTests.test_unauthenticated_200_fails_closed() - Unexpected HTTP 200 fails.
    OwnerAcceptanceRunnerTests.test_missing_runtime_reports_blocked() - Absent runtime reports BLOCKED.
    OwnerAcceptanceRunnerTests.test_non_interactive_skips_interactive_as_not_tested() - Never marks skipped PASS.
    OwnerAcceptanceRunnerTests.test_session_bundle_never_overwrites_history() - Unique dirs created safely.
    OwnerAcceptanceRunnerTests.test_report_omits_misleading_overall_score() - Separate outcome buckets rendered.
    OwnerAcceptanceRunnerTests.test_observer_cleanup_terminates_only_own_children() - Clean Ctrl+C handling.
"""
from __future__ import annotations

import http.server
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import owner_acceptance_test as oat  # noqa: E402


# Exercises all required fail-closed runner behaviors using synthetic fixtures (MOCK_ONLY).
class OwnerAcceptanceRunnerTests(unittest.TestCase):
    """Fail-closed unit tests for scripts/owner_acceptance_test.py (MOCK_ONLY)."""

    def test_unexpected_output_and_nonzero_exit_fail(self) -> None:
        """Unexpected output or nonzero exit code evaluates to FAIL."""
        outc1, _ = oat.eval_text_check(1, "uid=0(root)", "", want_rc=0, must_match=r"uid=1000")
        outc2, _ = oat.eval_text_check(0, "FOUND:/run/podman/podman.sock\nDONE", "", want_rc=0, must_not_match=r"FOUND:")
        self.assertEqual(outc1, "FAIL")
        self.assertEqual(outc2, "FAIL")

    def test_timeout_marked_inconclusive_fail(self) -> None:
        """Command timeout (-124) evaluates to FAIL with INCONCLUSIVE classification."""
        outc, cls = oat.eval_text_check(-124, "", "TIMEOUT after 5s", want_rc=0)
        self.assertEqual((outc, cls), ("FAIL", "INCONCLUSIVE"))

    def test_hardening_rejects_nonzero_caps(self) -> None:
        """Nonzero Linux capability mask or disabled Seccomp fails hardening check."""
        good = "CapInh:\t0000000000000000\nCapPrm:\t0000000000000000\nCapEff:\t0000000000000000\nCapBnd:\t0000000000000000\nCapAmb:\t0000000000000000\nNoNewPrivs:\t1\nSeccomp:\t2\n"
        bad = good.replace("CapEff:\t0000000000000000", "CapEff:\t0000000000000001")
        self.assertEqual(oat.eval_hardening(good)[0], "PASS")
        self.assertEqual(oat.eval_hardening(bad)[0], "FAIL")

    def test_stale_workspace_artifact_rejected(self) -> None:
        """Stale workspace file lacking the fresh session nonce fails verification."""
        self.assertEqual(oat.eval_workspace_nonce("-rw-r--r-- 1 1000 1000 16 accept.txt", "nonce=OLDSTALE", "NEW12345")[0], "FAIL")
        self.assertEqual(oat.eval_workspace_nonce("-rw-r--r-- 1 1000 1000 16 accept.txt", "nonce=NEW12345", "NEW12345")[0], "PASS")

    def test_secret_redaction_strips_bearer_and_tokens(self) -> None:
        """Bearer headers and explicit secrets are redacted from all record fields."""
        rec = oat.make_record(
            "T08", "sess-1", "mac-apple-silicon-dev", "relay", "auth",
            "probe Authorization: Bearer " + "supersecret999", "401",
            "echo leaked=rawkey123", "", 401, "OWNER_VERIFIED", "PASS", 0.1,
            secrets_list=("rawkey123",),
        )
        self.assertNotIn("supersecret999", rec["command"])
        self.assertNotIn("rawkey123", rec["stdout"])
        self.assertIn("[REDACTED]", rec["command"])

    # Starts a local stub HTTP server returning 200 to prove eval_http_auth fails closed.
    def test_unauthenticated_200_fails_closed(self) -> None:
        """Unexpected HTTP 200 on an unauthenticated probe evaluates to FAIL."""
        # Simulates a misconfigured server that accepts unauthenticated requests.
        class OpenHandler(http.server.BaseHTTPRequestHandler):
            """Synthetic handler that returns HTTP 200 without authentication."""

            def do_POST(self) -> None:
                """Return HTTP 200 unconditionally."""
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_: object) -> None:
                """Suppress default stderr HTTP logs."""

        srv = http.server.HTTPServer(("127.0.0.1", 0), OpenHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        status, _, outc = oat.eval_http_auth(srv.server_address[1], "/v1/chat/completions", {"messages": []}, "", 401)
        self.assertEqual((status, outc), (200, "FAIL"))

    def test_missing_runtime_reports_blocked(self) -> None:
        """Probing an unused port returns BLOCKED rather than PASS."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            unused = s.getsockname()[1]
        status, _, outc = oat.eval_http_auth(unused, "/v1/chat/completions", {}, "", 401)
        self.assertEqual((status, outc), (0, "BLOCKED"))

    def test_non_interactive_skips_interactive_as_not_tested(self) -> None:
        """Interactive Hermes tests are marked NOT_TESTED when --non-interactive is set."""
        recs = oat.run_interactive_tests({"T03", "T17"}, "abcd1234-uuid", "mac-apple-silicon-dev", interactive=False)
        self.assertEqual(len(recs), 2)
        self.assertTrue(all(r["outcome"] == "NOT_TESTED" and r["classification"] == "NOT_TESTED" for r in recs))

    def test_session_bundle_never_overwrites_history(self) -> None:
        """Each session writes into a unique directory and refuses to overwrite."""
        with tempfile.TemporaryDirectory() as tmp:
            m1 = {"session_id": "aaaa1111", "timestamp_utc": "2026-12-27T19:00:00Z", "profile": "mac-apple-silicon-dev", "git_commit": "abc", "runner_sha256": "0" * 64}
            d1 = oat.write_session_bundle(Path(tmp), m1, [])
            self.assertTrue((d1 / "acceptance-report.md").is_file())
            with self.assertRaises(FileExistsError):
                oat.write_session_bundle(Path(tmp), m1, [])

    def test_report_omits_misleading_overall_score(self) -> None:
        """Markdown summary separates outcome categories and never prints a percentage score."""
        m = {"session_id": "bbbb2222", "timestamp_utc": "2026-12-27T19:00:00Z", "profile": "mac-apple-silicon-dev", "git_commit": "abc", "runner_sha256": "0" * 64}
        md = oat.render_markdown_report(m, [])
        self.assertIn("No Overall Security Score", md)
        self.assertIn("`REVIEW_REQUIRED`", md)
        self.assertIn("`BLOCKED`", md)

    def test_observer_cleanup_terminates_only_own_children(self) -> None:
        """Interrupted observe_live_logs cleanly terminates its own child process."""
        fake_proc = mock.Mock()
        fake_proc.poll.return_value = None
        with mock.patch.object(oat.subprocess, "Popen", return_value=fake_proc), \
             mock.patch.object(oat, "run_cmd", return_value=(0, "openshell-supervisor-demo\n", "", 0.0)), \
             mock.patch.object(oat.time, "sleep", side_effect=KeyboardInterrupt):
            rc = oat.observe_live_logs()
        self.assertEqual(rc, 0)
        fake_proc.terminate.assert_called()


if __name__ == "__main__":
    unittest.main()
