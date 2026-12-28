"""Check the tunnel's settings judge, phone answers and clean-up, and the Guard's settings, without the real programs.

Purpose:
    Unit tests for the tunnel test (test_tailscale.py) and the Guard test (test_guard.py). Tailscale is replaced
    by a fake command, and nothing is started except one local page. The tests check the logic, not the real
    programs. The real checks are the scripts themselves.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 -m unittest discover -s tests -p test_tailscale_and_guard.py

Key Input Dependencies:
    - scripts/test_tailscale.py and scripts/test_guard.py, loaded by file path. They need what they import.
    - assets/tailscale-policy.json in this skill folder, read by the policy test.
    - Tailscale is faked, so no real tailscale command runs. The one fetch in the tests goes to a local
      127.0.0.1 page that the fake command registers.
    - Standard library only. Nothing outside this Mac is contacted.

Key Functions:
    load() - Load a script from the scripts folder as a module, without running it as a program.
    Tunnel.setUp() - Load the tunnel test script before each test.
    Tunnel.test_good_settings_pass_and_each_bad_one_fails() - Proves that good tunnel settings pass and each bad one fails.
    Tunnel.run_test() - Run the tunnel test with a fake Tailscale and scripted answers, and return its result and the commands it ran.
    Tunnel.test_what_arrives_decides() - Proves that the result depends on the port that really answers, and that both pages are turned off after each run.
    Tunnel.test_stopping_early_removes_the_pages_and_existing_sharing_is_left_alone() - Proves that stopping early turns off both pages, and that existing sharing on port 443 is not changed.
    Tunnel.test_policy_opens_one_port_only() - Proves that the policy file grants only tcp:443 to the agent host tag.
    Guard.setUp() - Load the Guard test script before each test.
    Guard.test_everything_listens_on_this_mac_and_is_closed_by_default() - Proves that Nginx listens only on 127.0.0.1 and that only the sign-in and sign-out pages skip the sign-in check.
    Guard.test_other_websites_are_refused_and_headers_stop_at_the_guard() - Proves the origin rule covers every page, and the gateway gets a fixed list of headers.
    Guard.test_only_the_owner_role_and_no_dangerous_settings() - Proves that oauth2-proxy allows only the owner role and has none of the settings that past bypasses used.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import unittest
import urllib.request
from pathlib import Path
from types import ModuleType
from unittest import mock

ROOT = Path(__file__).parents[1]


def load(name: str) -> ModuleType:
    """Load a script from the scripts folder as a module, without running it as a program.

    Args:
        name: The script's name without the .py extension, such as test_guard.

    Returns:
        The loaded module.
    """
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


STATUS = {"BackendState": "Running", "Version": "1.104.4-t0", "Self": {"Tags": ["tag:agent-host"], "TailscaleIPs": ["100.64.0.1"]}}
PREFS = {"RunSSH": False, "AdvertiseRoutes": None}


# Each test loads a fresh copy of the tunnel script, so a patched attribute can't leak into the next test.
class Tunnel(unittest.TestCase):
    """Tests the tunnel script's settings check, its answers and its clean-up."""

    def setUp(self) -> None:
        """Load the tunnel test script before each test."""
        self.t = load("test_tailscale")

    def test_good_settings_pass_and_each_bad_one_fails(self) -> None:
        """Proves that good tunnel settings pass the check and that each bad setting fails it."""
        self.assertTrue(all(good for good, _ in self.t.check(STATUS, PREFS, {})))
        for status, prefs, served in (({}, PREFS, {}), ({**STATUS, "BackendState": "Stopped"}, PREFS, {}),
                                      ({**STATUS, "Version": "1.104.3"}, PREFS, {}), ({**STATUS, "Version": ""}, PREFS, {}), ({**STATUS, "Version": "1.98.9"}, PREFS, {}),
                                      ({**STATUS, "Self": {}}, PREFS, {}), (STATUS, {}, {}), (STATUS, {**PREFS, "RunSSH": True}, {}),
                                      (STATUS, {**PREFS, "AdvertiseRoutes": ["0.0.0.0/0"]}, {}),
                                      (STATUS, PREFS, {"AllowFunnel": {"x:443": True}})):
            with self.subTest(status=status, prefs=prefs, served=served):
                self.assertFalse(all(good for good, _ in self.t.check(status, prefs, served)))

    # The fake Tailscale records every command, and the scripted answers stand in for the owner's typing.
    def run_test(self, answers: list[str] | type[KeyboardInterrupt], served: str = "{}",
                 arrives: dict[int, int] | None = None) -> tuple[object, list[tuple[str, ...]]]:
        """'arrives' maps the number of an input() call to the port whose page is really fetched just before its answer.

        Args:
            answers: The text for each input() call, or KeyboardInterrupt to stop at the first question.
            served: The JSON that the fake "serve status" command returns.
            arrives: Which input() call should see a page arrive, and on which port.

        Returns:
            The test's return value (or the error it raised), and every fake Tailscale command that ran.
        """
        calls, ports, asked = [], {}, []

        def fake(*args: str) -> str:
            """Record one fake Tailscale command and return a canned answer.

            Args:
                *args: The command's arguments, as the real Tailscale would get them.

            Returns:
                The canned text for the command.
            """
            calls.append(args)
            if "--bg" in args:
                ports[int(args[2].split("=")[1])] = args[3].replace("tcp:", "http:")
            return {"status": json.dumps(STATUS), "debug": json.dumps(PREFS)}.get(args[0], served if "status" in args else "")

        def reply(_: str) -> str:
            """Return the next scripted answer, after fetching the page for this question if one is due.

            Args:
                _: The prompt. It is ignored, because the answers are scripted in order.

            Returns:
                The scripted answer for this question.

            Raises:
                KeyboardInterrupt: If the test was told to stop at the first question.
            """
            asked.append(1)
            if len(asked) in (arrives or {}):
                urllib.request.urlopen(ports[arrives[len(asked)]], timeout=5).read()
            if answers is KeyboardInterrupt:
                raise KeyboardInterrupt
            return answers[len(asked) - 1]
        self.t.secrets = mock.Mock(randbelow=mock.Mock(side_effect=[1, 2]))
        with mock.patch.object(self.t, "tailscale", fake), mock.patch("builtins.input", reply), \
                contextlib.redirect_stdout(io.StringIO()):
            try:
                return self.t.test(), calls
            except (self.t.NotTested, KeyboardInterrupt) as error:
                return error, calls

    def test_what_arrives_decides(self) -> None:
        """Proves that the result depends on the port whose page really arrives, and that both pages are turned off after each run."""
        good = ["1001", "y", "", "y"]
        for answers, arrives, code in ((good, {1: 443}, 0), (["9", "1001", "y", "", "y"], {}, 0), (["9", "9", "9"], {}, 1),
                                       (good, {2: 8443}, 1), (good, {4: 443}, 1), (good, {3: 443}, 0)):
            with self.subTest(answers=answers, arrives=arrives):
                result, calls = self.run_test(answers, arrives=arrives)
                self.assertEqual(result, code)
                self.assertEqual([c[1] for c in calls if c[-1] == "off"], ["--tcp=443", "--tcp=8443"])
        self.assertIsInstance(self.run_test(["1001", "n"])[0], self.t.NotTested)

    def test_stopping_early_removes_the_pages_and_existing_sharing_is_left_alone(self) -> None:
        """Proves that stopping early turns off both pages, and that existing sharing on port 443 is not changed."""
        _, calls = self.run_test(KeyboardInterrupt)
        self.assertEqual(len([c for c in calls if c[-1] == "off"]), 2)
        result, calls = self.run_test([], served='{"TCP": {"443": {}}}')
        self.assertIsInstance(result, self.t.NotTested)
        self.assertFalse([c for c in calls if c[0] == "serve" and "status" not in c])

    def test_policy_opens_one_port_only(self) -> None:
        """Proves that the policy file grants only tcp:443 to the agent host tag and denies reverse access."""
        policy = json.loads((ROOT / "assets/tailscale-policy.json").read_text())
        self.assertEqual([(g["dst"], g["ip"]) for g in policy["grants"]], [(["tag:agent-host"], ["tcp:443"])])
        self.assertEqual(policy.get("ssh"), [])
        self.assertTrue(any(t["src"] == "tag:agent-host" and "MY-ACCOUNT:443" in t.get("deny", []) for t in policy["tests"]))


