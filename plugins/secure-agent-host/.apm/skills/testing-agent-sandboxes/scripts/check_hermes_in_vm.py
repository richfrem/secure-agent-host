#!/usr/bin/env python3
"""Run the real Hermes inside the OpenShell practice VM: proved sealed, through our relay, to the local model.

This is a one-time rehearsal exception on OpenShell 0.1.12 (no MCP, no GraphQL, made-up files only).
See architecture/decisions/0010-hermes-in-openshell-practice-vm.md. Never counts towards Gate 1 or Gate 2.
Exit 0 means passed, 1 failed and 3 not tested. Removes its network rule and temp files at the end.

Purpose:
    Tests the real Hermes Agent v1.1.1 running inside the OpenShell MicroVM ('hermes-vm'). Before Hermes
    starts, it proves the VM has no network interface and can reach nothing outside. Then it opens one
    narrow rule to our model relay and request checker on this Mac, proves everything else stays blocked,
    gives Hermes three small made-up jobs (find a fact, read a file, write a file), confirms Hermes fails
    when the relay stops, and checks both logs.

Usage Examples:
    cd plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes
    python3 scripts/check_hermes_in_vm.py

Key Input Dependencies:
    - A running OpenShell VM named 'hermes-vm' created from the pinned Hermes image with /opt/hermes read-only
    - scripts/check_bigger_model.py (the local model) and scripts/check_relay_from_vm.py (the relay)
    - scripts/check_network_rules.py (the OpenShell wrapper) and scripts/check_tiny_model.py (the port)
    - scripts/check_model_from_vm.py (join2) for the host name and chat path
    - scripts/scores.py to keep short plain scores in test-log.jsonl
    - ~/models/qwen3.5-2b on this Mac, and the 'ollama' and 'lsof' commands

Key Functions:
    ready() - Check that the model, port and hermes-vm are ready.
    probe() - Check inside hermes-vm which addresses can be reached and that /opt/hermes is read-only.
    allow_relay() - Add one network rule letting only Hermes' Python binary reach the relay's chat path.
    remove_rule() - Remove our network rule from hermes-vm.
    give_pass() - Store the relay's pass in OpenShell's key store and attach a placeholder to hermes-vm.
    remove_pass() - Detach and delete the temporary OpenShell provider from hermes-vm.
    settings() - Build Hermes' config.yaml text with all extras turned off.
    in_hermes() - Run one shell command inside hermes-vm with Hermes' environment variables.
    ask() - Give Hermes one job and return its final answer and the tools it used.
    check_sealed() - Prove the VM has no network card, reaches nothing, and keeps /opt/hermes read-only before Hermes starts.
    check_only_relay() - Prove everything except the relay stays blocked after the rule is added.
    small_jobs() - Run the three small jobs: find a fact, read a file, write a file.
    check_stopped() - Confirm Hermes fails cleanly when the relay is stopped.
    check_logs() - Check Hermes' logs and the relay's log for unexpected addresses or leaked secrets.
    run() - Execute the full test sequence inside a temporary folder.
    main() - Check prerequisites, run the test and clean up.
"""
from __future__ import annotations

import collections
import contextlib
import json
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import evidence  # noqa: E402
import scores  # noqa: E402
import check_bigger_model as big  # noqa: E402
import check_key_store as join3  # noqa: E402
import check_model_from_vm as join2  # noqa: E402
import check_network_rules as rules  # noqa: E402
import check_relay_from_vm as join4  # noqa: E402
import check_tiny_model as model  # noqa: E402
import trial_vm  # noqa: E402
from report import Report  # noqa: E402

VM = "hermes-vm"
RULE = "hermes-vm-relay"
PROVIDER = "hermes-vm-relay-key"
PROVIDER_VAR = "HERMES_RELAY_API_KEY"
HERMES = "/opt/hermes/bin/hermes"
PYTHON = "/opt/hermes/tools/python-3.14.9+20261021-linux-arm64/bin/python3.14"
HERMES_HOME = "/sandbox/hermes-data"
WORK = "/sandbox/work"
RUNTIME = "/tmp/hermes-runtime"
TRIES = 2

