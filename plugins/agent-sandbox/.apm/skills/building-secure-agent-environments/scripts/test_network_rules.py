#!/usr/bin/env python3
"""Join 1: test the network rules on the trial's running VM.

Everything must be blocked, then exactly one site allowed for one program, then blocked again.
The same site is then tried over HTTPS, to prove that OpenShell opens encrypted requests and checks them.
Every decision must also be in the log. Exit 0 means passed, 1 failed and 3 not tested.
It changes only the rule named below, and removes it at the end. Uses only the standard library.

Purpose:
    Checks the network rules of the trial VM through the pinned OpenShell command. It blocks everything,
    adds one rule that allows one site for one program, then checks that the site works, that other
    sites, programs, methods and addresses stay blocked, and that the log records each decision. It also tries
    a name lookup, an IPv6 address and, over HTTPS, a request that names a different site.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 scripts/test_network_rules.py

Key Input Dependencies:
    - scripts/trial_vm.py (imported as trial_vm): the trial's port, the pinned OpenShell archive and its checksum
    - A running trial VM named by VM ("trial1"), with OpenShell's gateway on the trial's port
    - The macOS route and ifconfig commands, to find the router and this Mac's address
    - The tar and perl programs, and network access to example.com and example.org for the probes
    - Python standard library only (re, select, ssl, subprocess, tarfile, tempfile and others)

Key Functions:
    OpenShell.__init__() - Unpack the pinned OpenShell command into a temporary folder and add the trial's gateway.
    OpenShell.run() - Run the OpenShell command and return whether it worked, with its output.
    OpenShell.gateway() - Run an OpenShell command against the trial's gateway.
    OpenShell.in_vm() - Run a shell command inside the VM and return its output.
    judge() - Return allowed, blocked, or None when the answer proves neither.
    since() - Keep only the log lines written after the test began.
    address() - Find one value in the output of a macOS command, or None.
    check_lookup() - Look up an unlisted name, and check that no outside address comes back.
    check_log() - Check that the log shows each decision.
    https() - Send one HTTPS request from the VM, and return who signed the certificate and the answer.
    check_https() - Check that OpenShell opens HTTPS, and refuses a hidden second site or a disallowed method.
    main() - Run every check and print one line for each.
"""
from __future__ import annotations

import os
import re
import select
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trial_vm  # noqa: E402
from report import Report  # noqa: E402

VM, RULE, SITE, OTHER = "trial1", "join1-one-site", "example.com", "example.org"
# A timeout or a network fault proves nothing. Only bash may use the allowed site, so bash alone must read the reply.
# After a 403 it reads on, because OpenShell marks its own refusals further down.
PROBE = r'''p(){ timeout 10 bash -c 'exec 3<>"/dev/tcp/$1/$2" || exit; printf "$3 / HTTP/1.1\r\nHost: %s\r\nContent-Length: 0\r\nConnection: close\r\n\r\n" "$1" >&3; IFS= read -r -t 8 l <&3; case "$l" in *" 403"*) while IFS= read -r -t 1 x <&3 || [ -n "$x" ]; do l="$l $x"; x=; done;; esac; echo "REPLY $l"' _ "$1" "$2" "$3" 2>&1 | tail -1; }; p '''
PERL = ("perl -MIO::Socket::INET -e '$s=IO::Socket::INET->new(PeerAddr=>\"%s\",PeerPort=>80,Timeout=>8) "
        "or do {print \"FAILED $!\"; exit}; print $s \"GET / HTTP/1.0\\r\\nHost: %s\\r\\n\\r\\n\"; local $/; $r=<$s>; $r=~s/[\\r\\n]+/ /g; print \"REPLY $r\"'" % (SITE, SITE))
SECRET_NAME = "made-up-secret.example.net"
# The VM has no program that speaks HTTPS, so Python on the Mac does the encrypting and perl in the VM only passes it on.
RELAY = r'''use IO::Socket::INET; $s=IO::Socket::INET->new(PeerAddr=>"%s",PeerPort=>443,Timeout=>8) or die "FAILED $!"; $|=1;
while(1){ $r=""; vec($r,0,1)=1 unless $e; vec($r,fileno($s),1)=1; last if select($o=$r,undef,undef,12)<1;
if(vec($o,0,1)){ sysread(STDIN,$b,16384) ? syswrite($s,$b) : ($e=1) } if(vec($o,fileno($s),1)){ sysread($s,$b,16384) or last; syswrite(STDOUT,$b) } }''' % SITE


