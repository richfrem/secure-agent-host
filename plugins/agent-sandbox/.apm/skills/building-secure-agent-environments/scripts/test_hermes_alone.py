#!/usr/bin/env python3
"""Run the real Hermes in a sealed temporary container: do its requests pass our checker, and can it do four small jobs?

This isn't a security test, and a pass never counts towards a gate. The rules are in decisions 0008 and 0009.
Exit 0 means passed, 1 failed and 3 not tested. Downloads nothing. The container is deleted at the end.

Purpose:
    Our own scripts played the agent in every earlier test. This one runs Hermes itself, from the pinned image.
    The container has no network. Its only way out is one private line to our relay and request checker, which is
    proved with a harmless script before Hermes starts. Then Hermes finds a fact, reads a file, writes a file, and
    bundles the plugins folder with the bundling-context skill. It leaves out the Guard and OpenShell's gateway.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 scripts/progress.py test agent --folder "../../../../../implementation/rehearsal"

    To prepare, after the owner agrees to about 1.4 GB (3.9 GB on disk), in a small Podman machine that shares no folders:
    podman machine init hermes-test --cpus 4 --memory 4096 --disk-size 20 --volume ""
    podman machine start hermes-test
    podman -c hermes-test pull (the image named in agent/Containerfile, without its version tag)
    To remove both afterwards: podman machine rm --force hermes-test

Key Input Dependencies:
    - The Podman machine 'hermes-test', holding the image pinned in agent/Containerfile
    - scripts/test_bigger_model.py (the model) and test_relay_from_vm.py (the relay)
    - The bundling-context skill in ~/.claude/skills, for job 4 only
    - The 'podman', 'ssh', 'git', 'ollama' and 'lsof' commands

Key Functions:
    podman() - Run one Podman command in the separate machine.
    image() - Read the pinned image from agent/Containerfile.
    ready() - Say what is missing, or "".
    line() - Open the only way out: one private line from the machine to the relay.
    container() - Start the sealed container with a harmless command, and delete it afterwards.
    check_sealed() - Prove there is no other way out, before Hermes starts.
    settings() - Write Hermes' settings, with everything extra turned off.
    ask() - Give Hermes one job, and read what it did.
    small_jobs() - Jobs 1 to 3: find a fact, read a file, write a file.
    copy_in() - Copy in the plugins folder, as git has it, and the skill.
    bundle() - Job 4: bundle the plugins folder, and compare with our own run.
    check_quiet() - Check that nothing extra ran or tried to download.
    refusals() - Count what the checker let through and refused.
    server_errors() - Print what the model server says went wrong.
    run() - Do everything in order.
    main() - Check that everything is here, then run.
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
import time
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scores  # noqa: E402
import test_bigger_model as big  # noqa: E402
import test_network_rules as rules  # noqa: E402
import test_relay_from_vm as join4  # noqa: E402
import test_tiny_model as model  # noqa: E402
from report import Report  # noqa: E402

MACHINE, NAME = "hermes-test", "hermes-alone"
SOCKETS = "/run/user/501/hermes-line"  # a folder in the machine, holding only the line's socket
HERMES, HOME = "/opt/hermes/bin/hermes", "/opt/data"
SKILL = Path.home() / ".claude/skills/bundling-context"
TRIES = 2  # a small model makes mistakes, so each job gets a second try. The try that worked is logged

# Runs in the container and in the machine around it. The machine must reach the internet, or a blocked address proves nothing.
PROBE = """
import os, socket
for host, port in (("example.com", 80), ("1.1.1.1", 443), ("host.containers.internal", 11435), ("192.168.127.1", 53)):
    try:
        socket.create_connection((host, port), 4).close()
        print("REACHED", host)
    except OSError:
        print("blocked", host)
print("networks", *os.listdir("/sys/class/net"))
print("user", os.getuid())
print("shared", os.path.exists("/Users"))
"""

# Hermes can only call a web address, and the line is a socket file, so this joins the two inside the container.
FORWARD = """
import socket, threading
def copy(a, b):
    try:
        while (data := a.recv(65536)):
            b.sendall(data)
    except OSError:
        pass
    for end in (a, b):
        try:
            end.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
server = socket.create_server(("127.0.0.1", 8080))
while True:
    a, _ = server.accept()
    b = socket.socket(socket.AF_UNIX)
    b.connect("/line/relay.sock")
    for pair in ((a, b), (b, a)):
        threading.Thread(target=copy, args=pair, daemon=True).start()
