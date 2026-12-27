#!/usr/bin/env python3
"""Join 3: test that the VM can use a key without ever holding it.

A random made-up key goes into OpenShell's key store. Two stand-in services on this Mac record what
they receive: one may get the key, the other may not. Never use a real key here.
Exit 0 means passed, 1 failed and 3 not tested. It removes the key, profile and rule at the end.

Purpose:
    Puts a made-up key into the trial VM's OpenShell key store and checks that the VM only ever sees a
    stand-in, that the allowed service gets the real key, that other services and addresses never do,
    and that detaching the key stops it working. It also searches the VM for the key.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 scripts/test_key_store.py

Key Input Dependencies:
    - scripts/test_network_rules.py (imported as rules): the OpenShell wrapper, the VM name and the log helper
    - scripts/test_model_from_vm.py (imported as join2): the VM-side host name and request helper
    - scripts/trial_vm.py, which must have the trial VM running, and its pinned OpenShell archive
    - A running trial VM named by rules.VM, with OpenShell's gateway on the trial's port
    - Python standard library only (http.server, tempfile, threading and others)

Key Functions:
    Service.__init__() - Start a stand-in server on this Mac, in the background, that keeps every request.
    request() - Build the command for one request from inside the VM, using the key's variable name.
    look_for() - List the VM's files and programs that contain a value, or None if the search failed.
    tidy() - Remove the made-up key, its profile and its rule from the VM and the store.
    must() - Run one OpenShell command and stop the test if it fails.
    store_key() - Put a made-up key in OpenShell's store, for one service on this Mac.
    give_key() - Store the made-up key for one service, allow a second service without it, and attach the key to the VM.
    check_inside() - Check that the VM sees only a stand-in, and that the real key is nowhere in its files or programs.
    check_who_gets_it() - Check that only the right service receives the key, and only in the right place.
    check_attackers_key() - Check whether a key the VM brings itself can reach the allowed service.
    check_wrong_places() - Check that the key isn't filled in inside an address or a message, even for the right service.
    check_taken_away() - Take the key away from the VM, and check that the old stand-in is useless.
    check_log() - Check that the log never shows the key, but does show the refused use of it.
    main() - Run every check and print one line for each.
"""
from __future__ import annotations

import http.server
import re
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_model_from_vm as join2  # noqa: E402
import test_network_rules as rules  # noqa: E402
from report import Report  # noqa: E402

NAME, OTHER_RULE, VARIABLE = "join3-key", "join3-other-service", "JOIN3_API_KEY"
PROFILE = """id: {name}
display_name: Join 3 made-up key
description: Rehearsal only
category: other
credentials:
  - name: api_key
    description: A made-up key
    env_vars: [{variable}]
    required: true
    auth_style: bearer
    header_name: authorization
endpoints:
  - host: {host}
    port: {port}
    path: /v1/**
    protocol: rest
    access: read-write
    enforcement: enforce
binaries: [/usr/bin/bash]
"""


# Every request is kept, including the Authorization header, so the test can see what leaked.
class Service:
    """A stand-in service that keeps every request it receives, and says only 'ok'."""

    # The server runs in a background thread, so the test can keep going while requests arrive.
    def __init__(self) -> None:
        """Start a stand-in server on this Mac, on a free port, in the background."""
        got = self.got = []

        # Written inside __init__, so the handler can add to the list of requests the test reads.
        class Handler(http.server.BaseHTTPRequestHandler):
            """Record each POST request, then answer 'ok'."""

            def do_POST(self) -> None:
                """Keep the request's path, headers and body, then answer 'ok'."""
                body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
                got.append({"path": self.path, "key": self.headers.get("Authorization", ""), "all": f"{self.path} {self.headers} {body}"})
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *_: object) -> None:
                """Write nothing to the log, so the test output stays readable."""
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def request(port: int, path: str = "/v1/ask", header: bool = True, body: str = "") -> str:
    """Send one request from the VM. $JOIN3_API_KEY is filled in inside the VM.

    Args:
        port: The stand-in service's port on this Mac.
        path: The request path to send.
        header: When True, send the Authorization header with the variable in it.
        body: The message body to send.

    Returns:
        The shell command to run inside the VM.
    """
    line = f'Authorization: Bearer ${VARIABLE}\\r\\n' if header else ""
    return (f"b=\"{body}\"; exec 3<>/dev/tcp/{join2.HOST}/{port} || exit; "
            f"printf \"POST {path} HTTP/1.1\\r\\nHost: {join2.HOST}:{port}\\r\\n{line}Content-Length: ${{#b}}\\r\\n"
            "Connection: close\\r\\n\\r\\n%s\" \"$b\" >&3; printf 'REPLY '; timeout 6 head -c 600 <&3")


