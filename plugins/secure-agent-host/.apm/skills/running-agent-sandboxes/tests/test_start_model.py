#!/usr/bin/env python3
"""Test start_model.py with the real request checker, a pretend model and no other accounts.

Purpose:
    The two programs run as the person running the test, because changing account needs a password. So these tests
    prove the steps, the key handling and the checks. They don't prove that anything runs in its own account.

Usage Examples:
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/tests/test_start_model.py

Key Input Dependencies:
    - plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_model.py, scripts/model_relay.py and scripts/request_checker.py
    - lsof, ps and sh, and Python's standard library

Key Functions:
    free_port() - Find a port that nothing uses.
    StartModel.setUp() - Make a model folder, a pretend Splash and temporary places for everything.
    StartModel.start() - Run the administrator's side, and return its result and what it printed.
    StartModel.wait_gone() - Check that nothing answers on either port.
    StartModel.test_both_start_and_every_check_works() - Proves a good start, and that no secret is printed or saved.
    StartModel.test_each_start_has_new_secrets() - Proves an old key stops working.
    StartModel.test_a_model_without_a_key_is_stopped() - Proves a server that ignores its key is caught, and both stop.
    StartModel.test_a_model_open_to_the_network_is_stopped() - Proves the address check works.
    StartModel.test_a_model_that_ends_early_is_reported() - Proves a failed start leaves nothing running.
    StartModel.test_changed_files_never_start() - Proves a changed, extra, linked or open file is refused.
    StartModel.test_an_unsafe_program_folder_is_refused() - Proves the checker isn't copied where others can change it.
    StartModel.test_looking_lists_what_is_missing() - Proves looking starts nothing, and asks for no password.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(HERE))
import project  # noqa: E402

SCRIPTS = project.root() / "scripts"
sys.path.insert(0, str(SCRIPTS))
import start_model as s  # noqa: E402

# It takes the same options as Splash. A file beside it changes how it behaves, so a test can make it misbehave.
SPLASH = """#!{python}
import http.server, json, os, sys
from pathlib import Path
mode = (Path(__file__).parent / "mode").read_text()
if mode == "ends":
    sys.exit(1)
key = os.environ["SPLASH_API_KEY"]
assert key not in " ".join(sys.argv)
class Answer(http.server.BaseHTTPRequestHandler):
    def reply(self, status):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{{}}")
    def do_GET(self):
        self.reply(200 if self.path == "/ready" else 404)
    def do_POST(self):
        self.reply(200 if mode == "open" or self.headers.get("Authorization") == "Bearer " + key else 401)
