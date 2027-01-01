"""Verify the read-only loopback Digital Brain Research web server.

Purpose:
    Test loopback enforcement, Research-only isolation, read-only SQLite access, security headers,
    HTTP method restrictions, and all JSON/HTML endpoints in an isolated temporary directory.

Usage Examples:
    python3 -m unittest discover -s plugins/hermes-assistant/.apm/skills/managing-hermes-knowledge/tests -v

Key Input Dependencies:
    Python standard library (http.client, json, sys, tempfile, threading, unittest, urllib.request)
    and sibling modules brain.py and brain_web.py.

Key Functions:
    BrainWebTest.setUp() - Create disposable Personal and Research stores and start an ephemeral server.
    BrainWebTest._stop_server() - Shut down the ephemeral HTTP server cleanly.
    BrainWebTest._request() - Send one HTTP request to the test server and return status, headers, and body.
    BrainWebTest.test_refuses_non_loopback_bind() - Reject 0.0.0.0 and non-loopback hosts with ValueError.
    BrainWebTest.test_healthz_and_security_headers() - Verify /healthz JSON and strict security headers.
    BrainWebTest.test_live_html_page_isolation_and_csp() - Verify / renders Research only with CSP and headers.
    BrainWebTest.test_search_api_excludes_personal_and_rejected() - Verify /api/search results and isolation.
    BrainWebTest.test_empty_semantic_search_reports_word_matches() - Verify the word matches reported on an empty semantic search, and partial labels.
    BrainWebTest.test_search_api_modes_and_invalid_mode() - Verify keyword, phrase, semantic, hybrid, and 400 on invalid mode.
    BrainWebTest.test_item_api_and_not_found() - Verify /api/item/<id> 200 and 404 for unknown/rejected/personal.
    BrainWebTest.test_mutating_methods_return_405() - Verify POST/PUT/DELETE/PATCH return 405 Method Not Allowed.
    BrainWebTest.test_database_opened_strictly_read_only() - Verify SQLite file is never modified by requests.
"""
from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import brain
import brain_web


