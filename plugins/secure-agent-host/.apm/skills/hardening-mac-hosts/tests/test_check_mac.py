#!/usr/bin/env python3
"""The Mac check must notice a service that only the home network can reach. Changes nothing.

Purpose:
    Runs check_mac.sh with a pretend netstat, and checks how it reports open and unknown ports.
    The script's other checks read this Mac as usual, and their results are ignored.

Usage Examples:
    python3 tests/test_check_mac.py                 run these tests alone
    python3 -m unittest discover -s tests           run every test in this skill

Key Input Dependencies:
    - scripts/check_mac.sh, bash, and a Mac. On other systems the tests are skipped
    - Python standard library only

Key Functions:
    CheckMacTest.line() - Run the script with a pretend netstat, and return its line about one check.
    CheckMacTest.test_an_unreadable_firewall_or_key_is_not_a_pass() - Checks that a failed read shows ?, never PASS.
    CheckMacTest.test_ports() - Checks open, closed and unknown ports.
    CheckMacTest.report() - Run the script with pretend tools and return everything it prints.
    CheckMacTest.test_a_tool_that_fails_is_not_a_pass() - Checks each line when its tool fails, says yes, or says no.
    CheckMacTest.test_partial_sip_decrypting_filevault_and_delayed_lock_are_caught() - Checks partial SIP, decrypting FileVault, delayed lock, and local LLM firewall rules are flagged TO DO.
    CheckMacTest.test_a_program_on_one_network_address_is_listed() - Checks which listening programs are listed.
    CheckMacTest.test_extra_ports() - Checks ports named by the owner, and wrong port numbers.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_mac.sh"


# The pretend netstat comes first on the PATH, and the home folder is empty, so no real key is read.
@unittest.skipUnless(sys.platform == "darwin", "needs a Mac")
class CheckMacTest(unittest.TestCase):
    """How check_mac.sh reports listening ports."""

    def line(self, listening: str, name: str = "Remote Login", *ports: str) -> str:
        """Run the script with a pretend netstat, and return its line about one check.

        Args:
            listening: What netstat prints.
            name: Words in the line to return.
            ports: Extra ports to check.

        Returns:
            The first line that contains the name.
        """
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder, "netstat")
            fake.write_text(f"#!/bin/sh\necho '{listening}'\n")
            fake.chmod(0o755)
            env = {**os.environ, "PATH": f"{folder}:{os.environ['PATH']}", "HOME": folder}
            text = subprocess.run(["bash", str(SCRIPT), *ports], env=env, capture_output=True, text=True).stdout
        return next(line for line in text.splitlines() if name in line)

    def test_ports(self) -> None:
        """Checks open, closed and unknown ports. 192.0.2.5 is an address reserved for examples."""
        for listening, start in (("tcp4 0 0 192.0.2.5.22 *.* LISTEN", "TO DO"), ("tcp4 0 0 *.22 *.* LISTEN", "TO DO"),
                                 ("tcp4 0 0 *.8022 *.* LISTEN", "PASS"), ("", "?")):
            self.assertTrue(self.line(listening).startswith(start), listening)

    def test_an_unreadable_firewall_or_key_is_not_a_pass(self) -> None:
        """Checks that a missing firewall tool and an unreadable SSH file show ?, and never PASS."""
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder, "check.sh")
            script.write_text(SCRIPT.read_text().replace("FW=/usr/libexec/ApplicationFirewall/socketfilterfw", "FW=/nonexistent/tool"))
            Path(folder, ".ssh").mkdir()
            Path(folder, ".ssh", "id_madeup").touch(mode=0o000)
            text = subprocess.run(["bash", str(script)], env={**os.environ, "HOME": folder}, capture_output=True, text=True).stdout
        for name in ("Script tools", "SSH file id_madeup"):
            self.assertTrue(next(line for line in text.splitlines() if name in line).startswith("?"), name)
        self.assertNotIn("No SSH private keys", text)

    # Every tool the script calls can be replaced here, so a failure can be tried without breaking the Mac's own.
    def report(self, tools: dict[str, str], key: str = "", firewall: str = "") -> str:
        """Run the script with pretend tools and return everything it prints.

        Args:
            tools: The shell text of each pretend tool, by name.
            key: The text of a made-up key file in a folder inside .ssh, or nothing for no key.
            firewall: The shell text of a pretend firewall tool, or nothing to use the Mac's own.

        Returns:
            The script's output.
        """
        with tempfile.TemporaryDirectory() as folder:
            for name, body in {**tools, "firewall": firewall or "exit 1"}.items():
                Path(folder, name).write_text("#!/bin/sh\n" + body + "\n")
                Path(folder, name).chmod(0o755)
            if key:
                Path(folder, ".ssh", "work").mkdir(parents=True)
                Path(folder, ".ssh", "work", "id_madeup").write_text(key)
            script = Path(folder, "check.sh")
            script.write_text(SCRIPT.read_text().replace("FW=/usr/libexec/ApplicationFirewall/socketfilterfw", f"FW={folder}/firewall"))
            env = {**os.environ, "PATH": f"{folder}:{os.environ['PATH']}", "HOME": folder}
            return subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True).stdout

    # Each row is one pretend tool, words in the line it affects, and how that line must start.
    def test_a_tool_that_fails_is_not_a_pass(self) -> None:
        """Checks the admin, passphrase and signed-app lines when their tool fails, says yes, or says no."""
        key = "-----BEGIN MADE-UP PRIVATE KEY-----\n"
        for tools, firewall, words, start in (
                ({"id": "exit 1"}, "", "not an admin", "?"), ({"id": "echo staff admin"}, "", "not an admin", "TO DO"),
                ({"id": "echo staff"}, "", "not an admin", "PASS"),
                ({"ssh-keygen": "exit 1"}, "", "key id_madeup", "?"), ({"ssh-keygen": "exit 0"}, "", "key id_madeup", "TO DO"),
                ({"ssh-keygen": "echo 'incorrect passphrase supplied' >&2; exit 1"}, "", "key id_madeup", "PASS"),
                ({}, "exit 1", "Downloaded apps", "?"), ({}, "echo Automatically allow downloaded signed software ENABLED.", "Downloaded apps", "TO DO"),
                ({}, "echo Automatically allow downloaded signed software DISABLED.", "Downloaded apps", "PASS")):
            with self.subTest(tools=tools, firewall=firewall):
                line = next(x for x in self.report(tools, key, firewall).splitlines() if words in x)
                self.assertTrue(line.startswith(start), line)

    # Partial or degraded states must never match the good pattern first and report PASS.
    def test_partial_sip_decrypting_filevault_and_delayed_lock_are_caught(self) -> None:
        """Checks partial SIP, decrypting FileVault, delayed lock, and local LLM firewall rules are flagged TO DO."""
        cases = (
            ({"csrutil": "echo 'System Integrity Protection status: enabled (Custom Configuration).'; echo 'Filesystem Protections: disabled'"}, "", "SIP", "TO DO"),
            ({"fdesetup": "echo 'FileVault is On.'; echo 'Decryption in progress: Percent completed = 10'"}, "", "FileVault", "TO DO"),
            ({"sysadminctl": "echo 'screenLock delay is 5 minutes' >&2"}, "", "Screen locks", "TO DO"),
            ({}, "printf 'ALF: total number of apps = 1\\nTotal number of apps = 1\\n1 : /opt/homebrew/bin/ollama\\n\\t(Allow incoming connections)\\n'", "Script tools", "TO DO"),
        )
        for tools, firewall, words, start in cases:
            with self.subTest(words=words):
                line = next(x for x in self.report(tools, "", firewall).splitlines() if words in x)
                self.assertTrue(line.startswith(start), line)

    def test_a_program_on_one_network_address_is_listed(self) -> None:
        """Checks that a program listening on one home network address is listed, and one inside the Mac isn't."""
        rows = "echo COMMAND; echo 'a 1 me 3u IPv4 0x1 0t0 TCP 192.0.2.5:8001 (LISTEN)'; echo 'b 1 me 3u IPv4 0x1 0t0 TCP 127.0.0.1:8002 (LISTEN)'; echo 'c 1 me 3u IPv6 0x1 0t0 TCP [::1]:8003 (LISTEN)'; echo 'd 1 me 3u IPv4 0x1 0t0 TCP *:8004 (LISTEN)'"
        text = self.report({"lsof": rows})
        self.assertEqual([port in text for port in ("port 8001", "port 8002", "port 8003", "port 8004")], [True, False, False, True])

    def test_extra_ports(self) -> None:
        """Checks ports named by the owner, and wrong port numbers."""
        listening = "tcp4 0 0 127.0.0.1.9333 *.* LISTEN"
        self.assertTrue(self.line(listening, "Port 9333", "9333", "9223").startswith("TO DO"))
        self.assertTrue(self.line(listening, "Port 9223", "9333", "9223").startswith("PASS"))
        for bad_port in ("93x3", "0", "00022", "70000"):
            self.assertTrue(self.line(listening, "Not a port", bad_port), bad_port)


if __name__ == "__main__":
    unittest.main()