port = int(sys.argv[sys.argv.index("--port") + 1])
http.server.ThreadingHTTPServer(("0.0.0.0" if mode == "network" else "127.0.0.1", port), Answer).serve_forever()
"""

# The address check runs lsof where macOS keeps it, so the tests that reach it are skipped elsewhere.
NEEDS_LSOF = unittest.skipUnless(os.path.exists("/usr/sbin/lsof"), "needs macOS's /usr/sbin/lsof")


def free_port() -> int:
    """Find a port that nothing uses.

    Returns:
        The port.
    """
    with socket.socket() as link:
        link.bind(("127.0.0.1", 0))
        return link.getsockname()[1]


# Everything points into a temporary folder, and the current account stands in for both real ones.
class StartModel(unittest.TestCase):
    """Real programs, with a pretend model."""

    # The folder name has a space in it, because a real one may.
    def setUp(self) -> None:
        """Make a model folder, a pretend Splash and temporary places for everything."""
        place = tempfile.TemporaryDirectory(prefix="start model ")
        self.addCleanup(place.cleanup)
        self.home = Path(place.name).resolve()
        self.folder = self.home / "weights"
        self.folder.mkdir(mode=0o755)
        (self.folder / "model.gguf").write_bytes(b"weights")
        (self.folder / "SHA256SUMS").write_text(hashlib.sha256(b"weights").hexdigest() + "  model.gguf\n")
        (self.home / "mode").write_text("good")
        splash = self.home / "splash"
        splash.write_text(SPLASH.format(python=sys.executable))
        splash.chmod(0o700)
        self.options = argparse.Namespace(name="demo", folder=self.folder, memory="1G", splash=str(splash))
        user = mock.Mock(pw_dir=str(self.home), pw_uid=os.getuid(), pw_gid=os.getgid())
        for name, value in (("PROGRAMS", SCRIPTS), ("install", mock.Mock()), ("identity", lambda user: {}), ("FIRST_START", 20),
                            ("MODEL_PORT", free_port()), ("RELAY_PORT", free_port()), ("hidden", mock.Mock(return_value=True))):
            patch = mock.patch.object(s, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(s.pwd, "getpwnam", return_value=user)
        patch.start()
        self.addCleanup(patch.stop)

    # The programs outlive a good start, so they are remembered here and always ended.
    def start(self, mode: str = "good") -> tuple[int, str]:
        """Run the administrator's side, and return its result and what it printed.

        Args:
            mode: How the pretend model behaves.

        Returns:
            The exit code and the text.
        """
        (self.home / "mode").write_text(mode)
        out, real, begun = io.StringIO(), s.launch, []

        def launch(*given: object) -> object:
            """Start the program for real, and remember it.

            Args:
                *given: What launch() takes.

            Returns:
                The running program.
            """
            begun.append(real(*given))
            return begun[-1]
        self.addCleanup(s.end, begun)
        with mock.patch.object(s, "launch", launch), contextlib.redirect_stdout(out):
            return s.as_root(self.options), out.getvalue()

    def wait_gone(self) -> None:
        """Check that nothing answers on either port."""
        time.sleep(0.1)
        self.assertEqual([s.call(port, "/ready") for port in (s.MODEL_PORT, s.RELAY_PORT)], [0, 0])

    @NEEDS_LSOF
    def test_both_start_and_every_check_works(self) -> None:
        """Proves a good start, and that no secret is printed or saved."""
        with mock.patch.object(s.secrets, "token_hex", side_effect=["k" * 64, "p" * 64]):
            code, text = self.start()
        self.assertEqual(code, 0, text)
        self.assertNotIn("NOT WORKING", text)
        kept = "".join(path.read_text() for path in self.home.rglob("*") if path.is_file())
        for secret in ("k" * 64, "p" * 64):
            self.assertNotIn(secret, text + kept)

    def test_each_start_has_new_secrets(self) -> None:
        """Proves the key and the pass differ from each other and from the last start's."""
        seen: list[str] = []
        with mock.patch.object(s, "start_both", side_effect=lambda options, key, entry, running: seen.extend((key, entry))):
            self.start()
            self.start()
        self.assertEqual((len(set(seen)), {len(one) for one in seen}), (4, {64}))

    def test_a_model_without_a_key_is_stopped(self) -> None:
        """Proves a server that ignores its key is caught, and both programs stop."""
        code, text = self.start("open")
        self.assertEqual(code, 1)
        self.assertIn("NOT WORKING the model refuses a request without its key", text)
        self.wait_gone()

    @NEEDS_LSOF
    def test_a_model_open_to_the_network_is_stopped(self) -> None:
        """Proves a server that listens beyond this Mac is caught, and both programs stop."""
        code, text = self.start("network")
        self.assertEqual(code, 1)
        self.assertIn("NOT WORKING only agentmodel listens", text)
        self.wait_gone()

    def test_a_model_that_ends_early_is_reported(self) -> None:
        """Proves a failed start is reported at once, and the request checker never starts."""
        begun = time.monotonic()
        code, text = self.start("ends")
        self.assertEqual((code, "request checker runs" in text), (1, False))
        self.assertLess(time.monotonic() - begun, 10)

    # Each change is undone before the next, so every refusal has only one cause.
    def test_changed_files_never_start(self) -> None:
        """Proves a changed, unlisted, linked or open file is refused."""
        self.assertEqual(s.folder_problem(self.folder), "")
        weights = self.folder / "model.gguf"
        weights.chmod(0o666)
        self.assertIn("other accounts can change it", s.folder_problem(self.folder))
        weights.chmod(0o644)
        (self.folder / "extra").write_text("x")
        self.assertIn("doesn't list exactly", s.folder_problem(self.folder))
        (self.folder / "extra").unlink()
        (self.folder / "link").symlink_to(weights)
        self.assertIn("link", s.folder_problem(self.folder))
        (self.folder / "link").unlink()
        weights.write_bytes(b"changed")
        code, text = self.start()
        self.assertEqual((code, "doesn't match" in text), (1, True))
        self.wait_gone()

    def test_an_unsafe_program_folder_is_refused(self) -> None:
        """Proves the request checker isn't copied to a folder that isn't root's."""
        mock.patch.stopall()
        with tempfile.TemporaryDirectory() as place, mock.patch.object(s, "PROGRAMS", Path(place).resolve() / "programs"):
            with self.assertRaisesRegex(RuntimeError, "without an administrator"):
                s.install(SCRIPTS)
            self.assertEqual(list(s.PROGRAMS.iterdir()), [])

    def test_looking_lists_what_is_missing(self) -> None:
        """Proves looking gives exit 3 for something missing, and never runs sudo."""
        out = io.StringIO()
        with mock.patch.object(s.pwd, "getpwnam", side_effect=KeyError), mock.patch.object(s.shutil, "which", return_value=None), \
                mock.patch.object(s.subprocess, "run") as run, contextlib.redirect_stdout(out), \
                mock.patch.object(sys, "argv", ["start_model.py", "start", "--folder", str(self.home)]):
            self.assertEqual(s.main(), 3)
        run.assert_not_called()
        self.assertEqual(out.getvalue().count("TO DO"), 4)


if __name__ == "__main__":
    unittest.main()
