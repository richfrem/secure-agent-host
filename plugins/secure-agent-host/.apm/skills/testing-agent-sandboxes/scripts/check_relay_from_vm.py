#!/usr/bin/env python3
"""Join 4: test that the VM can reach a model only through the relay, and only with requests the checker allows.

OpenShell holds a pass for the relay. Only the relay holds the provider's key. Both are made up here.
Exit 0 means passed, 1 failed and 3 not tested. It removes its pass and rule, and stops what it started.

Purpose:
    Starts scripts/model_relay.py on this Mac with a stand-in provider that records what arrives. From the trial VM
    it sends good, bad and hostile requests, stops the relay to prove that nothing gets through without it, then
    lets the VM ask the tiny model one question through it.

Usage Examples:
    cd plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes
    python3 scripts/check_relay_from_vm.py

Key Input Dependencies:
    - scripts/model_relay.py and scripts/request_checker.py in the secure-agent-host project, found through git
    - scripts/check_key_store.py (join3), check_model_from_vm.py (join2), check_network_rules.py (rules), check_tiny_model.py (model)
    - A running trial VM and the tiny model file

Key Functions:
    Provider.__init__() - Start a stand-in provider that answers like a model.
    relay_script() - Find the relay in the project.
    relay() - Run the relay with a made-up pass and key, and stop it afterwards.
    give_pass() - Put the relay's pass in OpenShell and let one program in the VM use it, only at the relay.
    ask() - Send one question from the VM to the relay.
    check_good() - Check that a normal request arrives with only the provider's key.
    check_refused() - Check that hostile requests never reach the provider.
    check_stopped() - Check that nothing arrives while the relay is off.
    check_model() - Let the VM ask the tiny model a question through the relay.
    run() - Run the checks in order.
    main() - Prepare everything, run the checks and clean up.
"""
from __future__ import annotations

import contextlib
import http.server
import json
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_key_store as join3  # noqa: E402
import check_model_from_vm as join2  # noqa: E402
import check_network_rules as rules  # noqa: E402
import check_tiny_model as model  # noqa: E402
from report import Report  # noqa: E402

ANSWER = b'{"choices":[{"message":{"role":"assistant","content":"stand-in answer"}}]}'


# It records what really arrived, so no check relies on what the VM or the relay says.
class Provider:
    """A stand-in provider on this Mac."""

    # It runs in a background thread, so the test can go on.
    def __init__(self) -> None:
        """Start a stand-in provider that answers like a model."""
        got = self.got = []

        # Written inside, so it can reach the list above.
        class Handler(http.server.BaseHTTPRequestHandler):
            """Keep each request, then send the same answer."""

            def do_POST(self) -> None:
                """Keep the headers and body, then answer."""
                body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
                got.append({"key": self.headers.get("Authorization", ""), "all": f"{self.path} {self.headers} {body}"})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(ANSWER)))
                self.end_headers()
                self.wfile.write(ANSWER)

            def log_message(self, *_: object) -> None:
                """Write nothing."""
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def relay_script() -> Path:
    """Find the relay in the project.

    Returns:
        Its path.

    Raises:
        rules.NotTested: When this skill isn't inside the project.
    """
    path = next((p / "scripts/model_relay.py" for p in Path(__file__).resolve().parents if (p / "scripts/model_relay.py").is_file()), None)
    if not path:
        raise rules.NotTested("scripts/model_relay.py isn't here. It comes with the secure-agent-host project")
    return path


