#!/usr/bin/env python3
"""Regression tests for OpenShell <= 0.1.12 MCP and GraphQL L7 bypass advisories.

Purpose:
    Tests our independent request checker against the attack shapes documented in
    GHSA-g344-x5pr-jph6 (case-variant JSON keys) and GHSA-3wpq-8cfx-pc7f (query-string
    mutation bypasses on POST requests), plus duplicate keys and alternate content types.

Usage Examples:
    python3 tests/test_advisory_regressions.py
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/request_checker.py
    - Python standard library only: json, pathlib, sys, unittest

Key Functions:
    AdvisoryRegressions.test_case_variant_json_keys_refused() - GHSA-g344-x5pr-jph6 coverage.
    AdvisoryRegressions.test_query_string_bypass_refused() - GHSA-3wpq-8cfx-pc7f coverage.
    AdvisoryRegressions.test_duplicate_and_non_json_requests_refused() - Ambiguous framing coverage.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import request_checker as checker  # noqa: E402


# Verifies our independent request checker blocks the <= 0.1.12 L7 bypass shapes.
class AdvisoryRegressions(unittest.TestCase):
    """Ensure the request checker refuses known L7 policy-bypass request shapes."""

    def test_case_variant_json_keys_refused(self) -> None:
        """GHSA-g344-x5pr-jph6: case-variant MCP/GraphQL/model keys must be rejected."""
        base = {"model": "tiny", "messages": [{"role": "user", "content": "hi"}]}
        for extra_key in ("Method", "METHOD", "mcp_servers", "MCP_SERVERS", "Query", "TOOLS"):
            payload = dict(base)
            payload[extra_key] = "injected"
            with self.subTest(key=extra_key):
                ok, reason = checker.check("POST", checker.PATH, "application/json", json.dumps(payload).encode())
                self.assertFalse(ok)
                self.assertIsInstance(reason, str)

    # Query strings and alternate paths must never reach the model server or bypass path matching.
    def test_query_string_bypass_refused(self) -> None:
        """GHSA-3wpq-8cfx-pc7f: POST requests with query-string operations must be rejected."""
        body = json.dumps({"model": "tiny", "messages": [{"role": "user", "content": "hi"}]}).encode()
        for bad_path in (
            f"{checker.PATH}?query=mutation{{deleteAll}}",
            f"{checker.PATH}?operationName=evil",
            "/graphql?query=mutation{x}",
            "/mcp",
        ):
            with self.subTest(path=bad_path):
                ok, reason = checker.check("POST", bad_path, "application/json", body)
                self.assertFalse(ok)
                self.assertEqual(reason, "wrong_address")

    def test_duplicate_and_non_json_requests_refused(self) -> None:
        """Duplicate keys and non-JSON content types must fail closed."""
        dup = b'{"model":"tiny","model":"other","messages":[{"role":"user","content":"hi"}]}'
        ok, _ = checker.check("POST", checker.PATH, "application/json", dup)
        self.assertFalse(ok)
        valid = json.dumps({"model": "tiny", "messages": [{"role": "user", "content": "hi"}]}).encode()
        for bad_ct in ("text/plain", "application/x-www-form-urlencoded", "application/json; charset=latin-1"):
            with self.subTest(content_type=bad_ct):
                ok, reason = checker.check("POST", checker.PATH, bad_ct, valid)
                self.assertFalse(ok)
                self.assertEqual(reason, "wrong_content_type")


if __name__ == "__main__":
    unittest.main()
