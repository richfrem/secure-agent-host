#!/usr/bin/env python3
"""Test the private tunnel (Tailscale) alone. The owner runs it in Terminal, with a phone at hand.

  check_tailscale.py setup   show the setup steps
  check_tailscale.py         check this Mac's settings, then test from the phone

For a few minutes it offers a harmless page to your own Tailscale devices, then removes it.
Exit 0 means passed, 1 failed and 3 not tested. It never opens a router port or uses Funnel.

Purpose:
    Checks that only the owner's own phone can reach one allowed port on this Mac through Tailscale, and that
    every other port and the public internet cannot. The owner does the phone steps by hand.

Usage Examples:
    python3 scripts/check_tailscale.py setup     show the setup steps, one at a time, after a yes
    python3 scripts/check_tailscale.py           check the Mac's settings, then run the phone test

Key Input Dependencies:
    - The Tailscale app, at /Applications/Tailscale.app, or a 'tailscale' command on the PATH
    - A phone on the owner's own Tailscale network, used by the owner in Terminal
    - references/tailscale-setup.md, the setup steps shown by 'setup'
    - explain.py in this scripts folder, to explain Tailscale before any step runs
    - A person at a Terminal (stdin must be a terminal). Otherwise the test returns 3 and changes nothing
    - Python standard library only: http.server, json, re, secrets, shutil, subprocess, threading

Key Functions:
    tailscale() - Run a Tailscale command and return its output, or raise NotTested if it can't.
    check() - Judge the Mac's Tailscale settings. A missing answer counts as a failure.
    page() - Start a small local web page that counts every request it gets.
    ask() - Ask a y-or-n question until the answer is y or n.
    phone_checks() - Guide the owner through the three phone checks.
    stop_sharing() - Stop the test pages and stop sharing their ports.
    test() - Check the settings, run the phone test, then remove the test pages.
    setup() - Show the setup steps one at a time, after the owner agrees.
    main() - Run setup or the test, and turn any problem into 'not tested'.
"""
from __future__ import annotations

import http.server
import json
import re
import secrets
import shutil
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import explain  # noqa: E402
from report import Report  # noqa: E402

APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
GUIDE = Path(__file__).resolve().parents[1] / "references" / "tailscale-setup.md"
SAFE = (1, 104, 4)  # fixes flaws in Tailscale Serve and SSH: TS-2026-014 to 017, tailscale.com/security-bulletins, read 2026-12-25
TAG, OPEN, SHUT = "tag:agent-host", 443, 8443


class NotTested(Exception):
    """Something needed for the test is missing."""