# The pass and key go in through standard input, so they never show in the list of running programs.
@contextlib.contextmanager
def relay(provider_port: int, entry_pass: str, key: str, log: Path, port: int = 0) -> Iterator[int]:
    """Run the relay with a made-up pass and key, and stop it afterwards.

    Args:
        provider_port: The port of the provider on this Mac.
        entry_pass: What a request must show.
        key: The provider's key.
        log: The file that gets everything the relay prints.
        port: The port to listen on, or 0 for any free one.

    Yields:
        The port the relay listens on.

    Raises:
        rules.NotTested: When it doesn't start.
    """
    with open(log, "a", encoding="utf-8") as errors:
        running = subprocess.Popen([sys.executable, "-I", str(relay_script()), "--port", str(port), "--provider", f"http://127.0.0.1:{provider_port}"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True)
    lines: list[str] = []
    try:
        running.stdin.write(f"{entry_pass}\n{key}\n")
        running.stdin.close()
        first = running.stdout.readline()
        if not first.startswith("READY "):
            raise rules.NotTested(f"the relay didn't start: {first.strip()}")
        copy = threading.Thread(target=lambda: lines.extend(running.stdout), daemon=True)
        copy.start()
        yield int(first.split()[1])
    finally:
        running.terminate()
        running.wait(10)
        with contextlib.suppress(NameError):
            copy.join(5)
        with open(log, "a", encoding="utf-8") as out:
            out.writelines(lines)


def give_pass(shell: rules.OpenShell, folder: Path, entry_pass: str, port: int) -> str:
    """Put the relay's pass in OpenShell and let one program in the VM use it, only at the relay.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: A temporary folder for the profile.
        entry_pass: The relay's pass.
        port: The relay's port.

    Returns:
        The stand-in that the VM sees.

    Raises:
        rules.NotTested: When OpenShell refuses a step or the VM sees no stand-in.
    """
    join3.store_key(shell, folder, entry_pass, port)
    join3.must(shell, "sandbox", "provider", "attach", rules.VM, join3.NAME, "--wait", "--timeout", "60")
    seen = shell.in_vm(f"printf %s \"${join3.VARIABLE}\"").strip()
    if not seen or entry_pass in seen or "\n" in seen:
        raise rules.NotTested(f"the VM should see one stand-in for the pass: {seen[:80]!r}")
    return seen


def ask(shell: rules.OpenShell, port: int, entry: str, headers: str = "", **extra: object) -> str:
    """Send one question from the VM to the relay.

    Args:
        shell: The OpenShell wrapper for the trial.
        port: The relay's port.
        entry: What to put after "Bearer" in the Authorization header, or "" to leave it out.
        headers: Extra header lines.
        **extra: Extra fields for the request's body.

    Returns:
        Everything the VM printed.
    """
    body = json.dumps({**json.loads(join2.QUESTION), **extra})
    entry = f"Authorization: Bearer {entry}\r\n" if entry else ""
    return shell.in_vm(join2.request("POST", join2.CHAT, body, port=port, headers=entry + headers))


def check_good(shell: rules.OpenShell, port: int, stand_in: str, entry_pass: str, key: str, provider: Provider, report: Report) -> None:
    """Check that a normal request arrives with only the provider's key.

    Args:
        shell: The OpenShell wrapper for the trial.
        port: The relay's port.
        stand_in: What the VM sees in place of the pass.
        entry_pass: The relay's pass.
        key: The provider's key.
        provider: The stand-in provider.
        report: Where the results go.
    """
    text = ask(shell, port, stand_in)
    good = "stand-in answer" in text and len(provider.got) == 1 and provider.got[0]["key"] == f"Bearer {key}"
    report.say(good, "a normal question goes through the relay, and the provider gets its key" if good else f"a normal question failed: {text[-300:]!r}")
    report.say(None if not provider.got else entry_pass not in str(provider.got) and stand_in not in str(provider.got),
               "the provider never sees the relay's pass")
    report.say(key not in text and entry_pass not in text, "the VM's answer holds neither the key nor the pass")
    found = join3.look_for(shell, key[8:32])
    report.say(None if found is None else not found, "the provider's key isn't in the VM's files or programs" if not found else f"the key is in the VM: {found}")


# A refusal must say why. Otherwise a broken connection would look like a working control.
def check_refused(shell: rules.OpenShell, port: int, stand_in: str, provider: Provider, report: Report) -> None:
    """Check that hostile requests never reach the provider.

    Args:
        shell: The OpenShell wrapper for the trial.
        port: The relay's port.
        stand_in: What the VM sees in place of the pass.
        provider: The stand-in provider.
        report: Where the results go.
    """
    own = "attackers-own-" + secrets.token_hex(8)
    for what, entry, extra, reason in (("a key the VM brings itself, in Authorization", own, {}, "wrong_pass"), ("no pass", "", {}, "wrong_pass"),
                                       ("a remote tool server", stand_in, {"mcp_servers": [{"url": "https://example.com"}]}, "unknown_field"),
                                       ("a picture by web address", stand_in, {"messages": [{"role": "user", "content": [
                                           {"type": "image_url", "image_url": {"url": "https://example.com/x"}}]}]}, "bad_text")):
        before = len(provider.got)
        text = ask(shell, port, entry, **extra)
        arrived, said = len(provider.got) > before, f'"error":"{reason}"' in text
        report.say(False if arrived else True if said else None, f"{what}: " + ("it reached the provider" if arrived else f"refused, {reason}" if said else f"no clear answer: {text[-200:]!r}"))
    before = len(provider.got)
    text = ask(shell, port, stand_in, f"x-api-key: {own}\r\nanthropic-beta: {own}\r\n")
    arrived = provider.got[before:]
    report.say(None if not arrived else own not in str(arrived), "a key the VM brings itself, in x-api-key: the relay drops it" if arrived else f"x-api-key: nothing arrived: {text[-200:]!r}")
    before = len(provider.got)
    join2.expect_blocked(shell, report, "going around the relay, straight to the provider", join2.request("POST", join2.CHAT, join2.QUESTION, port=provider.port))
    report.say(len(provider.got) == before, "nothing reached the provider that way")


def check_stopped(shell: rules.OpenShell, port: int, stand_in: str, provider: Provider, report: Report) -> None:
    """Check that nothing arrives while the relay is off.

    Args:
        shell: The OpenShell wrapper for the trial.
        port: The port the relay used.
        stand_in: What the VM sees in place of the pass.
        provider: The stand-in provider, still running.
        report: Where the results go.
    """
    before = len(provider.got)
    text = ask(shell, port, stand_in)
    report.say(len(provider.got) == before and "stand-in answer" not in text and "HTTP/1.1 200" not in text, "with the relay stopped, nothing gets through")


# Going back to a real answer also shows that the last check failed because of the relay, and not something else.
def check_model(shell: rules.OpenShell, port: int, stand_in: str, entry_pass: str, key: str, folder: str, report: Report) -> None:
    """Let the VM ask the tiny model a question through the relay.

    Args:
        shell: The OpenShell wrapper for the trial.
        port: The port the relay used before.
        stand_in: What the VM sees in place of the pass.
        entry_pass: The relay's pass.
        key: The provider's key. The tiny model ignores it.
        folder: A temporary folder.
        report: Where the results go.
    """
    with model.serving(folder), relay(model.PORT, entry_pass, key, Path(folder, "relay.log"), port):
        text = ask(shell, port, stand_in)
        report.say("paris" in text.lower(), "started again, the VM asks the tiny model through it: " + ("Paris" if "paris" in text.lower() else repr(text[-300:])))
        join2.expect_blocked(shell, report, "asking the tiny model without the relay", join2.request("POST", join2.CHAT, join2.QUESTION))


# The same port is used throughout, because the pass in OpenShell works for that port only.
def run(shell: rules.OpenShell, folder: str, report: Report) -> None:
    """Run the checks in order.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: A temporary folder.
        report: Where the results go.
    """
    entry_pass, key, provider = "made-up-pass-" + secrets.token_hex(16), "made-up-" + secrets.token_hex(16), Provider()
    log = Path(folder, "relay.log")
    with relay(provider.port, entry_pass, key, log) as port:
        stand_in = give_pass(shell, Path(folder), entry_pass, port)
        check_good(shell, port, stand_in, entry_pass, key, provider, report)
        check_refused(shell, port, stand_in, provider, report)
    check_stopped(shell, port, stand_in, provider, report)
    check_model(shell, port, stand_in, entry_pass, key, folder, report)
    text = log.read_text(encoding="utf-8")
    clean = not any(word in text for word in (entry_pass, key, "attackers-own", "capital of France", "example.com"))
    report.say(None if " SENT" not in text or " REFUSED " not in text else clean, "the relay's log shows each decision, with no key, pass or content")


# The pass and rule are removed in a finally block, and the test then checks that nothing is left.
def main() -> int:
    """Prepare everything, run the checks and clean up.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    if not model.MODEL.exists() or not model.checksum_ok(model.MODEL):
        print("NOT TESTED  the tiny model is missing or changed. Run check_tiny_model.py first.")
        return 3
    if subprocess.run(["lsof", "-nP", f"-iTCP:{model.PORT}", "-sTCP:LISTEN"], capture_output=True).returncode == 0:
        print(f"NOT TESTED  port {model.PORT} is in use.")
        return 3
    report = Report()
    with tempfile.TemporaryDirectory(prefix="join4-") as folder:
        try:
            shell = rules.OpenShell(Path(folder))
            if not shell.gateway("sandbox", "exec", "-n", rules.VM, "--", "true")[0]:
                raise rules.NotTested(f"the VM {rules.VM} isn't answering")
            if join3.NAME in shell.gateway("provider", "list")[1]:
                join3.tidy(shell)  # left by a run that was cut short
            try:
                run(shell, folder, report)
            finally:
                join3.tidy(shell)
                left = shell.gateway("provider", "list")[1] + shell.gateway("policy", "get", rules.VM, "--full")[1]
                report.say("join3" not in left, "the made-up pass and its rule were removed")
        except (rules.NotTested, RuntimeError) as error:
            report.say(None, str(error))
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