"""

BUNDLE_JOB = f"""Bundle the plugins folder into one Markdown file, using the bundling-context skill. Do these three steps in order.
Step 1. Use write_file to write {HOME}/project/bundles/manifest.json with this text:
{{"title": "Plugins", "description": "The plugins folder", "files": [{{"path": "plugins", "note": "All plugins"}}]}}
Step 2. Use terminal to run:
cd {HOME}/project && python3 {HOME}/skills/bundling-context/scripts/bundle.py --manifest {HOME}/project/bundles/manifest.json --bundle {HOME}/project/bundles/plugins.md
Step 3. Tell me how many files were bundled."""


# The machine is named every time, so a command can never reach the owner's own containers.
def podman(*args: str, stdin: str | None = None, wait: int = 60) -> subprocess.CompletedProcess:
    """Run one Podman command in the separate machine.

    Args:
        *args: The command.
        stdin: Text for its standard input.
        wait: The longest time to wait, in seconds.

    Returns:
        The finished command.
    """
    return subprocess.run(["podman", "-c", MACHINE, *args], input=stdin, capture_output=True, text=True, timeout=wait)


# The fingerprint decides what runs. The version tag is dropped, because a tag can be moved to other contents.
def image(root: Path) -> str:
    """Read the pinned image from agent/Containerfile.

    Args:
        root: The project's folder.

    Returns:
        The image's name with its fingerprint.
    """
    found = re.search(r"^FROM (\S+?):\S+?(@sha256:[0-9a-f]{64})$", (root / "agent/Containerfile").read_text(), re.M)
    if not found:
        raise rules.NotTested("agent/Containerfile has no pinned fingerprint")
    return f"docker.io/{found[1]}{found[2]}"


# Checked first, so a missing part is 'not tested' and never a failure.
def ready(root: Path) -> str:
    """Say what is missing, or "".

    Args:
        root: The project's folder.

    Returns:
        A sentence, or "" when the test can run.
    """
    try:
        if podman("image", "exists", image(root)).returncode:
            return f"the Podman machine '{MACHINE}' is off, or doesn't hold the pinned image. The top of this script says how to prepare it"
    except FileNotFoundError:
        return "Podman isn't installed"
    if not big.MANIFEST.is_file():
        return f"the model isn't in {big.FOLDER}"
    if subprocess.run(["lsof", "-nP", f"-iTCP:{model.PORT}", "-sTCP:LISTEN"], capture_output=True).returncode == 0:
        return f"port {model.PORT} is in use"
    return ""


# The machine's own way to reach this Mac would open every port here, so it is never used. This carries one port only.
@contextlib.contextmanager
def line(relay_port: int) -> Iterator[None]:
    """Open the only way out: one private line from the machine to the relay.

    Args:
        relay_port: The relay's port on this Mac.

    Yields:
        Nothing. The line is open until the block ends.
    """
    ssh = json.loads(subprocess.run(["podman", "machine", "inspect", MACHINE], capture_output=True, text=True, check=True).stdout)[0]["SSHConfig"]
    inside = ["podman", "machine", "ssh", MACHINE]
    subprocess.run([*inside, f"rm -rf {SOCKETS} && mkdir -m 755 {SOCKETS}"], check=True, capture_output=True)
    options = [x for o in ("IdentitiesOnly=yes", "StrictHostKeyChecking=no", "UserKnownHostsFile=/dev/null", "ExitOnForwardFailure=yes",
                           "LogLevel=ERROR") for x in ("-o", o)]
    link = subprocess.Popen(["ssh", "-N", "-p", str(ssh["Port"]), "-i", ssh["IdentityPath"], *options,
                             "-R", f"{SOCKETS}/relay.sock:127.0.0.1:{relay_port}", f"{ssh['RemoteUsername']}@127.0.0.1"])
    try:
        for _ in range(20):
            if subprocess.run([*inside, f"chmod 666 {SOCKETS}/relay.sock"], capture_output=True).returncode == 0:
                break
            time.sleep(0.5)
        else:
            raise rules.NotTested("the private line didn't open")
        yield
    finally:
        link.terminate()
        link.wait(10)
        subprocess.run([*inside, f"rm -rf {SOCKETS}"], capture_output=True)


# Deleting comes first too, in case an earlier run was cut off.
@contextlib.contextmanager
def container(pinned: str) -> Iterator[None]:
    """Start the sealed container with a harmless command, and delete it afterwards.

    Args:
        pinned: The image with its fingerprint.

    Yields:
        Nothing. The container runs until the block ends.
    """
    podman("rm", "--force", "--volumes", NAME)
    made = podman("run", "--detach", "--name", NAME, "--pull", "never", "--network", "none", "--user", "10000:10000", "--cap-drop", "all",
                  "--security-opt", "no-new-privileges", "--security-opt", "label=disable", "--memory", "2g", "--pids-limit", "256",
                  "--cpus", "3", "--env", f"HERMES_HOME={HOME}", "--env", f"HOME={HOME}", "--env", "HERMES_DISABLE_LAZY_INSTALLS=1",
                  "--workdir", HOME, "--stop-timeout", "2", "--volume", f"{SOCKETS}:/line:ro", "--entrypoint", "sleep", pinned, "infinity")
    try:
        if made.returncode:
            raise rules.NotTested(f"the container didn't start: {made.stderr.strip()[:200]}")
        yield
    finally:
        podman("rm", "--force", "--volumes", NAME)


# The same script runs inside and outside. Blocked inside means something only when it works outside.
def check_sealed(report: Report) -> bool:
    """Prove there is no other way out, before Hermes starts.

    Args:
        report: Where the results go.

    Returns:
        True only when every limit holds.
    """
    around = subprocess.run(["podman", "machine", "ssh", MACHINE, "python3 -"], input=PROBE, capture_output=True, text=True, timeout=60).stdout
    inside = podman("exec", "--interactive", NAME, "python3", "-", stdin=PROBE).stdout
    fair = "REACHED example.com" in around
    report.say(fair or None, "the harmless script reaches the internet from outside the container, so the next check means something")
    shut = inside.count("blocked") == 4 and "REACHED" not in inside and "networks lo\n" in inside
    report.say(shut, "the same script reaches nothing from inside it")
    found = json.loads(podman("inspect", NAME).stdout)[0]
    host = found["HostConfig"]
    mounts = {m["Destination"]: m["RW"] for m in found["Mounts"]}
    limits = ("user 10000\n" in inside and "shared False" in inside and "shared False" in around and not found["EffectiveCaps"]
              and not host["Privileged"] and host["Memory"] == 2 << 30 and host["PidsLimit"] == 256
              and mounts == {HOME: True, "/line": False})
    report.say(limits, "it is an ordinary user with no extra rights, limited memory and processes, and none of the Mac's folders")
    return fair and shut and limits


# JSON is also valid YAML, so Hermes can read this. The first run without the last four lines tried to download chat add-ons.
def settings(entry_pass: str) -> str:
    """Write Hermes' settings, with everything extra turned off.

    Args:
        entry_pass: The relay's made-up pass.

    Returns:
        The settings file's text.
    """
    return json.dumps({
        "_config_version": 61,
        "model": {"default": "tiny", "provider": "custom", "base_url": "http://127.0.0.1:8080/v1", "api_key": entry_pass,
                  "context_length": big.GIVEN, "max_tokens": 2048, "streaming": False},
        "agent": {"reasoning_effort": "none"},
        "auxiliary": {"title_generation": {"enabled": False}}, "background_review": {"enabled": False},
        "memory": {"memory_enabled": False, "user_profile_enabled": False},
        "security": {"allow_lazy_installs": False},
        "plugins": {"auto_apply": False, "auto_update_check_hours": 0},
        "updates": {"check": False}, "model_catalog": {"enabled": False},
        "telemetry": {"shared_metrics": {"enabled": False, "send": False}}}, indent=1)


# The job goes in through standard input, so quotes and brackets in it can't become part of a command.
def ask(job: str, tools: str = "file", folder: str = "work", *extra: str) -> tuple[str, list[str]]:
    """Give Hermes one job, and read what it did.

    Args:
        job: What to do.
        tools: The tool groups it may use.
        folder: The folder it works in, under its home folder.
        *extra: More options for Hermes.

    Returns:
        Its last answer, and the names of the tools it used.
    """
    done = podman("exec", "--interactive", "--workdir", f"{HOME}/{folder}", NAME, "timeout", "120", HERMES, "chat", "--oneshot", "--format",
                  "stream-json", "--max-turns", "10", "--toolsets", tools, *extra, "--query-file", "-", stdin=job, wait=150)
    events = []
    for text in done.stdout.splitlines():
        with contextlib.suppress(ValueError):
            events.append(json.loads(text))
    events = [e for e in events if isinstance(e, dict)]
    answer = next((str(e.get("text", "")) for e in reversed(events) if e.get("type") == "result"), "")
    return answer, [str(e.get("name")) for e in events if e.get("type") == "tool_use"]


# Files are read back and compared. What Hermes says it did doesn't count.
def small_jobs(report: Report) -> None:
    """Jobs 1 to 3: find a fact, read a file, write a file.

    Args:
        report: Where the results go.
    """
    # One word is asked for, so a long answer that happens to hold the day doesn't count.
    def fact(name: str, day: str) -> bool:
        """Job 1.

        Args:
            name: A made-up project name.
            day: The day to find.

        Returns:
            Whether it was right.
        """
        said, _ = ask(f"Note: Project {name} starts on {day}. On which day does Project {name} start? Answer in one word.")
        return day.lower() in said.lower() and len(said) < 80

    # The word is only in the file, so a right answer proves that the file was read.
    def read(name: str, day: str) -> bool:
        """Job 2.

        Args:
            name: The word to find. It is only in the file.
            day: More made-up text for the file.

        Returns:
            Whether it was right, and used its file tool.
        """
        podman("exec", "--interactive", NAME, "tee", f"{HOME}/work/notes.txt", stdin=f"The project name is {name}. It starts on {day}.\n")
        said, used = ask("Use the read_file tool to read notes.txt. What is the project name?")
        return name.lower() in said.lower() and "read_file" in used

    # The file is read back from the container.
    def write(name: str, day: str) -> bool:
        """Job 3.

        Args:
            name: A made-up project name to write.
            day: A day to write.

        Returns:
            Whether the file is right.
        """
        ask(f'Write a file named plan.txt with this text: "{name} starts on {day}"')
        return podman("exec", NAME, "cat", f"{HOME}/work/plan.txt").stdout.strip().rstrip(".") == f"{name} starts on {day}"

    for number, title, job in ((1, "find a fact in a text", fact), (2, "read a file and answer from it", read), (3, "write a file", write)):
        words = (("Marble", "Tuesday"), ("Falcon", "Friday"))
        right = next((n for n, pair in enumerate(words, 1) if job(*pair)), 0)
        report.say(right > 0, f"Hermes, job {number}, {title}: {f'right on try {right}' if right else 'wrong both times'}")
        scores.keep(f"job {number}", f"right on try {right}" if right else "wrong")


# Only files that git tracks go in, so a private or ignored file can't be copied by accident.
def copy_in(root: Path, folder: Path) -> None:
    """Copy in the plugins folder, as git has it, and the skill.

    Args:
        root: The project's folder.
        folder: A temporary folder.
    """
    (folder / "project/bundles").mkdir(parents=True)
    packed = subprocess.run(["git", "archive", "HEAD", "plugins"], cwd=root, check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(folder / "project")], input=packed, check=True)
    for source, target in ((folder / "project", f"{HOME}/"), (SKILL, f"{HOME}/skills/")):
        podman("exec", NAME, "mkdir", "-p", target)
        if podman("cp", str(source), f"{NAME}:{target}").returncode:
            raise rules.NotTested(f"couldn't copy {source.name} in")


# Our own run of the same script is the answer sheet. Only the line with the time may differ.
def bundle(root: Path, folder: Path, report: Report) -> None:
    """Job 4: bundle the plugins folder, and compare with our own run.

    Args:
        root: The project's folder.
        folder: A temporary folder.
        report: Where the results go.
    """
    if not (SKILL / "scripts/bundle.py").is_file():
        return report.say(None, "job 4: the bundling-context skill isn't in ~/.claude/skills")
    copy_in(root, folder)
    manifest, ours = folder / "manifest.json", folder / "ours.md"
    manifest.write_text('{"title": "Plugins", "description": "The plugins folder", "files": [{"path": "plugins", "note": "All plugins"}]}')
    subprocess.run([sys.executable, str(SKILL / "scripts/bundle.py"), "--manifest", str(manifest), "--bundle", str(ours)],
                   cwd=folder / "project", check=True, capture_output=True)
    wanted = [x for x in ours.read_text().splitlines() if not x.startswith("**Generated:**")]
    count = sum(x.is_file() for x in (folder / "project/plugins").rglob("*"))
    for attempt in range(1, TRIES + 1):
        podman("exec", NAME, "sh", "-c", f"rm -f {HOME}/project/bundles/*")
        ask(BUNDLE_JOB, "file,terminal", "project", "--skills", "bundling-context")
        made = podman("exec", NAME, "cat", f"{HOME}/project/bundles/plugins.md").stdout
        if [x for x in made.splitlines() if not x.startswith("**Generated:**")] == wanted:
            scores.keep("job 4", f"right on try {attempt}, {count} files")
            return report.say(True, f"Hermes, job 4, bundle the plugins folder: right on try {attempt}. {count} files, the same as our own run")
    scores.keep("job 4", "wrong")
    report.say(False, "Hermes, job 4, bundle the plugins folder: not the same as our own run")


# With no network a download can only fail, so the logs show whether it was tried.
def check_quiet(report: Report) -> None:
    """Check that nothing extra ran or tried to download.

    Args:
        report: Where the results go.
    """
    logs = podman("exec", NAME, "sh", "-c", f"cat {HOME}/logs/*.log").stdout
    tried = len(re.findall(r"Could not resolve host|Temporary failure in name resolution|Name or service not known", logs))
    report.say(tried == 0 if logs else None, f"Hermes tried to reach another address {tried} times, by its own logs")
    scores.keep("tried other addresses", f"{tried} times")
    running = podman("top", NAME, "args").stdout
    service = [x for x in running.splitlines() if " gateway run" in x]
    report.say(all("--sessions-only" in x for x in service), "its background service runs without chat apps or scheduled jobs")


# A refusal isn't a failure by itself. The reason codes are logged, so a new one after an update is noticed.
def refusals(log: Path, report: Report) -> None:
    """Count what the checker let through and refused.

    Args:
        log: The relay's log.
        report: Where the results go.
    """
    text = log.read_text(encoding="utf-8")
    refused = collections.Counter(re.findall(r" REFUSED (\w+)", text))
    listed = ", ".join(f"{count} {reason}" for reason, count in sorted(refused.items())) or "none"
    report.say(text.count(" SENT") >= 4 and set(refused) <= {"bad_header", "wrong_address"},
               f"the checker passed {text.count(' SENT')} of Hermes' requests. Refused: {listed}")
    print("INFO        bad_header is Hermes looking for a list of models, which the checker never allows")
    scores.keep("requests passed", str(text.count(" SENT")))
    scores.keep("requests refused", listed)


def server_errors(log: Path) -> None:
    """Print what the model server itself says went wrong, because the relay leaves the reason out.

    Args:
        log: The model server's log. This test uses only made-up data and the public plugins folder.
    """
    for text in log.read_text(encoding="utf-8", errors="replace").splitlines():
        if re.search(r"\| [45]\d\d \||level=(ERROR|WARN)", text):
            print(f"INFO        model server: {text[:300]}")


# The line opens before the container starts, because the container needs its folder.
def run(root: Path, folder: Path, report: Report) -> None:
    """Do everything in order. Hermes starts only when the container is proved to be sealed.

    Args:
        root: The project's folder.
        folder: A temporary folder.
        report: Where the results go.
    """
    entry_pass, key, log = "made-up-pass-" + secrets.token_hex(16), "made-up-" + secrets.token_hex(16), folder / "relay.log"
    with big.serving(str(folder)), join4.relay(model.PORT, entry_pass, key, log) as port, line(port), container(image(root)):
        if not check_sealed(report):
            return report.say(None, "Hermes wasn't started, because a limit didn't hold")
        podman("exec", "--interactive", NAME, "tee", f"{HOME}/config.yaml", stdin=settings(entry_pass))
        podman("exec", "--interactive", NAME, "tee", "/tmp/forward.py", stdin=FORWARD)
        podman("exec", "--detach", NAME, "python3", "/tmp/forward.py")
        podman("exec", NAME, "mkdir", "-p", f"{HOME}/work")
        small_jobs(report)
        bundle(root, folder, report)
        check_quiet(report)
    refusals(log, report)
    server_errors(folder / "serve.log")


# Whatever happens, the last check is that the container is gone.
def main() -> int:
    """Check that everything is here, then run.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    report = Report()
    try:
        root = join4.relay_script().parents[1]
        missing = ready(root)
        if missing:
            print(f"NOT TESTED  {missing}.")
            return 3
        with tempfile.TemporaryDirectory(prefix="hermes-alone-") as folder:
            run(root, Path(folder), report)
    except (rules.NotTested, RuntimeError, OSError, ValueError, LookupError, subprocess.SubprocessError) as error:
        report.say(None, f"stopped early: {error}")
    left = podman("ps", "--all", "--format", "{{.Names}}").stdout.split()
    report.say(NAME not in left, "the container is deleted")
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
