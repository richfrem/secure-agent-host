#!/usr/bin/env python3
"""Test the Guard (Nginx + oauth2-proxy) with the real Microsoft Entra sign-in. The gateway behind it is made up.

  test_guard_entra.py setup    show the Entra steps one at a time, then save the app's ID and secret
  test_guard_entra.py allowed  sign in with the role: the Guard must let you in
  test_guard_entra.py refused  sign in as someone real without the role: the Guard itself must refuse

Exit 0 means passed, 1 failed and 3 not tested.

You type your password only on Microsoft's page. The app's secret is typed without being shown, and kept in a file
only your Mac account can read, outside the repository. Everything listens only on this Mac. The test uses its own
temporary Chrome window, not your normal one, and removes it afterwards.

Purpose:
    Tests the Guard against the real Microsoft Entra sign-in. The owner runs setup once to save the Guard's own
    Entra app ID and secret. Then allowed and refused each open a separate Chrome window, wait for one sign-in,
    and check what the Guard let through. Only the owner's own refusal passes the refused mode.

Usage Examples:
    python3 scripts/test_guard_entra.py setup      show the Entra steps, then save the app's IDs and secret
    python3 scripts/test_guard_entra.py allowed    sign in as agent-owner; the Guard must let you in
    python3 scripts/test_guard_entra.py refused    sign in as an administrator without the role; the Guard must refuse

Key Input Dependencies:
    - scripts/test_guard.py, which provides the Guard's Nginx and oauth2-proxy pieces, the checker settings and the
      temporary folder helpers. It also needs Nginx 1.31.11 or later and the downloaded oauth2-proxy archive.
    - scripts/test_signin.py, which gives the config folder (CONFIG), the Entra login address (LOGIN), the role
      name (ROLE), the wait time (WAIT) and the helpers show_steps() and ask_id().
    - scripts/explain.py, which asks the owner before setup changes anything.
    - references/entra-guard-setup.md, the step-by-step guide that setup shows.
    - Google Chrome at /Applications/Google Chrome.app. The test opens it with its own profile.
    - Microsoft Entra: the owner's Entra app, reached only through Chrome. This script itself contacts nothing
      outside this Mac.
    - Two files in the config folder that test_signin.py names, outside the repository: guard.json (the IDs) and
      guard-client-secret (the secret, readable only by this Mac account). setup writes them.
    - A real terminal: standard input must be a TTY, and the test uses termios and select.
    - Environment: nothing from the user. The checker starts with only PATH, HOME and TMPDIR set.

Key Functions:
    save() - Write a file that only this Mac account can read, created private from the start.
    setup() - Ask the owner to confirm, show the Entra steps, then save the app's two IDs and the secret.
    issuer() - Return the Entra sign-in address for the tenant, ending in /v2.0.
    settings() - Build the oauth2-proxy settings for Entra with the saved IDs and the secret file, and match users by their permanent ID.
    judge() - Read the checker log and the gateway hit count: in, no role, problem with a hint, or None if still undecided.
    who() - Print the user and roles that oauth2-proxy logged, if any.
    open_chrome() - Open a separate Chrome window with an empty profile that trusts only this test's certificate.
    wait_for_outcome() - Wait for one sign-in to finish, or for the owner to press Return to report an error page.
    closed_to_others() - Check that a browser with no sign-in is sent to the right Microsoft directory with the one-time codes.
    attempt() - Start the Guard and a browser, wait for one sign-in, pass the result to finish(), then remove the temporary files.
    check_allowed() - Judge the owner's sign-in: the Guard must let the owner in, keep other browsers out, and Microsoft must have asked for a second proof.
    check_refused() - Judge an account without the role: the Guard must refuse it itself, and nothing may reach the page.
    main() - Read the mode from the command line, check that the test can run, then run it.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import explain  # noqa: E402
import test_guard as guard  # noqa: E402
import test_mfa  # noqa: E402
import test_signin as signin  # noqa: E402

STEPS = Path(__file__).resolve().parents[1] / "references" / "entra-guard-setup.md"
CONFIG = signin.CONFIG.with_name("guard.json")
SECRET = signin.CONFIG.with_name("guard-client-secret")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SITE, PORT = "localhost", 9443  # Entra must know the exact return address, and accepts no *.localhost names
PAGE = f"https://{SITE}:{PORT}/"
HINTS = {"AADSTS7000215": "The saved secret is wrong. Copy the secret's Value, not its Secret ID, and run setup again.",
         "AADSTS7000222": "The secret has expired. Make a new one and run setup again.",
         "AADSTS50105": "Microsoft refused it, because it wasn't given access to this app."}


def save(path: Path, text: str) -> None:
    """Write a file that only this account can read, from the moment it exists.

    Args:
        path: The file to write. Its folder is created if needed, and an old file is replaced.
        text: The text to write.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)


