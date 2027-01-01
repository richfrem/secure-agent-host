#!/usr/bin/env python3
"""Set up and test Microsoft Entra sign-in for the rehearsal.

  check_signin.py setup    show the steps one at a time, then save the two IDs
  check_signin.py allowed  sign in with the role: shows the user and their roles
  check_signin.py refused  sign in without the role: must say NOT AUTHORIZED
  check_signin.py mfa      sign in with the role and say whether MFA was asked for

Exit 0 means passed, 1 failed and 3 not tested.

It never sees a password. It keeps no token. The two IDs aren't secret, but they are saved
outside the repository. Uses only the Python standard library.

Purpose:
    Guides the owner through the Microsoft Entra app setup, then signs in through a private browser
    window and checks the ID token Microsoft returns: issuer, directory, app, nonce, expiry and the
    Agent.Owner role. The sign-in uses PKCE and a redirect to a local port on 127.0.0.1. The token's
    signature is not checked here (see the comment in sign_in()).

Usage Examples:
    cd plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes
    python3 scripts/check_signin.py setup
    python3 scripts/check_signin.py allowed
    python3 scripts/check_signin.py refused
    python3 scripts/check_signin.py mfa

Key Input Dependencies:
    - scripts/explain.py, which asks the yes or no question before setup
    - references/entra-setup.md, the numbered setup steps shown one at a time
    - ~/.config/secure-agent-host/signin.json, the two saved IDs (written by setup, read by the other modes)
    - A person at Terminal (stdin must be a terminal), and the macOS open command with Google Chrome
    - Network access to login.microsoftonline.com
    - Python standard library only (argparse, http.server, termios and others)

Key Functions:
    ask_id() - Ask for one ID until the text looks like a GUID.
    show_steps() - Show each numbered setup step and wait for Return.
    setup() - Set up the two IDs and save them outside the repository.
    NoRole.__init__() - Keep the claims of a real sign-in that lacks the role.
    judge() - Accept a token only if every check passes.
    wait_for_code() - Wait for the browser's reply to our own sign-in.
    Handler.do_GET() - Keep the browser's reply and show a short message.
    Handler.log_message() - Write nothing to the log, because the address holds a code.
    open_browser() - Open a private Chrome window, or fall back to the default browser.
    sign_in() - Run one browser sign-in and return the accepted claims.
    attempt() - Run one sign-in and say how it ended.
    describe() - Print the user and the roles from the token.
    yes() - Ask a yes or no question.
    allowed() - Test that the role gets in, with an optional MFA question.
    refused() - Test that an account without the role is refused.
    main() - Read the mode from the command line and run it.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import re
import secrets
import select
import subprocess
import sys
import termios
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import explain  # noqa: E402

ROLE = "Agent.Owner"
STEPS = Path(__file__).resolve().parents[1] / "references" / "entra-setup.md"
CONFIG = Path.home() / ".config" / "secure-agent-host" / "signin.json"
LOGIN = "https://login.microsoftonline.com"
GUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
WAIT = 300


class Refused(Exception):
    """The sign-in must not be accepted."""


class NoAnswer(Exception):
    """Microsoft couldn't be reached, or its answer couldn't be read. This proves nothing either way."""


class NoRole(Refused):
    """A genuine sign-in by someone without the role."""

    def __init__(self, claims: dict[str, Any]) -> None:
        """Keep the claims of the sign-in.

        Args:
            claims: The token claims from the sign-in that lacks the role.
        """
        super().__init__(f"no {ROLE} role")
        self.claims = claims


class ErrorPage(Exception):
    """The person says Microsoft stopped on an error page, which never comes back to us."""


def ask_id(label: str) -> str:
    """Ask for one ID until the text looks like a GUID.

    Args:
        label: The name shown before the prompt.

    Returns:
        The ID in lower case.
    """
    while True:
        value = input(f"{label}: ").strip().lower()
        if GUID.fullmatch(value):
            return value
        print("That doesn't look right. It should be like 00000000-0000-0000-0000-000000000000.")


def show_steps(path: Path) -> None:
    """Show the numbered steps of a setup guide one at a time.

    Args:
        path: The setup guide, with one "## Step N: ..." heading for each step.
    """
    for title, body in re.findall(r"^## (Step \d+: .+?)\n\n(.+?)(?=\n## )", path.read_text(), re.M | re.S):
        print(f"\n--- {title} ---\n{body.strip()}")
        input("Press Return when done (Ctrl+C to stop): ")


# Stops before any change if the owner says no, and saves the IDs only after both are typed.
def setup() -> int:
    """Walk through the setup steps and save the two IDs.

    Returns:
        0 when the IDs are saved, or 3 when the owner says no and nothing was changed.
    """
    if not explain.agree("entra", "Set this up now?"):
        print("Nothing was changed.")
        return 3
    show_steps(STEPS)
    print("\nOpen App registrations > secure-agent-host-app > Overview and copy the two IDs.")
    ids = {"client": ask_id("Application (client) ID"), "tenant": ask_id("Directory (tenant) ID")}
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(ids) + "\n")
    CONFIG.chmod(0o600)
    print(f"Saved in {CONFIG}")
    return 0


# Every check must pass before the role itself is looked at.
def judge(claims: dict[str, Any], ids: dict[str, str], nonce: str, now: float) -> dict[str, Any]:
    """Accept only a fresh token, from this directory, for this app and sign-in, with the role.

    Args:
        claims: The token's fields, as a dictionary.
        ids: The saved "client" (app) and "tenant" (directory) IDs.
        nonce: The nonce sent with this sign-in.
        now: The current time, in seconds since 1970.

    Returns:
        The claims, when every check passes.

    Raises:
        Refused: When the issuer, directory, app, nonce or expiry is wrong.
        NoRole: When the token is genuine but doesn't list the role.
    """
    checks = [
        ("wrong issuer", claims.get("iss") == f"{LOGIN}/{ids['tenant']}/v2.0"),
        ("wrong directory", claims.get("tid") == ids["tenant"]),
        ("meant for another app", claims.get("aud") == ids["client"]),
        ("not from this sign-in", claims.get("nonce") == nonce),
        ("expired", isinstance(claims.get("exp"), int) and claims["exp"] > now),
    ]
    for reason, good in checks:
        if not good:
            raise Refused(reason)
    if not isinstance(claims.get("roles"), list) or ROLE not in claims["roles"]:
        raise NoRole(claims)
    return claims


# Polls one request at a time, so the person can press Return to report an error page.
def wait_for_code(server: http.server.HTTPServer, state: str) -> str | None:
    """Wait for the browser to come back. Ignore anything that isn't our own sign-in.

    Args:
        server: The local server that receives the browser's reply.
        state: The state value sent with this sign-in.

    Returns:
        The authorization code, or None when nothing came back within the wait.

    Raises:
        ErrorPage: When the person presses Return to say Microsoft showed an error page.
        Refused: When Microsoft's reply carries an error instead of a code.
    """
    deadline = time.time() + WAIT
    person = sys.stdin.isatty()
    if person:
        termios.tcflush(sys.stdin, termios.TCIFLUSH)  # forget any extra Return pressed earlier
    while time.time() < deadline:
        if person and select.select([sys.stdin], [], [], 0)[0]:
            sys.stdin.readline()
            raise ErrorPage
        server.reply = None
        server.timeout = 1
        server.handle_request()
        reply = server.reply or {}
        if secrets.compare_digest(reply.get("state", [""])[0], state):
            if "code" in reply:
                return reply["code"][0]
            detail = reply.get("error_description", reply.get("error", ["unknown"]))[0]
            raise Refused("Microsoft refused: " + (re.search(r"AADSTS\d+", detail) or ["unknown reason"])[0])
    return None


# Lives only for one sign-in, so the reply it keeps is never read by a later sign-in.
class Handler(http.server.BaseHTTPRequestHandler):
    """Take the browser's reply to the local redirect address."""

    def do_GET(self) -> None:
        """Keep the browser's reply and show a short message."""
        self.server.reply = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Microsoft sent your sign-in back. The result is in Terminal.")

    def log_message(self, *_: object) -> None:  # the address holds a sign-in code, so never log it
        """Write nothing to the log, because the address holds a code."""
        pass