# Each test loads a fresh copy of the Guard script, so the settings are built from the file as it is now.
class Guard(unittest.TestCase):
    """Tests the Guard script's Nginx and oauth2-proxy settings, without starting either program."""

    def setUp(self) -> None:
        """Load the Guard test script before each test."""
        self.g = load("test_guard")

    def test_everything_listens_on_this_mac_and_is_closed_by_default(self) -> None:
        """Proves that Nginx listens only on 127.0.0.1 and that only the sign-in and sign-out pages skip the sign-in check."""
        text = self.g.nginx_settings(Path("/x"), 9999, 1, 2, self.g.SITE)
        self.assertEqual(set(re.findall(r"listen (\S+)", text)), {"127.0.0.1:9999"})
        self.assertLess(text.index("auth_request /oauth2/auth;"), text.index("location"))
        opened = re.findall(r"location (?:= )?(\S+) \{[^}]*auth_request off", text)
        self.assertEqual(opened, ["/oauth2/auth", "/oauth2/start", "/oauth2/callback", "/oauth2/sign_out", "@signin"])

    # Both the gateway and oauth2-proxy auth subrequest must strip unexpected browser headers.
    def test_other_websites_are_refused_and_headers_stop_at_the_guard(self) -> None:
        """Proves that the origin rule covers the whole server, and that the gateway gets a fixed list of headers."""
        text = self.g.nginx_settings(Path("/x"), 9999, 1, 2, self.g.SITE)
        self.assertLess(text.index("if ($other_website) { return 403; }"), text.index("location"))
        self.assertIn(r'"~^[A-Z]+ https://agent\.guard\.localhost:9999$" 0;', text)
        self.assertIn(r"https://agent\.guard\.localhost$", self.g.nginx_settings(Path("/x"), 443, 1, 2, self.g.SITE))
        page = text[text.index("location / {"):text.index("location = /oauth2/auth")]
        self.assertIn("proxy_pass_request_headers off;", page)
        self.assertNotRegex(page, r"(?i)cookie|authorization|-user |groups|email")
        auth = text[text.index("location = /oauth2/auth"):text.index("location = /oauth2/start")]
        self.assertIn("proxy_pass_request_headers off;", auth)
        self.assertIn("if ($cross_site) { return 403; }", text)
        self.assertIn('X-Frame-Options "DENY"', text)

    def test_only_the_owner_role_and_no_dangerous_settings(self) -> None:
        """Proves that oauth2-proxy allows only the owner role and has none of the settings that past bypasses used."""
        given = self.g.checker_arguments(Path("/x"), 9999, 1, "http://127.0.0.1:2", self.g.SITE, self.g.CLIENT)
        for needed in ("--allowed-group=Agent.Owner", "--oidc-groups-claim=roles", "--trusted-proxy-ip=127.0.0.1/32",
                       "--http-address=127.0.0.1:1", "--cookie-name=__Host-_oauth2_proxy"):
            self.assertIn(needed, given)
        self.assertFalse([x for x in given if re.match("--(skip-auth|skip-jwt|trusted-ip|ping-user|insecure|ssl-insecure)", x) and x != "--insecure-oidc-skip-nonce=false"])
        self.assertIn("--insecure-oidc-skip-nonce=false", given)


if __name__ == "__main__":
    unittest.main()