# The secret is typed without being shown, and is saved only after it passes the checks on its shape.
def setup() -> int:
    """Ask the owner to confirm, show the Entra steps, and save the app's IDs and secret.

    Returns:
        0 if the IDs and secret were saved, or 3 if the owner said no.
    """
    if not explain.agree("guard", "Set up the Guard's own Entra app now?"):
        print("Nothing was changed.")
        return 3
    signin.show_steps(STEPS)
    print("\nOpen App registrations > secure-agent-host-guard > Overview and copy the two IDs.")
    ids = {"client": signin.ask_id("Application (client) ID"), "tenant": signin.ask_id("Directory (tenant) ID")}
    while True:
        secret = getpass.getpass("Client secret VALUE (nothing appears while you paste): ").strip()
        if signin.GUID.fullmatch(secret.lower()):
            print("That is the Secret ID. Copy the Value beside it.")
        elif len(secret) < 20 or re.search(r"\s", secret):
            print("That doesn't look like a secret. Copy the Value again.")
        else:
            break
    save(SECRET, secret)
    save(CONFIG, json.dumps(ids) + "\n")
    print(f"Saved in {CONFIG.parent}, readable only by you.\nNow clear the copied secret: copy any other word.")
    return 0


def issuer(ids: dict[str, str]) -> str:
    """Return the Entra sign-in address for the tenant.

    Args:
        ids: The saved IDs. Only the tenant ID is used.

    Returns:
        The address, such as https://login.microsoftonline.com/<tenant>/v2.0.
    """
    return f"{signin.LOGIN}/{ids['tenant']}/v2.0"


def settings(folder: Path, checker: int, ids: dict[str, str]) -> list[str]:
    """Build the oauth2-proxy settings for Entra, using the shared Guard settings.

    Args:
        folder: The test folder, which holds the cookie secret and the program.
        checker: The port oauth2-proxy listens on.
        ids: The saved client ID and tenant ID.

    Returns:
        The settings as --name=value strings.
    """
    # 'oid' is Entra's permanent ID for a user. New users have no email in their token, and email can change.
    return guard.checker_arguments(folder, PORT, checker, issuer(ids), SITE, client_id=ids["client"],
                                   client_secret_file=SECRET, scope="openid profile", oidc_email_claim="oid")


# The order of the checks matters: a gateway hit means the sign-in worked, then the role message, then Microsoft's error codes.
def judge(log: str, hits: int) -> tuple[str, str | None] | None:
    """Say what happened, from oauth2-proxy's own log and what reached the gateway. None means nothing yet.

    Args:
        log: The text of the checker's log so far.
        hits: How many requests reached the made-up gateway.

    Returns:
        A pair (outcome, hint), where the outcome is "in", "no role" or "problem" and the hint is text for
        "problem" only. None if the log doesn't decide yet.
    """
    if hits:
        return "in", None
    if "Invalid authentication via OAuth2: unauthorized" in log:
        return "no role", None
    code = re.search(r"AADSTS\d+", log)
    if code:
        return "problem", HINTS.get(code[0], f"Microsoft gave error {code[0]}.")
    if re.search(r"Invalid authentication|Error redeeming|Error while parsing OAuth2 callback|Error creating session", log):
        return "problem", "The sign-in didn't complete. Close the window and run the test again."
    return None


def who(log: str) -> None:
    """Show the user and roles that oauth2-proxy read from the token, if it logged them.

    Args:
        log: The text of the checker's log.
    """
    for label, pattern in (("User", r"PreferredUsername:(\S+)"), ("Roles", r"groups:\[([^\]]*)\]")):
        found = re.findall(pattern, log)
        if found:
            print(f"  {label}: {found[-1] or 'none'}")