def open_browser(address: str) -> None:
    """Use a private Chrome window, so an earlier sign-in or MFA approval isn't reused.

    Args:
        address: The Microsoft sign-in address to open.
    """
    command = ["open", "-na", "Google Chrome", "--args", "--incognito", address]
    if subprocess.run(command, capture_output=True).returncode:
        print("Couldn't open a private Chrome window, so an earlier sign-in may be reused.")
        webbrowser.open(address)


# One sign-in: browser, then the local reply, then a code exchange with Microsoft. Checked in judge().
def sign_in(ids: dict[str, str]) -> dict[str, Any] | None:
    """Open the browser and return the accepted claims. Raise Refused if not, or return None if nobody signed in.

    Args:
        ids: The saved "client" (app) and "tenant" (directory) IDs.

    Returns:
        The accepted claims, or None when nobody signed in within the wait.

    Raises:
        Refused: When Microsoft refuses the sign-in, the code, or any check in judge() fails.
        NoAnswer: When the network fails or the answer can't be read.
        ErrorPage: When the person reports an error page in the browser.
        NoRole: When the sign-in is genuine but the account lacks the role.
    """
    verifier, state, nonce = (secrets.token_urlsafe(48) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
        redirect = f"http://localhost:{server.server_port}"
        open_browser(f"{LOGIN}/{ids['tenant']}/oauth2/v2.0/authorize?" + urllib.parse.urlencode({
            "client_id": ids["client"], "response_type": "code", "redirect_uri": redirect, "scope": "openid profile",
            "state": state, "nonce": nonce, "prompt": "login", "code_challenge": challenge,
            "code_challenge_method": "S256"}))
        code = wait_for_code(server, state)
    if code is None:
        return None
    body = urllib.parse.urlencode({
        "client_id": ids["client"], "grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
        "code_verifier": verifier, "scope": "openid profile"}).encode()
    try:
        with urllib.request.urlopen(f"{LOGIN}/{ids['tenant']}/oauth2/v2.0/token", body, timeout=30) as reply:
            part = json.load(reply)["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except urllib.error.HTTPError as error:
        raise Refused(f"Microsoft refused the sign-in code ({error.code})") from None
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
        raise NoAnswer(f"no usable answer from Microsoft ({type(error).__name__})") from None
    # The token came straight from Microsoft over HTTPS, so its signature isn't checked here.
    # The real Guard must check it, because it gets tokens by way of a browser.
    return judge(claims, ids, nonce, time.time())


# Maps each outcome to a short label, so the tests can read the result without a browser.
def attempt(prompt: str) -> tuple[str, Any]:
    """Run one sign-in. Return (outcome, detail). Outcomes: in, no role, error page, refused, no answer, nobody.

    Args:
        prompt: The line shown to the person before the browser opens.

    Returns:
        A pair: the outcome name, and the claims, the reason text or None, depending on the outcome.
    """
    ids = json.loads(CONFIG.read_text())
    print("You type your password only on Microsoft's page, never here.")
    print("Close any private Chrome windows first, so this sign-in starts fresh.")
    input(f"{prompt}\nPress Return to open the browser: ")
    print("Waiting for the browser. If Microsoft shows an ERROR page, come back here and press Return.")
    try:
        claims = sign_in(ids)
    except ErrorPage:
        return "error page", None
    except NoRole as error:
        return "no role", error.claims
    except Refused as error:
        return "refused", str(error)
    except NoAnswer as error:
        return "no answer", str(error)
    return ("in", claims) if claims else ("nobody", None)


def describe(claims: dict[str, Any]) -> None:
    """Print the user and the roles found in the token.

    Args:
        claims: The token's fields, as a dictionary.
    """
    roles = claims.get("roles")
    print(f"  User:  {claims.get('preferred_username', 'not given')}")
    print(f"  Roles: {', '.join(map(str, roles)) if isinstance(roles, list) and roles else 'none'}")


def yes(question: str) -> bool:
    """Ask a yes or no question. Return True only for y or yes.

    Args:
        question: The question text, without the [y/N] hint.

    Returns:
        True when the answer is y or yes, otherwise False.
    """
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


# Exit codes here: 0 passed, 1 failed, 3 not tested.
def allowed(mfa: bool = False) -> int:
    """Pass only if the account gets in with the role. With mfa, also ask whether MFA appeared.

    Args:
        mfa: When True, also ask whether Microsoft asked for an Authenticator or passkey.

    Returns:
        0 when passed, 1 when failed, or 3 when not tested.
    """
    outcome, detail = attempt("\nTest: this account should get IN. Sign in as agent-owner.")
    if outcome == "nobody":
        print("NOT TESTED: nobody signed in within 5 minutes.")
        return 3
    if outcome == "no answer":
        print(f"NOT TESTED: {detail}.")
        return 3
    if outcome != "in":
        print("\nNOT AUTHORIZED, but this account should have got in.")
        if outcome == "no role":
            describe(detail)
        else:
            print(f"  Reason: {detail or 'Microsoft showed an error page'}")
        return 1
    print("\nAUTHORIZED")
    describe(detail)
    if not mfa:
        return 0
    answer = ""
    while answer not in ("y", "n"):  # no default, because a stray Return would record a failure
        answer = input("Did Microsoft ask for your Authenticator or passkey this time? Type y or n: ").strip().lower()
    if answer == "y":
        return 0
    print("NOT WORKING: it let you in without asking for MFA.")
    return 1


# A Microsoft refusal counts only when it says AADSTS50105, which means no access to this app.
def refused() -> int:
    """Pass only if the account is refused because it lacks the role or access.

    Returns:
        0 when passed, 1 when the account got in, or 3 when not tested.
    """
    outcome, detail = attempt("\nTest: this account should be REFUSED. Sign in with an account that has no role.")
    if outcome == "in":
        print("\nAUTHORIZED, but this account should have been refused.")
        describe(detail)
        print("If you picked an account that does have the role, run this test again with another one.")
        return 1
    if outcome == "no role":
        print("\nNOT AUTHORIZED: signed in, but our own check found no Agent.Owner role.")
        describe(detail)
        return 0
    if (outcome == "refused" and "AADSTS50105" in detail) or (
            outcome == "error page" and yes("Did the page show the code AADSTS50105?")):
        print("\nNOT AUTHORIZED: Microsoft refused it, because it wasn't given access to this app.")
        return 0
    print(f"NOT TESTED: no clear refusal for a missing role. {detail or ''}".strip())
    return 3


# Exit 3 when nobody is at a terminal, so an automated run can't count as a pass.
def main() -> int:
    """Read the mode from the command line and run it.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=["setup", "allowed", "refused", "mfa"])
    mode = parser.parse_args().mode
    if not sys.stdin.isatty():
        print("Not tested: a person has to run this in Terminal.")
        return 3
    try:
        if mode != "setup" and not CONFIG.exists():
            print("Sign-in isn't set up yet.")
            return 3
        return {"setup": setup, "allowed": allowed, "refused": refused, "mfa": lambda: allowed(mfa=True)}[mode]()
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Nothing was recorded.")
        return 3


if __name__ == "__main__":
    sys.exit(main())