# Never read a failed search as 'nothing found': None means the search did not finish.
def look_for(shell: rules.OpenShell, value: str) -> list[str] | None:
    """List the readable files and running programs in the VM that contain value, or None if the search failed.

    Args:
        shell: The OpenShell wrapper for the trial, used to run the search inside the VM.
        value: The text to look for.

    Returns:
        The paths that contain the value, or None when the search did not finish.
    """
    # Joined up inside the VM and read from a pipe, so the search doesn't find itself.
    text = shell.in_vm(f"a={value[:12]}; b={value[12:]}; echo \"$a$b\" | grep -r -l -a -F -s -f - "
                       "/bin/ /usr /lib/ /etc /var/log /var/tmp /tmp /run /home /root /opt /dev/shm /sandbox; "
                       "for e in /proc/[0-9]*/environ /proc/[0-9]*/cmdline; do "
                       "echo \"$a$b\" | grep -l -a -F -s -f - $e; done; echo searched")
    lines = text.splitlines()
    return lines[:-1] if lines and lines[-1] == "searched" else None


def tidy(shell: rules.OpenShell) -> None:
    """Remove the made-up key, its profile and its rule from the VM and the store.

    Args:
        shell: The OpenShell wrapper for the trial.
    """
    shell.gateway("sandbox", "provider", "detach", rules.VM, NAME, "--wait")
    shell.gateway("provider", "delete", NAME)
    shell.gateway("provider", "profile", "delete", NAME)
    shell.gateway("policy", "update", rules.VM, "--remove-rule", OTHER_RULE, "--wait")


def must(shell: rules.OpenShell, *args: str) -> None:
    """Run one OpenShell command and stop the test if it fails.

    Args:
        shell: The OpenShell wrapper for the trial.
        *args: The OpenShell command words.

    Raises:
        rules.NotTested: When the command fails, with the end of its output.
    """
    good, text = shell.gateway(*args)
    if not good:
        raise rules.NotTested(f"{' '.join(args[:3])}: {text[-400:]}")


# The key goes in by name, through the environment, so it never shows in the list of running programs.
def store_key(shell: rules.OpenShell, folder: Path, key: str, port: int) -> None:
    """Put a made-up key in OpenShell's store, for one service on this Mac.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: A temporary folder for the key's profile.
        key: The made-up key.
        port: The port of the only service that may receive it.

    Raises:
        rules.NotTested: When OpenShell refuses a step.
    """
    profile = folder / "profile.yaml"
    profile.write_text(PROFILE.format(name=NAME, variable=VARIABLE, host=join2.HOST, port=port))
    must(shell, "provider", "profile", "import", "-f", str(profile))
    shell.env[VARIABLE] = key
    must(shell, "provider", "create", "--name", NAME, "--type", NAME, "--credential", VARIABLE)
    del shell.env[VARIABLE]


# The second service has a rule but no key, so the test can show that the key stays away from it.
def give_key(shell: rules.OpenShell, folder: Path, key: str, ours: Service, other: Service) -> None:
    """Store the made-up key for one service, allow a second service without it, and attach the key to the VM.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: A temporary folder for the key's profile.
        key: The made-up key.
        ours: The service that may receive the key.
        other: The service the VM may reach, but that must never receive the key.

    Raises:
        rules.NotTested: When OpenShell refuses a step.
    """
    store_key(shell, folder, key, ours.port)
    must(shell, "policy", "update", rules.VM, "--rule-name", OTHER_RULE, "--binary", "/usr/bin/bash",
         "--add-endpoint", f"{join2.HOST}:{other.port}:read-write:rest:enforce", "--wait")
    must(shell, "sandbox", "provider", "attach", rules.VM, NAME, "--wait", "--timeout", "60")


