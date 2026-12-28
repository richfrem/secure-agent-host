#!/usr/bin/env python3
"""Unit tests for scripts/guard_parts.py. MOCK_ONLY: no Guard is started and Entra isn't contacted.

Purpose:
    Checks the pinned program's fingerprint check, the Entra settings and the generated keys. The practice skill's
    check_guard.py runs the same module with the real Nginx and oauth2-proxy.

Usage Examples:
    python3 tests/test_guard_parts.py

Key Input Dependencies:
    - scripts/guard_parts.py, and /usr/bin/openssl
    - Python standard library only

Key Functions:
    Parts.setUp() - Make a temporary folder.
    Parts.test_a_changed_archive_is_refused() - Accept only the pinned fingerprint.
    Parts.test_entra_settings() - Allow only the owner's role, with the owner's own IDs.
    Parts.test_keys_and_certificate() - Make a certificate for the site.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import guard_parts  # noqa: E402


# The live behaviour is tested in the practice skill, with the real programs.
class Parts(unittest.TestCase):
    """The Guard's fixed pieces."""

    def setUp(self) -> None:
        """Make a temporary folder."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_a_changed_archive_is_refused(self) -> None:
        """Accept only the pinned fingerprint."""
        archive = self.folder / "proxy.tar.gz"
        with mock.patch.object(guard_parts, "ARCHIVE", archive):
            self.assertFalse(guard_parts.verified())
            archive.write_bytes(b"something else")
            self.assertFalse(guard_parts.verified())

    def test_entra_settings(self) -> None:
        """Allow only the owner's role, with the owner's own IDs."""
        given = guard_parts.settings(Path("/x"), 4180, {"client": "CLIENT", "tenant": "TENANT"})
        for needed in ("--client-id=CLIENT", "--oidc-issuer-url=https://login.microsoftonline.com/TENANT/v2.0", "--allowed-group=Agent.Owner",
                       "--oidc-email-claim=oid", "--insecure-oidc-skip-nonce=false", "--redirect-url=https://localhost:9443/oauth2/callback"):
            self.assertIn(needed, given)
        self.assertEqual(len([line for line in given if line.startswith("--client-id=")]), 1)

    def test_keys_and_certificate(self) -> None:
        """Make a certificate for the site."""
        self.assertTrue(guard_parts.make_keys(self.folder, "guard.example"))
        shown = guard_parts.openssl("x509", "-in", str(self.folder / "tls.crt"), "-noout", "-text").decode()
        self.assertIn("DNS:guard.example", shown)


if __name__ == "__main__":
    unittest.main()
