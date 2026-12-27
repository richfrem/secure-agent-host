"""Test the trial's logic with a fake OpenShell. No VM, network or test account is used.

Purpose:
    Runs the trial script's checks against fake OpenShell programs in a temporary folder. It proves
    that a working trial passes, that wrong limits, networks, checksums and crashes are reported as
    failures, and that the account and cleanup steps behave safely.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments && python3 -m unittest discover -s tests
    python3 -m unittest tests/test_trial_vm.py

Key Input Dependencies:
    - scripts/trial_vm.py, loaded by path and run in-process with its paths and functions patched
    - Python standard library only; the tests do not start a VM, use the network or touch the test account

Key Functions:
    TrialTest.run_trial() - Runs the whole trial once with fake programs and returns (exit code, results text).
    TrialTest.test_success() - Proves a fully working fake trial exits 0 with no failure lines.
    TrialTest.test_wrong_limit_and_network_are_reported() - Proves a wrong processor limit and an extra network card are reported as failures.
    TrialTest.test_a_way_out_is_reported() - Proves a route out, a direct internet link, or no answer is reported.
    TrialTest.test_no_answer_is_not_tested() - Proves a check with no answer is marked NOT TESTED, not passed.
    TrialTest.test_failed_vm_stops_the_trial() - Proves a VM that fails to start stops every later step.
    TrialTest.test_changed_download_is_refused() - Proves a file with a changed checksum is refused.
    TrialTest.test_create_account() - Proves the account is only created after a yes, and never as an administrator.
    TrialTest.test_a_busy_port() - Proves the port may be used by this trial, and by nothing else.
    TrialTest.test_refuses_other_accounts() - Proves the test account's part refuses to run for any other account.
"""
from __future__ import annotations

import getpass
import hashlib
import importlib.util
import io
import re
import socket
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "scripts" / "trial_vm.py"

GATEWAY = """#!/bin/sh
[ "$1" = generate-certs ] && exit 0
exec /usr/bin/python3 -c 'import socket,time
s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(("127.0.0.1",PORT)); s.listen(9)
while True: time.sleep(1)' "$@"
"""
CLI = """#!/bin/sh
case "$*" in
  *uname*) echo "Linux 6.12";;
  *nproc*) echo CPUS;;
  *meminfo*) echo "MemTotal:  2000000 kB";;
  *net/dev*) printf 'Inter-| Receive\\n lo: 1 2\\ndummy0: 0 0\\nNET---\\nIface Destination\\nROUTE---\\nDIRECT\\n';;
  *"cat /sandbox/trial-note"*) echo kept;;
  *"sandbox create"*) exit CREATE;;
esac
"""


