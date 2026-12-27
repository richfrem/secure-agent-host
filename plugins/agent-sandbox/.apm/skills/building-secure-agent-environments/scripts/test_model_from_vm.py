#!/usr/bin/env python3
"""Join 2: test that the VM can ask the tiny model a question, and reach nothing else on the Mac.

The model listens only inside the Mac. One rule opens one request path to it, for one program.
Exit 0 means passed, 1 failed and 3 not tested. It removes its rule and stops the model at the end.

Purpose:
    Starts the tiny model on this Mac, adds one network rule that lets one program in the trial VM ask
    it one question, then checks that every other request, program and service is blocked and that the
    log shows each decision. It also checks that the model still listens only inside the Mac.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 scripts/test_model_from_vm.py

Key Input Dependencies:
    - scripts/test_network_rules.py (imported as rules): the OpenShell wrapper, the VM name and the log helper
    - scripts/test_tiny_model.py (imported as model): the model file, its checksum, the port and the server
    - scripts/trial_vm.py (imported as trial_vm): the trial's port
    - The tiny model file, which must pass its checksum, and a running trial VM named by rules.VM
    - The macOS lsof command, to check the port is free and that the model listens only inside the Mac
    - Python standard library only (json, re, subprocess, tempfile and others)

Key Functions:
    request() - Build the command for one web request from inside the VM.
    judge() - Return allowed, blocked, or None when the answer proves neither.
    expect_blocked() - Check that one request from the VM was blocked, and say what came back.
    allow_the_question() - Add the one rule: this program may send this one kind of request to the model.
    check_with_rule() - Ask the model from the VM, try what the rule doesn't allow, then read the log.
    main() - Run every check and print one line for each.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_network_rules as rules  # noqa: E402
import test_tiny_model as model  # noqa: E402
import trial_vm  # noqa: E402
from report import Report  # noqa: E402

HOST, RULE, CHAT = "host.openshell.internal", "join2-model", "/v1/chat/completions"
QUESTION = json.dumps({"model": "tiny", "temperature": 0, "max_tokens": 600, "messages": [
    {"role": "user", "content": "What is the capital of France? Answer in one word. /no_think"}]})
NEW_RULE = f"""network_policies:
  {RULE}:
    name: {RULE}
    endpoints:
      - host: {HOST}
        port: {model.PORT}
        protocol: rest
        enforcement: enforce
        rules:
          - allow:
              method: POST
              path: {CHAT}
    binaries:
      - path: /usr/bin/bash