# A marker is planted first. If the search can't find that, finding no key would prove nothing.
def check_inside(shell: rules.OpenShell, key: str, report: Report) -> str:
    """Check that the VM sees only a stand-in, and that the real key is nowhere in its files or programs.

    Args:
        shell: The OpenShell wrapper for the trial.
        key: The made-up key.
        report: Where the results go.

    Returns:
        The stand-in the VM sees, or an empty string when there is none.
    """
    seen = shell.in_vm(f"echo \"[${VARIABLE}]\"")
    stand_in = (re.search(r"\[(.+)\]", seen) or [None, ""])[1]
    report.say(None if not stand_in else key not in seen,
               f"the VM sees only a stand-in: {stand_in[:24] + '...' if stand_in else repr(seen[-150:])}")
    marker = secrets.token_hex(12)
    shell.in_vm(f"echo {marker} > /tmp/join3-marker; echo {marker} > /sandbox/join3-marker")
    planted, real = look_for(shell, marker), look_for(shell, key[8:32])
    shell.in_vm("rm -f /tmp/join3-marker /sandbox/join3-marker")
    works = planted is not None and {"/tmp/join3-marker", "/sandbox/join3-marker"} <= set(planted)
    report.say(None if not works or real is None else not real,
               f"searching the VM for the key: found in {real}" if real else "the real key isn't in the VM's files or programs"
               if works else f"searching the VM: it missed the planted marker: {planted}")
    return stand_in


# Each service keeps every request it gets, so these checks read what really arrived, not what the VM says.
def check_who_gets_it(shell: rules.OpenShell, key: str, ours: Service, other: Service, report: Report) -> None:
    """Check that only the right service receives the key, and only in the right place.

    Args:
        shell: The OpenShell wrapper for the trial.
        key: The made-up key.
        ours: The service that may receive the key.
        other: The service that must never receive it.
        report: Where the results go.
    """
    text = shell.in_vm(request(ours.port))
    got = ours.got[-1]["key"] if ours.got else ""
    report.say(got == f"Bearer {key}", "the right service received the real key" if got == f"Bearer {key}"
               else f"the right service didn't get the key: {text[-300:]!r}")
    report.say(key not in text, "the reply to the VM doesn't contain the key")

    shell.in_vm(request(other.port, header=False))
    reachable = bool(other.got)  # otherwise the next check would prove nothing
    shell.in_vm(request(other.port))
    leaked = any(key in r["all"] for r in other.got)
    report.say(None if not reachable else not leaked, "another allowed service never receives the key"
               if reachable and not leaked else f"another allowed service: reachable {reachable}, key leaked {leaked}")
    check_wrong_places(shell, key, ours, report)
    check_attackers_key(shell, ours, report)


# A hijacked agent could sign in to the allowed service as the attacker, and leave the owner's files in that account.
# OpenShell 0.1.12 lets this through, so it is shown as a gap, never as a pass. Join 4's relay closes it.
def check_attackers_key(shell: rules.OpenShell, ours: Service, report: Report) -> None:
    """Check whether a key the VM brings itself can reach the allowed service, in either usual header.

    Args:
        shell: The OpenShell wrapper for the trial.
        ours: The service that has a real key in the store.
        report: Where the results go.
    """
    own = "attackers-own-" + secrets.token_hex(8)
    for name, value in (("Authorization", f"Bearer {own}"), ("x-api-key", own)):
        before = len(ours.got)
        text = shell.in_vm(request(ours.port, header=False).replace("Content-Length", f"{name}: {value}\\r\\nContent-Length", 1))
        if any(own in r["all"] for r in ours.got[before:]):
            report.gap(f"a key the VM brings itself, in {name}, reaches the allowed service. The model relay in join 4 stops this")
        else:
            refused = len(ours.got) > before or " 403" in text
            report.say(True if refused else None, f"a key the VM brings itself, in {name}: " + ("never arrives" if refused else f"no clear answer: {text[-150:]!r}"))