# Each test runs the real script logic with fake commands; the module-level strings above are the fake programs.
class TrialTest(unittest.TestCase):
    """Tests for the trial's logic, run against fake OpenShell programs."""

    # Builds fake programs in a temp folder and patches the paths; no real VM or network is used.
    def run_trial(self, cpus: str = "2", net: str = "", create: str = "0", tamper: bool = False, route: str = "", direct: str = "blocked") -> tuple[int, str]:
        """Run the whole trial once with fake programs.

        Args:
            cpus: The processor count the fake VM reports, or "" for no answer.
            net: Extra network card lines to add to the fake /proc/net/dev.
            create: The exit code the fake VM creation returns; "0" means it works.
            tamper: When True, changes one archive after its checksum is recorded.
            route: Extra route lines to add to the fake /proc/net/route.
            direct: What the fake direct internet check prints: "blocked", "REACHED" or "?".

        Returns:
            A pair: the trial's exit code, and the text of its results file.
        """
        spec = importlib.util.spec_from_file_location("trial_vm", SCRIPT)
        vm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vm)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            vm.PORT = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            vm.SHARED, vm.WORK, vm.RESULTS = tmp / "shared", tmp / "work", tmp / "results"
            folder = vm.SHARED / f"v{vm.VERSION}"
            folder.mkdir(parents=True)
            cli = CLI.replace("CPUS", cpus).replace("NET", net).replace("ROUTE", route).replace("DIRECT", direct).replace("CREATE", create)
            bodies = {"openshell": cli, "openshell-gateway": GATEWAY.replace("PORT", str(vm.PORT)),
                      "openshell-driver-vm": "#!/bin/sh\n"}
            for name, body in bodies.items():
                path = folder / (name + vm.SUFFIX)
                with tarfile.open(path, "w:gz") as archive:
                    info = tarfile.TarInfo(name)
                    info.size = len(body)
                    archive.addfile(info, io.BytesIO(body.encode()))
                vm.FILES[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            if tamper:
                path.write_bytes(b"changed")
            vm.ACCOUNT = getpass.getuser()
            with mock.patch.object(vm, "capacity", lambda: [(True, "")]), \
                    mock.patch.object(vm.time, "sleep", lambda s, nap=vm.time.sleep: nap(min(s, 0.2))), mock.patch("builtins.print"):
                code = vm.run_inner()
                text = (vm.RESULTS / "results.txt").read_text()
                self.assertEqual(vm.results(), code)
                if create == "0" and not tamper:  # repeating the checks must agree with the first run
                    self.assertEqual(vm.recheck_inner(), code)
                    path = vm.RESULTS / "results.txt"
                    self.assertEqual(path.read_text().count("no network interface"), 1)
                    path.write_text(re.sub(r"WORKS +no network", "NOT TESTED  no network", path.read_text()))
                    self.assertEqual(vm.recheck_inner(), code)
                self.assertEqual(bool(vm.leftover()), "is still running" in text)
                self.assertEqual(vm.stop_inner(), 0)
                self.assertEqual(vm.leftover(), [])
                if create == "0" and not tamper:
                    self.assertEqual(vm.start_inner(), 0)
                    self.assertTrue(vm.port_open())
                    self.assertEqual(vm.stop_inner(), 0)
                self.assertEqual(vm.remove_inner(), 0)
                self.assertFalse(vm.WORK.exists() or vm.RESULTS.exists())
            return code, text

    def test_success(self) -> None:
        """Proves a fully working fake trial exits 0 with no failure lines."""
        code, text = self.run_trial()
        self.assertEqual(code, 0, text)
        self.assertNotIn("NOT WORKING", text)
        self.assertIn("second VM started", text)

    def test_wrong_limit_and_network_are_reported(self) -> None:
        """Proves a wrong processor limit and an extra network card are reported as failures."""
        code, text = self.run_trial(cpus="8", net="eth0: 1 2\\n")
        self.assertEqual(code, 1)
        self.assertRegex(text, r"NOT WORKING processor limit.*sees 8")
        self.assertRegex(text, r"NOT WORKING no network interface: has eth0")

    def test_a_way_out_is_reported(self) -> None:
        """Proves a route out, a direct internet link, or no answer is reported as a failure or not tested."""
        self.assertIn("NOT WORKING no network interface: has a route out", self.run_trial(route="eth0 0 1\\n")[1])
        self.assertIn("NOT WORKING no network interface: reached", self.run_trial(direct="REACHED")[1])
        self.assertIn("NOT TESTED  no network interface", self.run_trial(direct="?")[1])

    def test_no_answer_is_not_tested(self) -> None:
        """Proves a check with no answer is marked NOT TESTED, not passed."""
        _, text = self.run_trial(cpus="")
        self.assertRegex(text, r"NOT TESTED  processor limit")

    def test_failed_vm_stops_the_trial(self) -> None:
        """Proves a VM that fails to start stops every later step."""
        code, text = self.run_trial(create="1")
        self.assertEqual(code, 1)
        self.assertIn("every later step", text)

    def test_changed_download_is_refused(self) -> None:
        """Proves a file with a changed checksum is refused."""
        code, text = self.run_trial(tamper=True)
        self.assertEqual(code, 1)
        self.assertIn("NOT WORKING checksum", text)

    # Covers every answer combination; a 'NO' answer must never run sysadminctl or make an administrator.
    def test_create_account(self) -> None:
        """Proves the account is only created after a yes, and never as an administrator."""
        spec = importlib.util.spec_from_file_location("trial_vm", SCRIPT)
        vm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vm)
        for answer, made, admin, login, expected in (
                (False, True, "", 0, 3), (True, False, "", 0, 1), (True, True, "user is a member of the group", 0, 1),
                (True, True, "", 1, 1), (True, True, "", 0, 0)):
            state, ran = {"user": None}, []

            def run(command: list[str], **_: object) -> mock.Mock:
                """Record a command and pretend it ran, returning a fake result.

                Args:
                    command: The command, as a list of words.
                    **_: Other options, ignored.

                Returns:
                    A fake process result whose return code is set by the test case.
                """
                ran.append(command)
                if "sysadminctl" in command and made:
                    state["user"] = mock.Mock(pw_dir="/")
                return mock.Mock(returncode=login if command[0] == "su" else 0)
            with mock.patch.object(vm, "account", lambda: state["user"]), mock.patch.object(vm, "ask", lambda _: answer), \
                    mock.patch.object(vm, "output", lambda *_: admin), mock.patch.object(vm.subprocess, "run", run), \
                    mock.patch.object(vm.sys, "stdin", mock.Mock(isatty=lambda: True)), mock.patch("builtins.print"):
                self.assertEqual(vm.create_account(), expected)
            self.assertFalse(any("-admin" in command for command in ran))
            self.assertEqual(bool(ran), answer)

    # The last case has a port that only starts with the same digits.
    def test_a_busy_port(self) -> None:
        """Proves the port may be used by this trial, and by nothing else."""
        spec = importlib.util.spec_from_file_location("trial_vm", SCRIPT)
        vm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vm)
        gateway = f"/tmp/osht/bin/openshell-gateway --port {vm.PORT} --disable-tls"
        for programs, busy, want in ((gateway, True, True), ("", True, False), ("", False, True),
                                     (f"other --port {vm.PORT}", True, False),
                                     (f"openshell-gateway --port {vm.PORT}9", True, False)):
            with self.subTest(programs=programs, busy=busy), mock.patch.object(vm, "output", return_value=programs), \
                    mock.patch.object(vm, "port_open", return_value=busy):
                self.assertEqual(vm.capacity()[2][0], want)

    def test_refuses_other_accounts(self) -> None:
        """Proves the test account's part refuses to run for any other account."""
        spec = importlib.util.spec_from_file_location("trial_vm", SCRIPT)
        vm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vm)
        vm.ACCOUNT = "someone-else"
        with self.assertRaises(SystemExit):
            vm.run_inner()


if __name__ == "__main__":
    unittest.main()