def open_chrome(folder: Path) -> subprocess.Popen:
    """Open a separate Chrome with nothing saved in it, trusting this test's certificate only.

    Args:
        folder: The test folder, which holds the certificate and the browser's profile.

    Returns:
        The running Chrome process.
    """
    key = guard.openssl("x509", "-in", str(folder / "tls.crt"), "-noout", "-pubkey")
    digest = guard.openssl("dgst", "-sha256", "-binary", data=guard.openssl("pkey", "-pubin", "-outform", "der", data=key))
    return subprocess.Popen(
        [CHROME, f"--user-data-dir={folder / 'chrome'}", f"--ignore-certificate-errors-spki-list={base64.b64encode(digest).decode()}",
         "--no-first-run", "--no-default-browser-check", "--use-mock-keychain", "--disable-breakpad", "--disable-sync", PAGE],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


# The owner can press Return if Microsoft shows an error page. Pending keys are flushed first, so an old Return can't end the wait.
def wait_for_outcome(gateway: Any, folder: Path, chrome: subprocess.Popen) -> tuple[str, str | None]:
    """Return (outcome, detail). Outcomes: in, no role, problem, error page, nobody.

    Args:
        gateway: The made-up gateway server. Its hits attribute counts the requests that reached it.
        folder: The test folder, which holds the checker's log.
        chrome: The Chrome process. The wait ends if the window closes.

    Returns:
        The outcome and a detail message. The detail is only used for "problem".
    """
    termios.tcflush(sys.stdin, termios.TCIFLUSH)  # forget any extra Return pressed earlier
    deadline = time.time() + signin.WAIT
    while time.time() < deadline and chrome.poll() is None:
        found = judge((folder / "checker.log").read_text(errors="replace"), gateway.hits)
        if found:
            return found
        if select.select([sys.stdin], [], [], 0.5)[0]:
            sys.stdin.readline()
            return "error page", None
    return "nobody", None


def closed_to_others(folder: Path, ids: dict[str, str]) -> bool:
    """Check that a browser without a sign-in is sent to the right Microsoft directory, with the one-time codes.

    Args:
        folder: The test folder, which holds the certificate the browser trusts.
        ids: The saved client ID and tenant ID.

    Returns:
        True if the redirect goes to the tenant's sign-in with the right client ID, S256 challenge, state,
        nonce and return address. Otherwise False.
    """
    stranger = guard.Browser(folder)
    status, _, where = stranger.get(PAGE, follow=False)
    if status != 302 or "/oauth2/start" not in where:
        return False
    _, _, where = stranger.get(urllib.parse.urljoin(PAGE, where), follow=False)
    asked = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(where).query))
    return (where.startswith(issuer(ids).removesuffix("/v2.0") + "/") and asked.get("client_id") == ids["client"]
            and asked.get("code_challenge_method") == "S256" and bool(asked.get("state")) and bool(asked.get("nonce"))
            and asked.get("redirect_uri") == PAGE + "oauth2/callback")


# Cleanup runs even when a check fails. Chrome's helpers may still write to the folder for a moment, so removal is retried.
def attempt(finish: Callable[..., int], prompt: str) -> int:
    """Start the Guard and the browser, wait for one sign-in, then let finish(outcome, detail, log, folder, ids, gateway) judge it.

    Args:
        finish: The check to run after the sign-in. It gets the outcome, the detail, the checker log, the folder,
            the saved IDs and the gateway, and returns an exit code.
        prompt: Text that tells the owner which account to sign in with.

    Returns:
        The exit code from finish(), or 3 if the Guard didn't start.
    """
    ids = json.loads(CONFIG.read_text())
    print(f"{prompt}\nYou type your password only on Microsoft's page, never here.")
    input("A separate Chrome window opens. Press Return to start: ")
    folder, running = Path(tempfile.mkdtemp(prefix="guard-entra-")), []
    gateway = guard.serve(guard.Gateway)
    gateway.hits = 0
    try:
        guard.unpack(folder)
        guard.make_keys(folder, SITE)
        checker = guard.free_port()
        (folder / "nginx.conf").write_text(guard.nginx_settings(folder, PORT, checker, gateway.server_port, SITE))
        for name, port, command in (("checker", checker, [str(folder / "oauth2-proxy"), *settings(folder, checker, ids)]),
                                    ("nginx", PORT, guard.nginx_command(folder))):
            running.append(guard.start(name, command, folder))
            if not guard.wait_for(port, running[-1]):
                print(f"Not tested: {name} didn't start. Its last messages:\n{guard.last_messages(name, folder)}")
                return 3
        if not closed_to_others(folder, ids) or gateway.hits:
            print("NOT WORKING: a browser without a sign-in wasn't sent to your Microsoft directory.")
            return 1
        print("WORKS       without a sign-in, it sends you to your own Microsoft directory")
        running.append(open_chrome(folder))
        print("Waiting for the browser. If Microsoft shows an ERROR page, come back here and press Return.")
        outcome, detail = wait_for_outcome(gateway, folder, running[-1])
        return finish(outcome, detail, (folder / "checker.log").read_text(errors="replace"), folder, ids, gateway)
    finally:
        for process in reversed(running):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        gateway.shutdown()
        gateway.server_close()
        for _ in range(10):  # Chrome's last helpers can still be writing
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                break
            time.sleep(0.5)
        else:
            print(f"Left behind, please tell your assistant: {folder}")