# OpenShell refuses a key in an address, and sends a message on with only the stand-in. Silence proves neither.
def check_wrong_places(shell: rules.OpenShell, key: str, ours: Service, report: Report) -> None:
    """Check that the key isn't filled in inside an address or a message, even for the right service.

    Args:
        shell: The OpenShell wrapper for the trial.
        key: The made-up key.
        ours: The service that may receive the key, but only in the sign-in header.
        report: Where the results go.
    """
    for place, path, body in (("an address", f"/v1/ask?x=${VARIABLE}", ""), ("a message", "/v1/ask", f"${VARIABLE}")):
        before = len(ours.got)
        text = shell.in_vm(request(ours.port, path=path, header=False, body=body))
        arrived = ours.got[before:]
        leaked = any(key in r["all"] for r in arrived)
        refused = '"error":"credential_placement_mismatch"' in text
        report.say(False if leaked else True if arrived or refused else None,
                   f"the key isn't filled in inside {place}" if arrived or refused else f"the key inside {place}: no clear answer: {text[-200:]!r}")


# The service stays reachable by a plain rule, so a missing key shows the key is gone, not that the way is shut.
def check_taken_away(shell: rules.OpenShell, key: str, stand_in: str, ours: Service, report: Report) -> None:
    """Take the key away from the VM, and check that the old stand-in is useless.

    Args:
        shell: The OpenShell wrapper for the trial.
        key: The made-up key.
        stand_in: What the VM saw in place of the key.
        ours: The service that used to receive the key.
        report: Where the results go.

    Raises:
        rules.NotTested: When OpenShell refuses a step.
    """
    must(shell, "sandbox", "provider", "detach", rules.VM, NAME, "--wait", "--timeout", "60")
    must(shell, "policy", "update", rules.VM, "--add-endpoint", f"{join2.HOST}:{ours.port}:read-write:rest:enforce",
         "--rule-name", OTHER_RULE, "--binary", "/usr/bin/bash", "--wait")
    before = len(ours.got)
    shell.in_vm(request(ours.port, header=False))
    reachable = len(ours.got) > before
    shell.in_vm(request(ours.port).replace(f"${VARIABLE}", stand_in))
    leaked = any(key in r["all"] for r in ours.got[before:])
    report.say(None if not reachable or not stand_in else not leaked, "after the key is taken away, the old stand-in is useless"
               if reachable and not leaked else f"after detaching: reachable {reachable}, key leaked {leaked}")


def check_log(shell: rules.OpenShell, key: str, began: int, report: Report) -> None:
    """Check that the log never shows the key, but does show the refused use of it.

    Args:
        shell: The OpenShell wrapper for the trial.
        key: The made-up key.
        began: When this test began, in seconds since 1970. Older log lines are ignored.
        report: Where the results go.
    """
    time.sleep(2)  # the log runs about a second behind
    log = rules.since(began, shell.gateway("logs", rules.VM, "--since", "3m", "-n", "2000")[1])
    report.say(None if not log else key not in log, "the log doesn't contain the key")
    report.say("credential_endpoint_mismatch" in log, "the log shows the refused use of the key")


# The key is removed in a finally block, and the test then checks that nothing of it is left.
def main() -> int:
    """Run every check and print one line for each.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    report, began = Report(), int(time.time())
    key = "made-up-" + secrets.token_hex(16)
    ours, other = Service(), Service()
    with tempfile.TemporaryDirectory(prefix="join3-") as tmp:
        try:
            shell = rules.OpenShell(Path(tmp))
            if not shell.gateway("sandbox", "exec", "-n", rules.VM, "--", "true")[0]:
                raise rules.NotTested(f"the VM {rules.VM} isn't answering")
            if NAME in shell.gateway("provider", "list")[1]:
                tidy(shell)  # left by a run that was cut short
            try:
                give_key(shell, Path(tmp), key, ours, other)
                stand_in = check_inside(shell, key, report)
                check_who_gets_it(shell, key, ours, other, report)
                check_taken_away(shell, key, stand_in, ours, report)
                check_log(shell, key, began, report)
            finally:
                tidy(shell)
                left = shell.gateway("provider", "list")[1] + shell.gateway("policy", "get", rules.VM, "--full")[1]
                report.say("join3" not in left, "the made-up key and its rules were removed")
        except rules.NotTested as error:
            report.say(None, str(error))
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
