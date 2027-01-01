"""Check how the real Entra test judges a sign-in, stores the secret and starts the Guard. Contacts nothing.

Purpose:
    Unit tests for the Entra Guard test (scripts/check_guard_entra.py). They check how outcomes are judged, how
    the secret file is stored, the settings it builds, and that its setup guide matches the script's address.
    Nothing is started and no Microsoft page is contacted.

Usage Examples:
    cd plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes
    python3 -m unittest discover -s tests -p test_check_guard_entra.py

Key Input Dependencies:
    - scripts/check_guard_entra.py, loaded by file path. It imports scripts/check_guard.py and scripts/check_signin.py.
    - references/entra-guard-setup.md in this skill folder, read by the guide test.
    - Standard library only. Nothing is started and nothing outside this Mac is contacted.

Key Functions:
    GuardWithEntra.setUp() - Load the Entra test script before each test.
    GuardWithEntra.test_log_and_gateway_decide() - Proves that each log line and gateway hit count gives the expected outcome, and that an empty log decides nothing.
    GuardWithEntra.test_only_the_guards_own_refusal_passes() - Proves that only the Guard's own refusal, with no hits at the gateway, makes the refused check pass.
    GuardWithEntra.test_owner_needs_mfa_and_others_kept_out() - Proves that the owner's check passes only when other browsers are kept out and the owner says yes to the second proof.
    GuardWithEntra.test_one_directory_and_the_secret_stays_in_its_file() - Proves that the settings use the one tenant and keep the client secret out of the command line.
    GuardWithEntra.test_secret_file_is_private() - Proves that saving the secret replaces an old file and leaves it readable only by its owner.
    GuardWithEntra.test_guide_and_script_use_the_same_address() - Proves that the setup guide gives the same return address as the script and has six steps.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).parents[1]
IDS = {"client": "11111111-1111-1111-1111-111111111111", "tenant": "22222222-2222-2222-2222-222222222222"}


# Each test loads a fresh copy of the Entra script, so a patched attribute can't leak into the next test.
class GuardWithEntra(unittest.TestCase):
    """Tests the Entra script's outcome judging, secret storage, settings and setup guide, without contacting anything."""

    def setUp(self) -> None:
        """Load the Entra test script before each test."""
        spec = importlib.util.spec_from_file_location("check_guard_entra", ROOT / "scripts/check_guard_entra.py")
        self.t = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.t)

    def test_log_and_gateway_decide(self) -> None:
        """Proves that each log line and gateway hit count gives the expected outcome, and that an empty log decides nothing."""
        for log, hits, outcome in (("", 0, None), ("", 1, "in"), ("[AuthFailure] Invalid authentication via OAuth2: unauthorized", 0, "no role"),
                                   ("Error redeeming code: AADSTS7000215: Invalid client secret", 0, "problem"),
                                   ("Invalid authentication via OAuth2: CSRF token mismatch, potential attack", 0, "problem")):
            with self.subTest(log=log):
                self.assertEqual((self.t.judge(log, hits) or [None])[0], outcome)

    def test_only_the_guards_own_refusal_passes(self) -> None:
        """Proves that only the Guard's own refusal, with no hits at the gateway, makes the refused check pass."""
        gateway = mock.Mock(hits=0)
        for outcome, code in (("no role", 0), ("in", 1), ("error page", 3), ("problem", 3), ("nobody", 3)):
            with self.subTest(outcome=outcome), mock.patch("builtins.input", return_value=""), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.t.check_refused(outcome, None, "", None, IDS, gateway), code)

    def test_owner_needs_mfa_and_others_kept_out(self) -> None:
        """Proves that the owner's check passes only when other browsers are kept out and the owner says yes to the second proof."""
        for others, status, mfa, code in ((True, 302, "y", 0), (True, 302, "n", 1), (False, 302, "y", 1), (True, 200, "y", 1)):
            browser = mock.Mock(return_value=mock.Mock(get=mock.Mock(return_value=(status, "", ""))))
            with self.subTest(others=others, status=status, mfa=mfa), mock.patch.object(self.t, "closed_to_others", return_value=others), \
                    mock.patch.object(self.t.guard, "Browser", browser), mock.patch("builtins.input", return_value=mfa), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.t.check_allowed("in", None, "", None, IDS, mock.Mock(hits=1)), code)

    def test_one_directory_and_the_secret_stays_in_its_file(self) -> None:
        """Proves that the settings use the one tenant and keep the client secret out of the command line."""
        given = self.t.settings(Path("/x"), 1, IDS)
        self.assertIn(f"--oidc-issuer-url=https://login.microsoftonline.com/{IDS['tenant']}/v2.0", given)
        self.assertIn("--allowed-group=Agent.Owner", given)
        self.assertFalse([x for x in given if x.startswith("--client-secret=")])

    def test_secret_file_is_private(self) -> None:
        """Proves that saving the secret replaces an old file and leaves it readable only by its owner."""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "new" / "secret"
            for text in ("one", "two"):
                self.t.save(path, text)
            self.assertEqual((path.read_text(), path.stat().st_mode & 0o777), ("two", 0o600))

    def test_guide_and_script_use_the_same_address(self) -> None:
        """Proves that the setup guide gives the same return address as the script and has six steps."""
        guide = self.t.STEPS.read_text()
        self.assertIn(f"Redirect URI: choose Web, and enter: {self.t.PAGE}oauth2/callback\n", guide)
        self.assertEqual(len(re.findall(r"^## Step \d+: .+?\n\n.+?(?=\n## )", guide, re.M | re.S)), 6)


if __name__ == "__main__":
    unittest.main()