# test_mfa.py judges the MFA answer, so both tests accept that free Entra doesn't ask every time.
def check_allowed(outcome: str, detail: str | None, log: str, folder: Path | None, ids: dict[str, str], gateway: Any) -> int:
    """Judge the owner's sign-in: the Guard must let the owner in, keep other browsers out, and MFA must be in use.

    Args:
        outcome: The result from wait_for_outcome(): in, no role, problem, error page or nobody.
        detail: A hint for the owner when the outcome is a problem.
        log: The checker's log text.
        folder: The test folder, used to check other browsers.
        ids: The saved client ID and tenant ID.
        gateway: The made-up gateway server, whose hits count is checked.

    Returns:
        0 if everything passed, 1 if something failed, or 3 if the test could not decide.
    """
    if outcome in ("nobody", "problem"):
        print(f"NOT TESTED: {detail or 'nobody signed in.'}")
        return 3
    if outcome != "in":
        print("\nNOT AUTHORIZED, but this account should have got in.")
        who(log)
        return 1
    print("WORKS       the Guard let you in, and the page came from behind it")
    who(log)
    hits = gateway.hits
    others = closed_to_others(folder, ids) and guard.Browser(folder).get(
        PAGE, follow=False, headers={"X-Forwarded-User": "owner", "X-Forwarded-Groups": signin.ROLE})[0] == 302
    others = others and gateway.hits == hits
    print(("WORKS      " if others else "NOT WORKING") + " while you are signed in, another browser is still kept out")
    mfa = test_mfa.judge()
    return 0 if others and mfa == 0 else 1


# Only the Guard's own refusal passes. A sign-in that got through, or a Microsoft error page, must not count as a success.
def check_refused(outcome: str, detail: str | None, log: str, folder: Path | None, ids: dict[str, str], gateway: Any) -> int:
    """Judge an account without the role: the Guard must refuse it itself, and nothing may reach the page.

    Args:
        outcome: The result from wait_for_outcome(): in, no role, problem, error page or nobody.
        detail: A hint for the owner when the outcome is a problem.
        log: The checker's log text.
        folder: The test folder. Not used here, but kept so both checks take the same arguments.
        ids: The saved client ID and tenant ID. Not used here, for the same reason.
        gateway: The made-up gateway server. Not used here, for the same reason.

    Returns:
        0 if the Guard refused the account, 1 if it let the account in, or 3 if the test could not decide.
    """
    if outcome == "in":
        print("\nNOT WORKING: the Guard let this account in.")
        who(log)
        print("If you picked an account that does have the role, run this test again with another one.")
        return 1
    if outcome == "no role":
        print("WORKS       Microsoft signed the account in, and the Guard refused it for having no Agent.Owner role")
        who(log)
        print("WORKS       nothing reached the page behind the Guard")
        input("The window should show a 403 page. Press Return to close it: ")
        return 0
    if outcome == "error page":
        print("NOT TESTED: Microsoft stopped this account, so the Guard never had to decide. Use your administrator account.")
    else:
        print(f"NOT TESTED: {detail or 'nobody signed in.'}")
    return 3


# Checks the setup before anything starts, so a missing piece gives Not tested, not a false failure.
def main() -> int:
    """Read the mode from the command line, check that the test can run, then run it.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=["setup", "allowed", "refused"])
    mode = parser.parse_args().mode
    if not sys.stdin.isatty():
        print("Not tested: a person has to run this in Terminal.")
        return 3
    try:
        if mode == "setup":
            return setup()
        problem = guard.not_ready() or (None if Path(CHROME).exists() else "Google Chrome isn't installed.")
        if not problem and not (CONFIG.exists() and SECRET.exists()):
            problem = "the Guard's Entra app isn't set up yet. Run: python3 scripts/test_guard_entra.py setup"
        with guard.socket.socket() as probe:
            if not problem and probe.connect_ex(("127.0.0.1", PORT)) == 0:
                problem = f"another program is using port {PORT}."
        if problem:
            print(f"Not tested: {problem}")
            return 3
        if mode == "allowed":
            return attempt(check_allowed, "\nTest: this account should get IN. Sign in as agent-owner.")
        return attempt(check_refused, "\nTest: this account should be REFUSED. Sign in with your Entra administrator account,\n"
                                      "the one you use at entra.microsoft.com. It must not have the Agent owner role on this app.")
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Nothing was recorded.")
        return 3


if __name__ == "__main__":
    sys.exit(main())