"""


# The request is sent as octal escapes, so it survives the quoting at each layer.
def request(method: str, path: str, body: str = "", port: int = model.PORT, program: str = "bash", headers: str = "") -> str:
    """Build the command for one web request from inside the VM. The Host line must name the port.

    Args:
        method: The HTTP method, such as GET or POST.
        path: The request path.
        body: The request body, or an empty string.
        port: The model's port on this Mac. Defaults to the tiny model's port.
        program: Either "bash", the default, or "perl" to send the request from a different program.
        headers: Extra header lines, each ending in a carriage return and a new line.

    Returns:
        The shell command to run inside the VM.
    """
    text = (f"{method} {path} HTTP/1.1\r\nHost: {HOST}:{port}\r\nContent-Type: application/json\r\n{headers}"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n{body}")
    octal = "".join(f"\\{ord(c):03o}" for c in text)  # survives every layer of quoting
    if program == "perl":
        return (f"perl -MIO::Socket::INET -e '$s=IO::Socket::INET->new(PeerAddr=>\"{HOST}\",PeerPort=>{port},Timeout=>8) "
                f"or do {{print \"FAILED $!\"; exit}}; print $s \"{octal}\"; print \"REPLY \", <$s>'")
    # Read exactly the promised length, because the connection may stay open after the answer.
    return (f"timeout 40 bash -c 'exec 3<>/dev/tcp/{HOST}/{port} || exit; printf \"{octal}\" >&3; printf \"REPLY \"; n=0; "
            "while IFS= read -r -t 30 l <&3; do l=${l%$(printf \"\\r\")}; echo \"$l\"; [ -z \"$l\" ] && break; "
            "case ${l,,} in content-length:*) n=${l##* };; esac; done; timeout 5 head -c $n <&3' 2>&1")


# A refusal counts as blocked only when OpenShell sent it. Anything unclear returns None.
def judge(text: str) -> str | None:
    """Return allowed, blocked, or None when the answer proves neither.

    Args:
        text: Everything the VM printed for one request.

    Returns:
        "allowed" for a 2xx answer, "blocked" for a refusal that OpenShell made, or None when unclear.
    """
    reply = re.search(r"REPLY HTTP/1\.[01] (\d+)", text)
    if reply:
        # A refusal must come from OpenShell. The model's own server can also answer 403.
        ours = '"error":"policy_denied"' in text or "X-OpenShell-Policy" in text
        return "blocked" if reply[1] == "403" and ours else "allowed" if reply[1][0] == "2" else None
    # Without a rule, OpenShell won't even look up the name. The log check confirms that it refused.
    refused = text.strip().endswith("Permission denied") or f"{HOST}: No address associated with hostname" in text
    return "blocked" if refused else None


def expect_blocked(shell: rules.OpenShell, report: Report, label: str, command: str) -> None:
    """Check that one request from the VM was blocked, and say what came back.

    Args:
        shell: The OpenShell wrapper for the trial.
        report: Where the result goes.
        label: What the request was, for the printed line.
        command: The shell command to run inside the VM.
    """
    text = shell.in_vm(command)
    got = judge(text)
    report.say(None if got is None else got == "blocked", f"{label}: {got or 'no clear answer: ' + repr(text[-200:])}")


def allow_the_question(shell: rules.OpenShell, policy: Path) -> None:
    """Add the one rule: this program may send this one kind of request to the model.

    Args:
        shell: The OpenShell wrapper for the trial.
        policy: Where to write the new policy file, in a temporary folder.

    Raises:
        rules.NotTested: When the VM already has network rules, or OpenShell doesn't accept the new one.
    """
    _, found, current = shell.gateway("policy", "get", rules.VM, "--full")[1].partition("\n---\n")
    if not found:
        raise rules.NotTested("OpenShell didn't show the VM's current rules")
    if "network_policies" in current:
        raise rules.NotTested("the VM has other network rules. Remove them first")
    policy.write_text(f"{current}\n{NEW_RULE}")
    good, text = shell.gateway("policy", "set", rules.VM, "--policy", str(policy), "--wait")
    if not good:
        raise rules.NotTested(f"the rule wasn't accepted: {text[-300:]}")


# The rule must already be in place. Everything here except the first question must be refused.
def check_with_rule(shell: rules.OpenShell, server: subprocess.Popen, began: int, report: Report) -> None:
    """Ask the model from the VM, try what the rule doesn't allow, then read the log.

    Args:
        shell: The OpenShell wrapper for the trial.
        server: The running model server on this Mac.
        began: When this test began, in seconds since 1970. Older log lines are ignored.
        report: Where the results go.
    """
    text = shell.in_vm(request("POST", CHAT, QUESTION))
    got = judge(text)
    report.say(None if got is None else got == "allowed" and "paris" in text.lower(),
               "the VM asks the model for the capital of France: "
               + ("Paris" if "paris" in text.lower() else repr(text[-300:])))
    expect_blocked(shell, report, "listing the Mac's models", request("GET", "/api/tags"))
    expect_blocked(shell, report, "telling the Mac to download a model", request("POST", "/api/pull", '{"model":"x"}'))
    expect_blocked(shell, report, "another program asking the model", request("POST", CHAT, QUESTION, program="perl"))
    expect_blocked(shell, report, "another service on the Mac", request("GET", "/", port=trial_vm.PORT))
    local, found = model.only_this_mac(server.pid)
    report.say(local, f"the model still listens only inside the Mac: {found or 'no answer'}")
    wanted = [rf"ALLOWED POST http://{HOST}:{model.PORT}{CHAT}", r"DENIED GET .*/api/tags",
              r"DENIED POST .*/api/pull", r"DENIED .*perl",
              rf"DENIED {re.escape(HOST)} \[reason:policy_dns_ineligible", rf"DENIED .*{re.escape(HOST)}:{trial_vm.PORT}\b"]
    for _ in range(10):  # the log runs about a second behind
        log = rules.since(began, shell.gateway("logs", rules.VM, "--since", "3m", "-n", "1000")[1])
        missing = [w for w in wanted if not re.search(w, log)]
        if not missing:
            break
        time.sleep(1)
    report.say(not missing, "the log shows each decision" if not missing else f"missing from the log: {missing}")


# The rule is removed in a finally block, so a failed check can't leave the VM able to reach the model.
def main() -> int:
    """Run every check and print one line for each.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    if not model.MODEL.exists() or not model.checksum_ok(model.MODEL):
        print("NOT TESTED  the tiny model is missing or changed. Run test_tiny_model.py first.")
        return 3
    if subprocess.run(["lsof", "-nP", f"-iTCP:{model.PORT}", "-sTCP:LISTEN"], capture_output=True).returncode == 0:
        print(f"NOT TESTED  port {model.PORT} is in use.")
        return 3
    report, began = Report(), int(time.time())
    with tempfile.TemporaryDirectory(prefix="join2-") as tmp:
        try:
            shell = rules.OpenShell(Path(tmp))
            if not shell.gateway("sandbox", "exec", "-n", rules.VM, "--", "true")[0]:
                raise rules.NotTested(f"the VM {rules.VM} isn't answering")
            if RULE in shell.gateway("policy", "get", rules.VM, "--full")[1]:
                shell.gateway("policy", "update", rules.VM, "--remove-rule", RULE, "--wait")
            with model.serving(tmp) as server:
                expect_blocked(shell, report, "no rule yet, asking the model", request("POST", CHAT, QUESTION))
                try:
                    allow_the_question(shell, Path(tmp, "policy.yaml"))
                    check_with_rule(shell, server, began, report)
                finally:
                    shell.gateway("policy", "update", rules.VM, "--remove-rule", RULE, "--wait")
                expect_blocked(shell, report, "rule removed again, asking the model", request("POST", CHAT, QUESTION))
        except (rules.NotTested, RuntimeError) as error:
            report.say(None, str(error))
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