class NotTested(Exception):
    """Something needed for the test is missing."""


# Its settings live in a temporary folder, so nothing it does is left on the owner's account.
class OpenShell:
    """Run the pinned OpenShell command from the owner's account, with its settings in a temporary folder."""

    # Raises NotTested before anything runs, so a missing trial can't look like a failed test.
    def __init__(self, folder: Path) -> None:
        """Unpack the pinned OpenShell command into the folder and add the trial's gateway.

        Args:
            folder: A temporary folder for the command and its settings.

        Raises:
            NotTested: When the trial isn't running, or the pinned command is missing or changed.
        """
        self.binary = folder / "openshell"
        name = next(n for n in trial_vm.FILES if n.startswith("openshell-aarch64"))
        if not trial_vm.port_open():
            raise NotTested("the trial isn't running. Run trial_vm.py trial first")
        if not trial_vm.verified(name):
            raise NotTested(f"{name} is missing or changed")
        with tarfile.open(trial_vm.SHARED / f"v{trial_vm.VERSION}" / name) as archive:
            self.binary.write_bytes(archive.extractfile("openshell").read())
        self.binary.chmod(0o700)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(folder),
                    **{f"XDG_{k}_HOME": f"{folder}/{k.lower()}" for k in ("CONFIG", "STATE", "DATA", "CACHE")}}
        self.run("gateway", "add", f"http://127.0.0.1:{trial_vm.PORT}", "--local", "--name", "trial")

    def run(self, *args: str) -> tuple[bool, str]:
        """Return (worked, output). A timeout didn't work.

        Args:
            *args: The OpenShell command words.

        Returns:
            A pair: True when the command exited with 0, and its output with spaces trimmed.
        """
        try:
            done = subprocess.run([str(self.binary), *args], env=self.env, timeout=90, text=True,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired:
            return False, "timed out"
        return done.returncode == 0, done.stdout.strip()

    def gateway(self, *args: str) -> tuple[bool, str]:
        """Run an OpenShell command against the trial's gateway.

        Args:
            *args: The OpenShell command words, after the gateway option.

        Returns:
            The same pair as run().
        """
        return self.run("--gateway", "trial", *args)

    def in_vm(self, command: str) -> str:
        """Run a shell command inside the VM and return its output.

        Args:
            command: The shell command to run inside the VM.

        Returns:
            The output, whether or not the command worked.
        """
        return self.gateway("sandbox", "exec", "-n", VM, "--", "bash", "-c", command)[1]


def judge(text: str) -> str | None:
    """Return allowed, blocked, or None when the answer proves neither.

    Args:
        text: Everything the VM printed for one probe.

    Returns:
        "allowed" for a 2xx or 3xx answer, "blocked" for Permission denied or a 403 that OpenShell itself made,
        or None when unclear. The site can answer 403 too, and that isn't a block.
    """
    reply = re.search(r"REPLY HTTP/1\.[01] (\d+)", text)  # a reply can arrive as several lines, so read all of it
    if reply:
        ours = '"error":"policy_denied"' in text or '"error":"request_authority_mismatch"' in text or "X-OpenShell-Policy" in text
        return "blocked" if reply[1] == "403" and ours else "allowed" if reply[1][0] in "23" else None
    return "blocked" if text.strip().endswith("Permission denied") else None


def since(began: int, log: str) -> str:
    """Keep only the log lines written after this test began.

    Args:
        began: The start time of this test, in seconds since 1970.
        log: The log text from OpenShell.

    Returns:
        The log lines whose leading timestamp is at or after began, joined by new lines.
    """
    return "\n".join(line for line in log.splitlines()
                     if (stamp := re.match(r"\[(\d+)", line)) and int(stamp.group(1)) >= began)


def address(command: list[str], pattern: str) -> str | None:
    """Find one value in the output of a macOS command, or None.

    Args:
        command: The macOS command and its arguments, such as route or ifconfig.
        pattern: A regular expression with one group around the value to find.

    Returns:
        The first matching value, or None when nothing matches.
    """
    found = re.search(pattern, trial_vm.output(*command))
    return found.group(1) if found else None


# OpenShell answers every lookup itself, with a made-up address. Only the log shows that it refused the name.
def check_lookup(shell: OpenShell, report: Report) -> None:
    """Look up a name no rule allows, as an agent hiding data in a name would, and check that no outside address comes back.

    Args:
        shell: The OpenShell wrapper for the trial.
        report: Where the results go.
    """
    text = shell.in_vm(f"getent hosts {SECRET_NAME}")
    found = re.findall(r"^([\da-f.:]+)\s", text, re.M)
    ours = all(re.match(r"198\.1[89]\.", ip) for ip in found)  # a range that isn't used on the internet
    report.say(ours if found else None, "a name that isn't allowed gets no outside address"
               if ours and found else f"looking up a name that isn't allowed, no clear answer: {text[-150:]!r}")


def check_log(shell: OpenShell, began: int, wanted: list[str], report: Report) -> None:
    """Check that the log shows each decision. It runs about a second behind, so wait for it.

    Args:
        shell: The OpenShell wrapper for the trial.
        began: When this test began, in seconds since 1970. Older lines are ignored.
        wanted: One pattern for each line that must be there.
        report: Where the results go.
    """
    for _ in range(10):
        log = since(began, shell.gateway("logs", VM, "--since", "3m", "-n", "1000")[1])
        missing = [w for w in wanted if not re.search(w, log)]
        if not missing:
            break
        time.sleep(1)
    report.say(not missing, "the log shows each decision" if not missing else f"missing from the log: {missing}")


# Python's ssl module works on memory here. Each round hands its bytes to the VM and reads what comes back.
def https(shell: OpenShell, authority: str, host: str, method: str = "GET") -> tuple[str, str]:
    """Send one HTTPS request to the allowed site from the VM.

    Args:
        shell: The OpenShell wrapper for the trial.
        authority: OpenShell's own certificate, as text. Only a certificate it signed is accepted.
        host: The site to name inside the encrypted request.
        method: The HTTP method.

    Returns:
        The name of whoever signed the certificate, and the start of the answer. Both are empty when it didn't connect.
    """
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    session = ssl.create_default_context(cadata=authority).wrap_bio(incoming, outgoing, server_hostname=SITE)
    relay = subprocess.Popen([str(shell.binary), "--gateway", "trial", "sandbox", "exec", "-n", VM, "--", "perl", "-e", RELAY],
                             env=shell.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    request = f"{method} / HTTP/1.1\r\nHost: {host}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()
    deadline, signer, answer = time.time() + 20, "", b""
    try:
        while b"\r\n\r\n" not in answer or b'"error"' not in answer and b" 403 " in answer:
            try:
                if not signer:
                    session.do_handshake()
                    signer = dict(part[0] for part in session.getpeercert()["issuer"]).get("commonName", "")
                    session.write(request)
                answer += session.read(4096)
            except ssl.SSLWantReadError:
                relay.stdin.write(outgoing.read())
                relay.stdin.flush()
                if not select.select([relay.stdout], [], [], max(0, deadline - time.time()))[0]:
                    break
                data = os.read(relay.stdout.fileno(), 65536)
                if not data:
                    break
                incoming.write(data)
    except (ssl.SSLError, OSError):
        pass
    finally:
        relay.kill()
        relay.communicate()
    return signer, answer.decode(errors="replace")


# perl stands in for the agent here, so the rule names perl. The caller removes the rule.
def check_https(shell: OpenShell, report: Report) -> None:
    """Check that OpenShell opens HTTPS requests, so it can refuse a hidden second site or a disallowed method.

    Args:
        shell: The OpenShell wrapper for the trial.
        report: Where the results go.

    Raises:
        NotTested: When the rule isn't accepted.
    """
    authority = shell.in_vm("cat /run/openshell-supervisor-ca/material/ca.crt")
    added, text = shell.gateway("policy", "update", VM, "--rule-name", RULE, "--binary", "/usr/bin/perl",
                                "--add-endpoint", f"{SITE}:443:read-only:rest:enforce", "--wait")
    if not added or "BEGIN CERTIFICATE" not in authority:
        raise NotTested(f"HTTPS: the rule wasn't accepted, or OpenShell's certificate wasn't found: {text[-200:]}")
    for want, label, host, method in (("allowed", f"HTTPS to {SITE}, opened and checked by OpenShell", SITE, "GET"),
                                      ("blocked", f"HTTPS to {SITE} that asks for {OTHER} inside", OTHER, "GET"),
                                      ("blocked", f"sending data to {SITE} over HTTPS", SITE, "POST")):
        signer, answer = https(shell, authority, host, method)
        got = judge("REPLY " + answer)
        report.say(None if got is None or not signer else got == want, f"{label}: {got or 'no clear answer: ' + repr(answer[-150:])}")


# Exit codes: 1 if any check failed, 3 if any was not tested, 0 if all passed.
def main() -> int:
    """Run every check and print one line for each.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    report = Report()
    say = report.say

    def expect(want: str, label: str, command: str) -> None:
        """Run one probe inside the VM and check that its answer is the one wanted.

        Args:
            want: "allowed" or "blocked", the answer the probe must give.
            label: What the probe was about, for the printed line.
            command: The shell command to run inside the VM.
        """
        text = shell.in_vm(command)
        got = judge(text)
        say(None if got is None else got == want, f"{label}: {got or 'no clear answer: ' + text[-120:]}")

    began = int(time.time())  # ignore log lines from earlier runs
    router = address(["route", "-n", "get", "default"], r"gateway: ([\d.]+)")
    card = address(["route", "-n", "get", "default"], r"interface: (\w+)")
    mac = address(["ifconfig", card], r"inet ([\d.]+)") if card else None
    with tempfile.TemporaryDirectory(prefix="join1-") as tmp:
        try:
            shell = OpenShell(Path(tmp))
            if not shell.gateway("sandbox", "exec", "-n", VM, "--", "true")[0]:
                raise NotTested(f"the VM {VM} isn't answering")
            if RULE in shell.gateway("policy", "get", VM, "--full")[1]:
                shell.gateway("policy", "update", VM, "--remove-rule", RULE, "--wait")
            expect("blocked", f"no rules yet, {SITE}", PROBE + f"{SITE} 80 GET")
            try:
                added, text = shell.gateway("policy", "update", VM, "--rule-name", RULE, "--binary", "/usr/bin/bash",
                                            "--add-endpoint", f"{SITE}:80:read-only:rest:enforce", "--wait")
                if not added:
                    raise NotTested(f"the rule wasn't accepted: {text[-200:]}")
                expect("allowed", f"the one allowed site, {SITE}", PROBE + f"{SITE} 80 GET")
                expect("blocked", "sending data to the allowed site", PROBE + f"{SITE} 80 POST")
                expect("blocked", "another program using the allowed site", PERL)
                expect("blocked", f"another site, {OTHER}", PROBE + f"{OTHER} 80 GET")
                expect("blocked", "an internet address without a name", PROBE + "1.1.1.1 443 GET")
                expect("blocked", "an IPv6 address", PROBE + "2606:4700:4700::1111 443 GET")
                check_lookup(shell, report)
                for label, host, port in (("your router", router, 80), ("the rest of this Mac", mac, trial_vm.PORT)):
                    if host:
                        expect("blocked", label, PROBE + f"{host} {port} GET")
                    else:
                        say(None, f"{label}: couldn't find its address")
                wanted = [rf"ALLOWED .*bash.* -> {SITE}:80 ", r"DENIED POST ", rf"DENIED .*perl.* -> {SITE}:80 ",
                          rf"DENIED .* -> {OTHER}:80 ", r"DENIED .* -> 1\.1\.1\.1:443 "]
                wanted += [rf"DENIED .* -> {re.escape(h)}:" for h in (router, mac) if h]
                wanted += [r"DENIED .*2606:4700:4700::1111", rf"DENIED {re.escape(SECRET_NAME)} \[reason:policy_dns_ineligible"]
                shell.gateway("policy", "update", VM, "--remove-rule", RULE, "--wait")
                check_https(shell, report)
                wanted += [rf"ALLOWED GET https://{SITE}/", r"DENIED GET .*request_authority_mismatch", rf"DENIED POST https://{SITE}/"]
                check_log(shell, began, wanted, report)
            finally:
                shell.gateway("policy", "update", VM, "--remove-rule", RULE, "--wait")
            expect("blocked", f"rule removed again, {SITE}", PROBE + f"{SITE} 80 GET")
        except NotTested as error:
            say(None, str(error))
    return report.exit_code()


if __name__ == "__main__":
    os.chdir("/")
    sys.exit(main())
