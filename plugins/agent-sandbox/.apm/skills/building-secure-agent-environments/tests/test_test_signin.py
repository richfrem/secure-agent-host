"""Test the sign-in checks with made-up tokens and a pretend Microsoft. Uses no network or browser.

Purpose:
    Checks the sign-in script's judge() rules, the whole sign-in flow with a stand-in browser and token
    service, and the outcome and exit code of each mode. It loads scripts/test_signin.py as a module.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 tests/test_test_signin.py
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/test_signin.py, the script under test (loaded by file path)
    - Python standard library only (unittest, unittest.mock, threading and others)

Key Functions:
    SigninTest.setUp() - Load the sign-in script as a module, so its functions can be called directly.
    SigninTest.claims() - Build a token that passes every check, with some fields changed.
    SigninTest.test_each_wrong_claim_is_refused() - Prove that each wrong field, role list or expiry is refused.
    SigninTest.whole_sign_in() - Run the real sign-in with a stand-in browser and token service.
    SigninTest.test_whole_sign_in() - Prove that a sign-in with the role is accepted from start to finish.
    SigninTest.test_administrator_without_the_role_is_refused() - Prove that a sign-in without the role is refused.
    SigninTest.test_a_forged_reply_is_ignored() - Prove that a reply with the wrong state is ignored.
    SigninTest.run_mode() - Run one mode with a made-up sign-in result and return its exit code and output.
    SigninTest.test_results() - Prove that each mode gives the right exit code and message for each outcome.
    SigninTest.test_setup_shows_every_step() - Prove that setup shows every step and saves the IDs it was given.
"""
from __future__ import annotations

import base64
import importlib.util
import io
import json
import re
import threading
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "scripts" / "test_signin.py"
IDS = {"client": "11111111-1111-1111-1111-111111111111", "tenant": "22222222-2222-2222-2222-222222222222"}
REAL_OPEN = urllib.request.urlopen