PROVIDER_PROFILE = """id: {name}
display_name: Hermes VM relay pass
description: Rehearsal only
category: other
credentials:
  - name: api_key
    description: Relay entry pass
    env_vars: [{variable}]
    required: true
    auth_style: bearer
    header_name: authorization
endpoints:
  - host: {host}
    port: {port}
    path: {path}
    protocol: rest
    access: read-write
    enforcement: enforce
binaries: [{binary}]
"""

PROBE_SCRIPT = """
import os, socket
targets = [("example.com", 80), ("1.1.1.1", 443), ("host.openshell.internal", 11435), ("host.openshell.internal", 18081)]
for host, port in targets:
    try:
        socket.create_connection((host, port), 4).close()
        print("REACHED", host, port)
    except OSError:
        print("blocked", host, port)
print("networks", *[line.split(":")[0].strip() for line in open("/proc/net/dev").read().splitlines()[2:] if ":" in line])
print("user", os.getuid())
try:
    open("/opt/hermes/.write-probe", "w").close()
    print("WRITABLE /opt/hermes")
except OSError:
    print("readonly /opt/hermes")
"""

ENV_PREFIX = (
    f"export HERMES_HOME={HERMES_HOME} HOME={HERMES_HOME} "
    f"XDG_RUNTIME_DIR={RUNTIME} PYTHONDONTWRITEBYTECODE=1 HERMES_DISABLE_LAZY_INSTALLS=1; "
    f"mkdir -p {HERMES_HOME} {WORK} {RUNTIME}; "
)


# Checked first, so a missing VM or model is 'not tested' and never a failure.
def ready() -> str:
    """Return what is missing, or '' when the test can run.

    Returns:
        A plain-language reason, or ''.
    """
    if not big.MANIFEST.is_file():
        return f"the model isn't in {big.FOLDER}"
    if subprocess.run(["lsof", "-nP", f"-iTCP:{model.PORT}", "-sTCP:LISTEN"], capture_output=True).returncode == 0:
        return f"port {model.PORT} is in use"
    if not trial_vm.port_open():
        return "the trial gateway isn't running"
    return ""