# Raises NotTested rather than failing, so a missing app or a slow answer reads as 'not tested', never as a pass.
def tailscale(*args: str) -> str:
    """Run a Tailscale command and return its output, or raise NotTested if it can't.

    Args:
        *args: The arguments after the Tailscale program, such as 'status' and '--json'.

    Returns:
        The command's standard output.

    Raises:
        NotTested: When Tailscale isn't installed, doesn't answer in 20 seconds, or exits with an error.
    """
    program = shutil.which("tailscale") or (APP if Path(APP).exists() else None)
    if not program:
        raise NotTested("Tailscale isn't installed. Run: python3 scripts/check_tailscale.py setup")
    try:
        done = subprocess.run([program, *args], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise NotTested(f"'tailscale {args[0]}' didn't answer") from None
    if done.returncode:
        raise NotTested(f"'tailscale {args[0]}' failed: {done.stderr.strip()[:200]}")
    return done.stdout


# The version is compared as numbers, because as text 1.98 would look newer than 1.104.
def check(status: dict, prefs: dict, served: dict) -> list[tuple[bool, str]]:
    """Judge the Mac's Tailscale settings. A missing answer counts as a failure.

    Args:
        status: The output of 'tailscale status --json'.
        prefs: The output of 'tailscale debug prefs'.
        served: The output of 'tailscale serve status --json'. Empty when nothing is shared.

    Returns:
        One pair per setting: whether it is right, and a sentence describing it.
    """
    me = status.get("Self") or {}
    routes = prefs.get("AdvertiseRoutes", "missing")
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", str(status.get("Version")))
    return [
        (status.get("BackendState") == "Running", "Tailscale is on"),
        (bool(found) and tuple(map(int, found.groups())) >= SAFE, f"Tailscale is {'.'.join(map(str, SAFE))} or newer"),
        (me.get("Tags") == [TAG], f"this Mac has only the tag {TAG}, so your access rules apply to it"),
        (prefs.get("RunSSH") is False, "Tailscale SSH is off"),
        (routes in (None, []), "this Mac isn't an exit node and shares no home network"),
        (not any((served.get("AllowFunnel") or {}).values()), "Funnel is off, so nothing is public"),
    ]


# Each request is counted on the server, so the test can tell what arrived even if the phone still shows an old page.
def page(word: str) -> http.server.ThreadingHTTPServer:
    """Start a small local web page that counts every request it gets.

    Args:
        word: The 4-digit number the page shows, which the owner types on the phone.

    Returns:
        The running server. It listens only on 127.0.0.1 on a free port, and its 'hits' attribute counts requests.
    """
    # Sends the same small HTML page for every request. The test checks the counter, not the page text.
    class Page(http.server.BaseHTTPRequestHandler):
        """The request handler: it counts each GET and sends the test page."""

        def do_GET(self) -> None:
            """Count this request and send the test page with its number."""
            self.server.hits += 1
            body = f"<h1>Test number: {word}</h1>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            """Drop the default request log, so the Terminal shows only the test's own lines."""
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    server.hits = 0  # what really arrived. An old page still open on the phone can't fool this
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def ask(question: str) -> bool:
    """Ask a y-or-n question until the answer is y or n.

    Args:
        question: The question to show, before 'Type y or n:'.

    Returns:
        True for y, False for n.
    """
    answer = ""
    while answer not in ("y", "n"):  # no default, because a stray Return would record a result
        answer = input(f"{question} Type y or n: ").strip().lower()
    return answer == "y"


# If the phone can't reach the open port, the blocked ones would prove nothing, so the later checks are skipped.
def phone_checks(address: str, words: dict[int, str], servers: dict[int, http.server.ThreadingHTTPServer], report: Report) -> bool:
    """Guide the owner through the three phone checks.

    Args:
        address: This Mac's Tailscale address.
        words: The 4-digit number each port's page shows.
        servers: The running test pages, by port. Their 'hits' show what arrived.
        report: Where the results go.

    Returns:
        True when all three checks ran, or False when the phone couldn't reach the allowed port.

    Raises:
        NotTested: When the owner didn't try an address.
    """
    print("\nOn your phone, close old test tabs. Turn Wi-Fi OFF and Tailscale ON. Type each address exactly.")
    for _ in range(3):
        typed = input(f"1. Open http://{address}:{OPEN} and type the 4-digit number it shows: ").strip()
        if typed == words[OPEN]:
            break
        print("That isn't this test's number. Reload the page and try again.")
    report.say(typed == words[OPEN], "the phone reaches the one allowed port")
    if report.problems:
        print("The next two checks would prove little, so they were skipped.")
        return False
    if not ask(f"2. Open http://{address}:{SHUT} in a new tab and wait 15 seconds. It should not load. Have you tried it?"):
        raise NotTested("the second address wasn't tried")
    report.say(servers[SHUT].hits == 0, "another port is blocked (nothing arrived at the Mac)")
    input("3. Turn Tailscale OFF on the phone and close the test tabs. Then press Return: ")
    before = servers[OPEN].hits
    if not ask(f"   Open http://{address}:{OPEN} in a new tab and wait 15 seconds. It should not load. Have you tried it?"):
        raise NotTested("the last address wasn't tried")
    report.say(servers[OPEN].hits == before, "without Tailscale, nothing from the phone arrives")
    return True


def stop_sharing(servers: dict[int, http.server.ThreadingHTTPServer]) -> None:
    """Stop the test pages and stop sharing their ports. Say so clearly if a port can't be removed.

    Args:
        servers: The running test pages, by port.
    """
    for port, server in servers.items():
        server.shutdown()
        server.server_close()
        try:
            tailscale("serve", f"--tcp={port}", "off")
        except NotTested as error:
            print(f"STILL SHARED: port {port} couldn't be removed ({error}). Run: tailscale serve --tcp={port} off")


# This changes the Mac's Tailscale serve settings, so the finally block must remove every port the test added.
def test() -> int:
    """Check the settings, run the phone test, then remove the test pages.

    Returns:
        0 when every check passed, 1 when any check failed.

    Raises:
        NotTested: When a check can't be finished, such as a shared port already on the Mac.
    """
    report = Report()
    status = json.loads(tailscale("status", "--json"))
    served = json.loads(tailscale("serve", "status", "--json") or "{}") or {}
    for good, text in check(status, json.loads(tailscale("debug", "prefs")), served):
        report.say(bool(good), text)
    if report.problems:
        print("Fix these first. The phone test wasn't run.")
        return 1
    if served:
        raise NotTested("this Mac already shares something through Tailscale, and the test won't touch it")
    address = next(ip for ip in status["Self"]["TailscaleIPs"] if "." in ip)
    words = {port: f"{secrets.randbelow(9000) + 1000}" for port in (OPEN, SHUT)}
    servers = {}
    try:
        for port, word in words.items():
            servers[port] = page(word)
            tailscale("serve", "--bg", f"--tcp={port}", f"tcp://127.0.0.1:{servers[port].server_port}")
        if not phone_checks(address, words, servers, report):
            return 1
    finally:
        stop_sharing(servers)
    left = json.loads(tailscale("serve", "status", "--json") or "{}")
    report.say(not left, "the test page is gone")
    return report.exit_code()


# Shows one step at a time. Each step waits for Return, so the owner can stop and carry on later.
def setup() -> int:
    """Show the setup steps one at a time, after the owner agrees.

    Returns:
        0 when every step was shown, 3 when the owner said no or stopped early. Nothing is changed by this function.
    """
    if not explain.agree("tailscale", "Set this up now?"):
        print("Nothing was changed.")
        return 3
    steps = re.findall(r"^\d+\. \*\*.+?(?=^\d+\. \*\*|^Then run)", GUIDE.read_text(), re.M | re.S)
    try:
        for step in steps:
            input("\n" + step.replace("**", "").replace("`", "").strip() + "\nPress Return when done (Ctrl+C to stop): ")
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Run setup again to carry on.")
        return 3
    print("\nDone. Now test it. Pages exist only while the test runs.")
    return 0


# Anything the test can't judge becomes 'not tested' (3), never a pass.
def main() -> int:
    """Run setup or the test, and turn any problem into 'not tested'.

    Returns:
        The exit code: 0 passed, 1 failed, 3 not tested.

    Raises:
        SystemExit: When an unknown argument is given. The usage text is printed.
    """
    if sys.argv[1:] == ["setup"]:
        return setup()
    if sys.argv[1:]:
        sys.exit(__doc__.split("\n\nPurpose:")[0])
    if not sys.stdin.isatty():
        print("Not tested: the owner has to run this in Terminal.")
        return 3
    try:
        return test()
    except (NotTested, ValueError, KeyError, StopIteration) as error:
        print(f"Not tested: {error or 'Tailscale gave an unexpected answer'}")
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Nothing was recorded.")
    return 3


if __name__ == "__main__":
    sys.exit(main())