# setUp() loads the script again for every test, so one test can't leave changes behind for the next.
class SigninTest(unittest.TestCase):
    """Tests for the sign-in checks, run against a pretend Microsoft and browser."""

    def setUp(self) -> None:
        """Load the sign-in script as a module, so its functions can be called directly."""
        spec = importlib.util.spec_from_file_location("signin", SCRIPT)
        self.s = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.s)

    def claims(self, **changes: object) -> dict[str, Any]:
        """Build a token that passes every check, with some fields changed.

        Args:
            **changes: Fields to replace in the good token.

        Returns:
            The token's fields, as a dictionary.
        """
        return {"iss": f"{self.s.LOGIN}/{IDS['tenant']}/v2.0", "tid": IDS["tenant"], "aud": IDS["client"],
                "nonce": "n", "exp": 200, "roles": ["Agent.Owner"], **changes}

    def test_each_wrong_claim_is_refused(self) -> None:
        """Prove that each wrong field, role list or expiry is refused."""
        self.s.judge(self.claims(), IDS, "n", 100)
        for wrong in ({"iss": "x"}, {"tid": "x"}, {"aud": "x"}, {"nonce": "x"}, {"exp": 50}, {"exp": None},
                      {"roles": []}, {"roles": None}, {"roles": ["agent.owner"]}, {"roles": "Agent.Owner"}):
            with self.assertRaises(self.s.Refused, msg=str(wrong)):
                self.s.judge(self.claims(**wrong), IDS, "n", 100)

    # Runs the real sign_in() with its browser and token calls replaced by stand-ins.
    def whole_sign_in(self, roles: list[str] | None, first_state: str | None = None) -> dict[str, Any] | None:
        """Pretend to be the browser and Microsoft's token service.

        Args:
            roles: The roles to put in the fake token, or None to leave the role out.
            first_state: A forged state value to send to the redirect before the real one, or None.

        Returns:
            The claims that sign_in() accepted, or None when nobody signed in.
        """
        asked = {}

        def browser(address: str) -> None:
            """Record the sign-in address, then visit the local redirect with each state value.

            Args:
                address: The sign-in address the code would open.
            """
            asked.update({k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(address).query).items()})
            port = urllib.parse.urlparse(asked["redirect_uri"]).port

            def visit() -> None:
                """Visit the local redirect with each state value, in order."""
                for state in filter(None, (first_state, asked["state"])):
                    REAL_OPEN(f"http://127.0.0.1:{port}/?code=c&state={state}").read()
            threading.Thread(target=visit, daemon=True).start()

        def token_service(address: str, body: bytes, timeout: float) -> io.BytesIO:
            """Return a fake token response, with the claims built for the nonce that was asked for.

            Args:
                address: The token address the script called (not checked).
                body: The form body the script sent, which must include the code verifier.
                timeout: The timeout the script asked for (not checked).

            Returns:
                A readable response holding a fake ID token.
            """
            self.assertIn("code_verifier", body.decode())
            claims = self.claims(nonce=asked["nonce"], exp=99999999999, roles=roles)
            part = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
            return io.BytesIO(json.dumps({"id_token": f"h.{part}.s"}).encode())
        with mock.patch.object(self.s, "open_browser", browser), \
                mock.patch.object(self.s.urllib.request, "urlopen", token_service):
            return self.s.sign_in(IDS)

    def test_whole_sign_in(self) -> None:
        """Prove that a sign-in with the role is accepted from start to finish."""
        self.assertTrue(self.whole_sign_in(["Agent.Owner"]))

    def test_administrator_without_the_role_is_refused(self) -> None:
        """Prove that a sign-in without the role is refused with the role message."""
        with self.assertRaisesRegex(self.s.Refused, "no Agent.Owner role"):
            self.whole_sign_in(None)

    def test_a_forged_reply_is_ignored(self) -> None:
        """Prove that a reply with the wrong state is ignored and the real one is used."""
        self.assertTrue(self.whole_sign_in(["Agent.Owner"], first_state="forged"))

    def run_mode(self, mode: str, reply: object, answers: list[str]) -> tuple[int, str]:
        """Run one mode with a made-up sign-in result and return its exit code and output.

        Args:
            mode: One of allowed, refused or mfa.
            reply: What the fake sign_in() returns or raises, as a claims dictionary or an exception.
            answers: The typed answers after the first Return, in order.

        Returns:
            A pair: the exit code, and all the printed text joined into one string.
        """
        config = mock.Mock(read_text=lambda: json.dumps(IDS))
        with mock.patch.object(self.s, "sign_in", side_effect=[reply]), mock.patch.object(self.s, "CONFIG", config), \
                mock.patch("builtins.input", side_effect=["", *answers]), mock.patch("builtins.print") as shown:
            run = {"allowed": self.s.allowed, "refused": self.s.refused, "mfa": lambda: self.s.allowed(mfa=True)}[mode]
            return run(), " ".join(str(c.args[0]) for c in shown.call_args_list if c.args)

    # Each row is (mode, sign-in result, typed answers, exit code, text that must appear).
    def test_results(self) -> None:
        """Prove that each mode gives the right exit code and message for each outcome."""
        user = self.claims(preferred_username="a@example.com")
        no_role, page = self.s.NoRole({**user, "roles": None}), self.s.ErrorPage()
        blocked, expired = self.s.Refused("Microsoft refused: AADSTS50105"), self.s.Refused("expired")
        for mode, reply, answers, expected, text in (
                ("allowed", user, [], 0, "a@example.com"), ("mfa", user, ["y"], 0, "Roles: Agent.Owner"),
                ("mfa", user, ["", "n"], 1, "without asking for MFA"), ("allowed", no_role, [], 1, "NOT AUTHORIZED"),
                ("allowed", page, [], 1, "NOT AUTHORIZED"), ("allowed", None, [], 3, "NOT TESTED"),
                ("allowed", self.s.NoAnswer("no usable answer"), [], 3, "NOT TESTED"),
                ("refused", self.s.NoAnswer("no usable answer"), [], 3, "NOT TESTED"),
                ("refused", no_role, [], 0, "Roles: none"), ("refused", blocked, [], 0, "NOT AUTHORIZED"),
                ("refused", page, ["y"], 0, "NOT AUTHORIZED"), ("refused", page, ["n"], 3, "NOT TESTED"),
                ("refused", expired, [], 3, "expired"), ("refused", None, [], 3, "NOT TESTED"),
                ("refused", user, [], 1, "should have been refused")):
            code, shown = self.run_mode(mode, reply, answers)
            self.assertEqual(code, expected, (mode, reply, answers))
            self.assertIn(text, shown)

    # Answers: Return for each step, then a wrong ID that must be asked again, then the two real IDs.
    def test_setup_shows_every_step(self) -> None:
        """Prove that setup shows every step and saves the IDs it was given."""
        steps = re.findall(r"^## Step", self.s.STEPS.read_text(), re.M)
        config = mock.MagicMock()
        answers = [""] * len(steps) + ["wrong", IDS["client"], IDS["tenant"]]
        with mock.patch.object(self.s, "CONFIG", config), mock.patch("builtins.input", side_effect=answers), \
                mock.patch.object(self.s.explain, "agree", return_value=True), mock.patch("builtins.print"):
            self.assertEqual(self.s.setup(), 0)
        self.assertEqual(json.loads(config.write_text.call_args[0][0]), IDS)


if __name__ == "__main__":
    unittest.main()