# Isolated HTTP tests against a live ephemeral loopback server.
class BrainWebTest(unittest.TestCase):
    """Exercise brain_web.py security invariants and endpoints."""

    # Populate isolated Personal and Research databases and launch an ephemeral loopback server.
    def setUp(self) -> None:
        """Create temporary partitions and start the test HTTP server."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        personal = brain.open_db(self.root, "personal")
        research = brain.open_db(self.root, "research")
        self.personal_id = brain.capture(personal, "Personal secret note")
        self.research_id = brain.capture(research, "Solar microgrid battery study", "energy")
        self.rejected_id = brain.capture(research, "Rejected noisy draft")
        brain.review(research, self.rejected_id, False)
        personal.close()
        research.close()

        self.server = brain_web.create_server(self.root, host="127.0.0.1", port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        """Shut down the ephemeral HTTP server cleanly."""
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _request(self, method: str, path: str) -> tuple[int, http.client.HTTPMessage, bytes]:
        """Issue one HTTP request against the ephemeral test server.

        Args:
            method: HTTP method name.
            path: Request path and optional query string.

        Returns:
            Tuple of (status_code, headers, body_bytes).
        """
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path)
            resp = conn.getresponse()
            return resp.status, resp.headers, resp.read()
        finally:
            conn.close()

    def test_refuses_non_loopback_bind(self) -> None:
        """Refuse binding to 0.0.0.0 or any non-loopback address."""
        for bad_host in ("0.0.0.0", "198.51.100.10", "localhost"):
            with self.assertRaises(ValueError):
                brain_web.create_server(self.root, host=bad_host, port=0)

    def test_healthz_and_security_headers(self) -> None:
        """Return 200 JSON on /healthz with all mandatory security headers."""
        status, headers, body = self._request("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True, "partition": "research"})
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(headers.get("Cache-Control"), "no-store")

    def test_live_html_page_isolation_and_csp(self) -> None:
        """Serve live Research HTML on / with CSP hash and zero Personal leakage."""
        status, headers, body = self._request("GET", "/")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertIn("Solar microgrid battery study", html)
        self.assertNotIn("Personal secret note", html)
        self.assertNotIn("Rejected noisy draft", html)
        self.assertRegex(html, r"script-src 'sha256-[A-Za-z0-9+/=]+'")

    # Verify lexical search returns Research matches while excluding Personal and rejected items.
    def test_search_api_excludes_personal_and_rejected(self) -> None:
        """Return matching Research records and exclude Personal or rejected records."""
        status, _, body = self._request("GET", "/api/search?q=microgrid&limit=10")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["query"], "microgrid")
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["id"], self.research_id)

        _, _, personal_body = self._request("GET", "/api/search?q=Personal")
        self.assertEqual(json.loads(personal_body)["count"], 0)
        _, _, rejected_body = self._request("GET", "/api/search?q=Rejected")
        self.assertEqual(json.loads(rejected_body)["count"], 0)

    # An empty meaning search must say when a plain word search would have found something.
    def test_empty_semantic_search_reports_word_matches(self) -> None:
        """Report full and partial word matches when semantic search is empty, and label hybrid partial matches."""
        data = json.loads(self._request("GET", "/api/search?q=microgrid&mode=semantic")[2])
        self.assertEqual((data["count"], data["word_matches"], data["word_matches_partial"]), (0, 1, False))
        data = json.loads(self._request("GET", "/api/search?q=walrus&mode=semantic")[2])
        self.assertEqual((data["count"], data["word_matches"], data["word_matches_partial"]), (0, 0, False))
        data = json.loads(self._request("GET", "/api/search?q=microgrid%20walrus&mode=semantic")[2])
        self.assertEqual((data["count"], data["word_matches"], data["word_matches_partial"]), (0, 1, True))
        data = json.loads(self._request("GET", "/api/search?q=microgrid%20walrus&mode=hybrid")[2])
        self.assertEqual([(hit["id"], hit["match_type"], hit["matched_words"]) for hit in data["results"]],
                         [(self.research_id, "partial", ["microgrid"])])

    # Verify explicit mode query parameter handling and 400 refusal on invalid mode.
    def test_search_api_modes_and_invalid_mode(self) -> None:
        """Accept keyword, phrase, semantic, and hybrid modes on /api/search and return 400 for invalid mode."""
        for mode in ("keyword", "phrase", "semantic", "hybrid"):
            status, _, body = self._request("GET", f"/api/search?q=microgrid&mode={mode}")
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data["mode"], mode)
            if mode in ("keyword", "phrase", "hybrid"):
                self.assertEqual(data["count"], 1)
                self.assertEqual(data["results"][0]["id"], self.research_id)

        bad_status, _, bad_body = self._request("GET", "/api/search?q=microgrid&mode=bogus")
        self.assertEqual(bad_status, 400)
        self.assertEqual(json.loads(bad_body), {"error": "invalid mode"})

    def test_item_api_and_not_found(self) -> None:
        """Return 200 for valid Research ID and 404 for unknown, rejected, or Personal IDs."""
        status, _, body = self._request("GET", f"/api/item/{self.research_id}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["id"], self.research_id)

        for missing_id in ("does-not-exist", self.rejected_id, self.personal_id):
            miss_status, _, _ = self._request("GET", f"/api/item/{missing_id}")
            self.assertEqual(miss_status, 404)

    def test_mutating_methods_return_405(self) -> None:
        """Reject POST, PUT, DELETE, and PATCH with 405 Method Not Allowed."""
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            status, headers, _ = self._request(method, "/api/search")
            self.assertEqual(status, 405)
            self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")

    def test_database_opened_strictly_read_only(self) -> None:
        """Verify GET requests never modify research/brain.sqlite bytes or mtime."""
        db_path = self.root / "research" / "brain.sqlite"
        before_bytes = db_path.read_bytes()
        before_mtime = db_path.stat().st_mtime_ns
        for path in ("/", "/healthz", "/api/search?q=microgrid", f"/api/item/{self.research_id}"):
            status, _, _ = self._request("GET", path)
            self.assertEqual(status, 200)
        self.assertEqual(db_path.read_bytes(), before_bytes)
        self.assertEqual(db_path.stat().st_mtime_ns, before_mtime)


if __name__ == "__main__":
    unittest.main()