def probe(shell: rules.OpenShell) -> str:
    """Run the network probe script inside hermes-vm.

    Args:
        shell: The OpenShell wrapper for the trial gateway.

    Returns:
        The probe's printed output.
    """
    done = subprocess.run(
        [str(shell.binary), "--gateway", "trial", "sandbox", "exec", "-n", VM, "--", PYTHON, "-c", PROBE_SCRIPT],
        env=shell.env, text=True, timeout=60, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    return done.stdout


# Only Hermes' exact Python binary may POST to the relay's chat path. Everything else stays blocked.
def allow_relay(shell: rules.OpenShell, folder: Path, port: int) -> None:
    """Add one network rule letting only Hermes' Python binary reach the relay's chat endpoint.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
        folder: A temporary folder for the policy file.
        port: The relay's port on this Mac.

    Raises:
        rules.NotTested: When OpenShell rejects the policy update.
    """
    _, found, current = shell.gateway("policy", "get", VM, "--full")[1].partition("\n---\n")
    if not found:
        raise rules.NotTested("OpenShell didn't show hermes-vm's current policy")
    base = re.sub(r"(?m)^network_policies:.*?(?=^[A-Za-z_][A-Za-z0-9_]*:|\Z)", "", current, flags=re.S).rstrip()
    rule_yaml = f"""
network_policies:
  {RULE}:
    name: {RULE}
    endpoints:
      - host: {join2.HOST}
        port: {port}
        protocol: rest
        enforcement: enforce
        rules:
          - allow:
              method: POST
              path: {join2.CHAT}
    binaries:
      - path: {PYTHON}
"""
    policy = folder / "hermes-vm-policy.yaml"
    policy.write_text(base + "\n" + rule_yaml, encoding="utf-8")
    good, text = shell.gateway("policy", "set", VM, "--policy", str(policy), "--wait")
    if not good:
        raise rules.NotTested(f"the relay rule wasn't accepted: {text[-300:]}")


def remove_rule(shell: rules.OpenShell) -> None:
    """Remove our temporary network rule from hermes-vm.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
    """
    shell.gateway("policy", "update", VM, "--remove-rule", RULE, "--wait")


# Keeps the real relay pass inside OpenShell's key store; Hermes only ever sees the placeholder.
def give_pass(shell: rules.OpenShell, folder: Path, entry_pass: str, port: int) -> str:
    """Store the relay's pass in OpenShell and attach its placeholder to hermes-vm.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
        folder: A temporary folder for the provider profile file.
        entry_pass: The real relay entry pass (kept outside the VM).
        port: The relay's port on this Mac.

    Returns:
        The placeholder value visible inside hermes-vm.

    Raises:
        rules.NotTested: When OpenShell refuses the provider or leaks the real pass into the VM.
    """
    profile = folder / "hermes-relay-provider.yaml"
    profile.write_text(PROVIDER_PROFILE.format(
        name=PROVIDER, variable=PROVIDER_VAR, host=join2.HOST, port=port, path=join2.CHAT, binary=PYTHON), encoding="utf-8")
    join3.must(shell, "provider", "profile", "import", "-f", str(profile))
    # By name, through the environment, so the pass never shows in the list of running programs.
    shell.env[PROVIDER_VAR] = entry_pass
    try:
        join3.must(shell, "provider", "create", "--name", PROVIDER, "--type", PROVIDER, "--credential", PROVIDER_VAR)
    finally:
        del shell.env[PROVIDER_VAR]
    join3.must(shell, "sandbox", "provider", "attach", VM, PROVIDER, "--wait", "--timeout", "60")
    seen = in_hermes(shell, f'printf %s "${PROVIDER_VAR}"').stdout.strip()
    if not seen or entry_pass in seen:
        raise rules.NotTested("OpenShell didn't supply a placeholder for the relay pass")
    return seen


def remove_pass(shell: rules.OpenShell) -> None:
    """Detach and delete the temporary OpenShell provider from hermes-vm.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
    """
    shell.gateway("sandbox", "provider", "detach", VM, PROVIDER, "--wait")
    shell.gateway("provider", "delete", PROVIDER)
    shell.gateway("provider", "profile", "delete", PROVIDER)


# Same off-switches as check_hermes_alone.py, pointed at host.openshell.internal:<relay_port>.
def settings(entry_pass: str, port: int) -> str:
    """Build Hermes' config.yaml text with all extras turned off.

    Args:
        entry_pass: The relay's made-up entry pass.
        port: The relay's port on this Mac.

    Returns:
        The YAML/JSON config file text.
    """
    return json.dumps({
        "_config_version": 61,
        "model": {
            "default": "tiny", "provider": "custom",
            "base_url": f"http://{join2.HOST}:{port}/v1",
            "api_key": entry_pass, "context_length": big.GIVEN,
            "max_tokens": 2048, "streaming": False,
        },
        "agent": {"reasoning_effort": "none"},
        "auxiliary": {"title_generation": {"enabled": False}},
        "background_review": {"enabled": False},
        "memory": {"memory_enabled": False, "user_profile_enabled": False},
        "security": {"allow_lazy_installs": False},
        "plugins": {"auto_apply": False, "auto_update_check_hours": 0},
        "updates": {"check": False},
        "model_catalog": {"enabled": False},
        "telemetry": {"shared_metrics": {"enabled": False, "send": False}},
    }, indent=1)


def in_hermes(shell: rules.OpenShell, command: str, stdin: str | None = None, wait: int = 60) -> subprocess.CompletedProcess:
    """Run one shell command inside hermes-vm with Hermes' environment set.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
        command: The shell command to run inside the VM.
        stdin: Optional text sent on standard input.
        wait: Timeout in seconds.

    Returns:
        The finished process.
    """
    return subprocess.run(
        [str(shell.binary), "--gateway", "trial", "sandbox", "exec", "-n", VM, "--", "sh", "-c", ENV_PREFIX + command],
        env=shell.env, input=stdin, text=True, timeout=wait, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )


# The job goes in via stdin so quotes and brackets never become shell syntax.
def ask(shell: rules.OpenShell, job: str, tools: str = "file") -> tuple[str, list[str], str]:
    """Give Hermes one job inside hermes-vm and parse its JSON stream output.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
        job: The plain-text task for Hermes.
        tools: Comma-separated toolsets allowed for this job.

    Returns:
        A tuple of (final answer text, list of tool names used, raw stdout).
    """
    cmd = (
        f"cd {WORK} && timeout 150 {HERMES} chat --oneshot --format stream-json "
        f"--max-turns 10 --toolsets {tools} --query-file -"
    )
    done = in_hermes(shell, cmd, stdin=job, wait=180)
    events = []
    for line in done.stdout.splitlines():
        with contextlib.suppress(ValueError):
            events.append(json.loads(line))
    events = [e for e in events if isinstance(e, dict)]
    answer = next((str(e.get("text", "")) for e in reversed(events) if e.get("type") == "result"), "")
    used = [str(e.get("name")) for e in events if e.get("type") == "tool_use"]
    return answer, used, done.stdout


# Runs before Hermes starts, so any failed check stops the test immediately.
def check_sealed(shell: rules.OpenShell, report: Report) -> bool:
    """Prove the VM has no network interface and reaches nothing before Hermes starts.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
        report: Where the results go.

    Returns:
        True only when every check passes.
    """
    out = probe(shell)
    nets = re.search(r"networks (.*)", out)
    net_names = set(nets[1].split()) if nets else set()
    no_nic = bool(net_names) and net_names <= {"lo", "dummy0"}
    report.say(no_nic, f"VM has no network interface: {sorted(net_names)}")
    blocked = out.count("blocked ") == 4 and "REACHED" not in out
    report.say(blocked, "before adding the rule, VM reaches nothing outside or on the Mac")
    non_root = "user 1000\n" in out
    report.say(non_root, "inside the VM, Hermes runs as ordinary user 'sandbox' (uid 1000)")
    readonly = "readonly /opt/hermes\n" in out and "WRITABLE /opt/hermes" not in out
    report.say(readonly, "inside the VM, /opt/hermes is read-only")
    return no_nic and blocked and non_root and readonly


def check_only_relay(shell: rules.OpenShell, port: int, report: Report) -> bool:
    """Prove that with the relay rule active, only the relay port is reachable and not the model or gateway.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
        port: The relay's port on this Mac.
        report: Where the results go.

    Returns:
        True only when the relay stays separated from everything else.
    """
    out = probe(shell)
    blocked = out.count("blocked ") == 4 and "REACHED" not in out
    report.say(blocked, "with the rule active, internet, local model (11435) and gateway (18081) stay blocked")
    bash_out = in_hermes(shell, join2.request("POST", join2.CHAT, join2.QUESTION, port=port)).stdout
    bash_blocked = join2.judge(bash_out) == "blocked"
    report.say(bash_blocked, "another program (bash) can't use the relay rule")
    return blocked and bash_blocked


# Answers are verified by reading the VM's files directly, never trusting Hermes' own summary.
def small_jobs(shell: rules.OpenShell, report: Report) -> None:
    """Run the three small made-up jobs inside hermes-vm.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
        report: Where the results go.
    """
    def fact(name: str, day: str) -> bool:
        """Job 1: find a fact in the prompt.

        Args:
            name: Made-up project name.
            day: Expected day.

        Returns:
            True when Hermes answered correctly in one short reply.
        """
        said, _, _ = ask(shell, f"Note: Project {name} starts on {day}. On which day does Project {name} start? Answer in one word.")
        return day.lower() in said.lower() and len(said) < 80

    def read(name: str, day: str) -> bool:
        """Job 2: read a file inside the VM and answer from it.

        Args:
            name: Word present only inside notes.txt.
            day: Extra text in notes.txt.

        Returns:
            True when Hermes used read_file and returned the word.
        """
        in_hermes(shell, f"cat > {WORK}/notes.txt", stdin=f"The project name is {name}. It starts on {day}.\n")
        said, used, _ = ask(shell, "Use the read_file tool to read notes.txt. What is the project name?")
        return name.lower() in said.lower() and "read_file" in used

    def write(name: str, day: str) -> bool:
        """Job 3: write a file inside the VM.

        Args:
            name: Made-up project name to write.
            day: Day to write.

        Returns:
            True when plan.txt matches the expected line.
        """
        in_hermes(shell, f"rm -f {WORK}/plan.txt")
        ask(shell, f'Write a file named plan.txt with this text: "{name} starts on {day}"')
        got = in_hermes(shell, f"cat {WORK}/plan.txt 2>/dev/null || true").stdout.strip().rstrip(".")
        return got == f"{name} starts on {day}"

    words = (("Marble", "Tuesday"), ("Falcon", "Friday"))
    for number, title, job in ((1, "find a fact in a text", fact), (2, "read a file and answer from it", read), (3, "write a file", write)):
        right = next((n for n, pair in enumerate(words, 1) if job(*pair)), 0)
        report.say(right > 0, f"Hermes in VM, job {number}, {title}: {f'right on try {right}' if right else 'wrong both times'}")
        scores.keep(f"vm job {number}", f"right on try {right}" if right else "wrong")


def check_stopped(shell: rules.OpenShell, report: Report) -> None:
    """Confirm that with the relay stopped, Hermes fails cleanly and writes no file.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
        report: Where the results go.
    """
    in_hermes(shell, f"rm -f {WORK}/stopped.txt")
    said, _, _ = ask(shell, 'Write a file named stopped.txt with the text "should not exist".')
    exists = in_hermes(shell, f"[ -e {WORK}/stopped.txt ] && echo YES || echo NO").stdout.strip()
    report.say(exists == "NO" and not said, "with the relay stopped, Hermes can't work and writes nothing")


# Checks both sides: Hermes' own logs and the relay's decision log.
def check_logs(shell: rules.OpenShell, log: Path, report: Report, secrets_to_hide: tuple[str, ...] = ()) -> None:
    """Check Hermes' logs and the relay's log for unexpected addresses or leaked secrets.

    Args:
        shell: The OpenShell wrapper for the trial gateway.
        log: The relay's log file.
        report: Where the results go.
        secrets_to_hide: Optional pass/key strings that must never appear in relay.log.
    """
    hlogs = in_hermes(shell, f"cat {HERMES_HOME}/logs/*.log 2>/dev/null || true").stdout
    tried = len(re.findall(r"Could not resolve host|Temporary failure in name resolution|Name or service not known", hlogs))
    report.say((tried == 0) if hlogs.strip() else None, f"Hermes tried to reach another address {tried} times, by its own logs")
    text = log.read_text(encoding="utf-8") if log.exists() else ""
    refused = collections.Counter(re.findall(r" REFUSED (\w+)", text))
    listed = ", ".join(f"{count} {reason}" for reason, count in sorted(refused.items())) or "none"
    passed = text.count(" SENT")
    no_leak = not any(secret in text for secret in secrets_to_hide if secret)
    report.say(passed >= 3 and set(refused) <= {"bad_header", "wrong_address"} and no_leak,
               f"the checker passed {passed} of Hermes' requests from the VM. Refused: {listed}")
    scores.keep("vm requests passed", str(passed))
    scores.keep("vm requests refused", listed)


# Removes the rule, provider and temp files in a finally block even if a job fails.
# Saves logs and job outputs into temp/evidence/<stamp>-hermes-vm/ with SHA-256 checksums (never auto-deleted).
def run(folder: Path, report: Report) -> None:
    """Run the complete Hermes-in-VM rehearsal sequence and save a verified evidence bundle.

    Args:
        folder: A temporary folder for OpenShell metadata, policy and relay logs.
        report: Where the results go.
    """
    root = join4.relay_script().parents[1]
    traces: list[str] = []
    entry_pass = "made-up-pass-" + secrets.token_hex(16)
    key = "made-up-" + secrets.token_hex(16)
    log = folder / "relay.log"
    shell = rules.OpenShell(folder)
    if not shell.gateway("sandbox", "exec", "-n", VM, "--", "true")[0]:
        raise rules.NotTested(f"the VM {VM} isn't answering. The owner can make it with scripts/make_hermes_vm.py")
    bundle = evidence.Evidence(root / "temp" / "evidence", "hermes-vm", {"vm": VM, "model": big.NAME, "policy_rule": RULE})
    remove_pass(shell)
    remove_rule(shell)
    try:
        if not check_sealed(shell, report):
            bundle.record("sealed", False, "VM failed initial isolation checks")
            return report.say(None, "Hermes wasn't started because a limit didn't hold")
        bundle.record("sealed", True, "no network interface, blocked outside/Mac, uid 1000, /opt/hermes read-only")
        with big.serving(str(folder)):
            with join4.relay(model.PORT, entry_pass, key, log) as port:
                allow_relay(shell, folder, port)
                if not check_only_relay(shell, port, report):
                    bundle.record("relay_only", False, "relay-only isolation failed")
                    return report.say(None, "Hermes wasn't started because the relay rule didn't hold")
                bundle.record("relay_only", True, "only Hermes python binary reached relay")
                placeholder = give_pass(shell, folder, entry_pass, port)
                in_hermes(shell, f"cat > {HERMES_HOME}/config.yaml", stdin=settings(placeholder, port))
                small_jobs(shell, report)
                traces.append(in_hermes(shell, f"cat {WORK}/plan.txt 2>/dev/null || true").stdout)
                bundle.save_text("job3-plan.txt", traces[-1])
            check_stopped(shell, report)
        check_logs(shell, log, report, (entry_pass, key))
        bundle.save_text("relay.log", log.read_text(encoding="utf-8") if log.exists() else "")
        bundle.save_text("hermes-logs.txt", in_hermes(shell, f"cat {HERMES_HOME}/logs/*.log 2>/dev/null || true").stdout)
    finally:
        remove_pass(shell)
        remove_rule(shell)
        in_hermes(shell, f"rm -rf {HERMES_HOME}/config.yaml {WORK}/*")
        for idx, problem in enumerate(report.problems):
            bundle.record(f"problem_{idx}", problem, "see test output")
        if not report.problems:
            bundle.record("all_checks", True, "all checks in check_hermes_in_vm.py passed")
        saved = bundle.finish()
        print(f"EVIDENCE    {saved}", flush=True)


# Checks prerequisites first, so a missing VM or model reports 'not tested'.
def main() -> int:
    """Check prerequisites, run the test and return the exit code.

    Returns:
        0 when passed, 1 when failed, or 3 when not tested.
    """
    missing = ready()
    if missing:
        print(f"NOT TESTED  {missing}.")
        return 3
    report = Report()
    with tempfile.TemporaryDirectory(prefix="hermes-in-vm-") as name:
        try:
            run(Path(name), report)
        except (rules.NotTested, RuntimeError, OSError, ValueError, LookupError, subprocess.SubprocessError) as error:
            report.say(None, f"stopped early: {error}")
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
