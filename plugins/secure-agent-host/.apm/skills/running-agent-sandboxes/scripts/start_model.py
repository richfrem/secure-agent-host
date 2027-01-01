#!/usr/bin/env python3
"""Start the local model and the request checker, each in its own Mac account, with a new key every time.

  start_model.py            look only: what is there, and what is missing
  start_model.py start      the owner, in Terminal: start both, then check them

To stop them: python3 scripts/stop_agent.py agentrelay, then the same with agentmodel.

Purpose:
    The model runs as 'agentmodel' and the request checker as 'agentrelay' (decision 0012). This makes a random key
    for the model and a random pass for the checker, and hands them over through a pipe. They are never printed,
    saved or put on a command line (decision 0013), so after a restart the owner runs this again. If any check
    fails, both are stopped. It doesn't connect OpenShell yet, so no VM can use the model through it.
    Exit 0 is good, 1 is wrong, and 3 means something is missing.

Usage Examples:
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_model.py
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_model.py start --name MODEL --folder /Users/Shared/agent-model/MODEL --memory 28G
    python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_model.py start      (the same settings as last time)

Key Input Dependencies:
    - The accounts agentmodel and agentrelay, made by agent_accounts.py
    - architecture/baseline.json and scripts/preflight_check.py (for profile validation, ADR 0015)
    - The approved backend binary ('splash' or 'llama-server') and a checksum-verified model folder (SHA256SUMS)
    - scripts/model_relay.py and scripts/request_checker.py
    - sudo, ps and lsof. macOS asks for the owner's password
    - Python standard library only, because it runs as administrator with macOS's own Python

Key Functions:
    say() - Print one check's result, and return it.
    listed() - Read the model folder's checksums, and refuse a folder that isn't complete.
    folder_problem() - Say why the model's files can't be trusted, or "".
    backend_binary() - Return the executable name for an approved backend.
    find_gguf() - Locate the single GGUF weights file inside a model folder for llama-server.
    model_command() - Build the backend launch command and shell wrapper without CLI secrets.
    missing() - Say what has to be done before a start.
    install() - Copy the request checker to a folder that only an administrator can change.
    identity() - Give the settings that make a program run as another account.
    launch() - Start one program as another account, and hand it its secrets through a pipe.
    call() - Send one request inside this Mac, and return the status.
    wait_for() - Wait until a program answers.
    start_both() - Start the model, then the request checker.
    listener() - Say which accounts listen on a port, and at which addresses.
    hidden() - Check that no other account can see the secrets in the list of programs.
    checks() - Check both programs from the outside.
    end() - Stop what this script started.
    as_root() - The administrator's side: install, start, check, and stop both if a check fails.
    settings() - Take the options, or the ones saved last time.
    main() - Look, or ask for the owner's password and start.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import json
import os
import pwd
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project  # noqa: E402

MODEL, RELAY = "agentmodel", "agentrelay"
MODEL_PORT, RELAY_PORT = 18001, 18080  # not Splash's usual port, so the owner's own copy isn't disturbed
PROGRAMS = Path("/usr/local/libexec/secure-agent-host")  # the owner's folder is closed to agentrelay, so it needs a copy
SAVED = Path.home() / ".config/secure-agent-host/model.json"  # names and sizes only, never a secret
PYTHON, SUDO = "/usr/bin/python3", "/usr/bin/sudo"
FIRST_START = 900  # seconds. The first start of a model also prepares it for the graphics chip
CONTEXT = "65536"
# The key is read from the pipe inside the new account, so it is never on a command line.
MODEL_SHELL = 'umask 077; IFS= read -r SPLASH_API_KEY; export SPLASH_API_KEY; mkdir -p "$TMPDIR"; exec "$@" >"$HOME/model.log" 2>&1 </dev/null'
LLAMA_SHELL = 'umask 077; IFS= read -r LLAMA_API_KEY; export LLAMA_API_KEY; mkdir -p "$TMPDIR"; exec "$@" >"$HOME/model.log" 2>&1 </dev/null'
RELAY_SHELL = 'umask 077; exec "$@" >"$HOME/relay.log" 2>&1'
APPROVED_BACKENDS = ("splash", "llama-server")


def say(good: bool, text: str) -> bool:
    """Print one check's result, and return it.

    Args:
        good: True when the check works.
        text: What was checked, in plain words.

    Returns:
        The same result.
    """
    print(("WORKS       " if good else "NOT WORKING ") + text, flush=True)
    return good


def listed(folder: Path) -> dict[str, str]:
    """Read the model folder's checksums, and refuse a folder that isn't complete.

    Args:
        folder: The folder with the model's files and SHA256SUMS.

    Returns:
        Each file's name and its checksum.

    Raises:
        ValueError: When a file is missing or isn't on the list, or a name isn't a plain one.
    """
    rows = [line.split(None, 1) for line in (folder / "SHA256SUMS").read_text().splitlines() if line.strip()]
    sums = {name.lstrip("*"): digest.lower() for digest, name in rows}
    there = {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_symlink() or not path.is_dir()} - {"SHA256SUMS"}
    if not sums or there != set(sums):
        raise ValueError("SHA256SUMS doesn't list exactly the files in the folder")
    return sums


# A changed model file could attack the program that loads it. Checking takes about a minute for a large one.
def folder_problem(folder: Path) -> str:
    """Say why the model's files can't be trusted, or "".

    Args:
        folder: The folder with the model's files and SHA256SUMS.

    Returns:
        A sentence, or "" when every file is right.
    """
    try:
        paths = [folder, *folder.rglob("*")]
        if any(path.is_symlink() or path.stat().st_mode & 0o022 for path in paths):
            return "the model's folder has a link in it, or other accounts can change it"
        for name, wanted in listed(folder).items():
            digest = hashlib.sha256()
            with open(folder / name, "rb") as handle:
                for block in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(block)
            if digest.hexdigest() != wanted:
                return f"{name} doesn't match its checksum"
    except (OSError, ValueError) as problem:
        return f"the model's files couldn't be checked: {problem}"
    return ""


def backend_binary(backend: str) -> str:
    """Return the executable name for an approved backend.

    Args:
        backend: Backend name ('splash' or 'llama-server').

    Returns:
        Executable name on PATH.

    Raises:
        ValueError: When backend is not in APPROVED_BACKENDS.
    """
    if backend not in APPROVED_BACKENDS:
        raise ValueError(f"backend '{backend}' is not approved (allowed: {', '.join(APPROVED_BACKENDS)})")
    return backend


# llama-server loads an explicit local GGUF file so it stays strictly offline.
def find_gguf(folder: Path) -> Path:
    """Locate the single GGUF weights file inside a model folder for llama-server.

    Args:
        folder: Checksum-verified model directory.

    Returns:
        Path to the GGUF file.

    Raises:
        ValueError: When zero or multiple GGUF files exist in folder.
    """
    files = sorted(folder.rglob("*.gguf"))
    if len(files) != 1:
        raise ValueError(f"expected exactly one .gguf file in {folder}, found {len(files)}")
    return files[0]


# Keeps backend-specific flags isolated while preserving identical key-over-pipe handling.
def model_command(options: argparse.Namespace) -> tuple[list[str], str, str]:
    """Build the backend launch command, shell wrapper, and readiness path.

    Args:
        options: Parsed launch options including backend, folder, name, memory, and binary path.

    Returns:
        Tuple of (command argv, shell wrapper string, readiness HTTP path).
    """
    backend = getattr(options, "backend", "splash") or "splash"
    binary = getattr(options, "binary", None) or getattr(options, "splash", None) or backend_binary(backend)
    if backend == "llama-server":
        gguf = find_gguf(options.folder)
        cmd = [binary, "-m", str(gguf), "--host", "127.0.0.1", "--port", str(MODEL_PORT),
               "--ctx-size", CONTEXT, "--jinja", "--offline", "--no-webui", "--no-webui-mcp-proxy"]
        return cmd, LLAMA_SHELL, "/health"
    if backend == "splash":
        cmd = [binary, "serve", "--model", options.name, "--model-dir", str(options.folder), "--offline", "--no-webui",
               "--host", "127.0.0.1", "--port", str(MODEL_PORT), "--max-memory", options.memory, "--max-context", CONTEXT]
        return cmd, MODEL_SHELL, "/ready"
    raise ValueError(f"unsupported backend: {backend}")


# Looks only. Everything here can be read without a password.
def missing(folder: Path, backend: str = "splash") -> list[str]:
    """Say what has to be done before a start.

    Args:
        folder: The folder with the model's files.
        backend: Approved backend name ('splash' or 'llama-server').

    Returns:
        One sentence for each missing thing. Empty when a start can begin.
    """
    found = []
    for name in (MODEL, RELAY):
        try:
            pwd.getpwnam(name)
        except KeyError:
            found.append(f"the account {name} doesn't exist yet. agent_accounts.py makes it")
    binary = backend_binary(backend)
    if not shutil.which(binary):
        found.append(f"the approved model server ({binary}) isn't installed")
    if not (folder / "SHA256SUMS").is_file():
        found.append(f"no model with a SHA256SUMS list in {folder}")
    for port in (MODEL_PORT, RELAY_PORT):
        with socket.socket() as link:
            if link.connect_ex(("127.0.0.1", port)) == 0:
                found.append(f"port {port} is in use. If they already run, stop them with stop_agent.py first")
    return found


# A folder that another account could change would let it swap the program that holds the key.
def install(source: Path) -> None:
    """Copy the request checker to a folder that only an administrator can change.

    Args:
        source: The project's scripts folder.

    Raises:
        RuntimeError: When a folder on the way belongs to someone else, or others can change it.
    """
    PROGRAMS.mkdir(mode=0o755, parents=True, exist_ok=True)
    for folder in (PROGRAMS, *PROGRAMS.parents):
        facts = folder.lstat()
        if folder.is_symlink() or facts.st_uid != 0 or facts.st_mode & 0o022:
            raise RuntimeError(f"{folder} can be changed without an administrator, so the request checker isn't safe there")
    for name in ("model_relay.py", "request_checker.py"):
        new = PROGRAMS / (name + ".new")
        new.write_bytes((source / name).read_bytes())
        new.chmod(0o644)
        new.replace(PROGRAMS / name)


# The shell runs as the other account, so even the log file is made with that account's rights and not root's.
def launch(account: str, shell: str, command: list[str], given: str) -> subprocess.Popen:
    """Start one program as another account, and hand it its secrets through a pipe.

    Args:
        account: The account to run it as.
        shell: The short shell line that sets up its log.
        command: The program and its arguments. Never a secret.
        given: The secrets, one on each line.

    Returns:
        The running program.
    """
    user = pwd.getpwnam(account)
    env = {"HOME": user.pw_dir, "USER": account, "LOGNAME": account, "TMPDIR": f"{user.pw_dir}/tmp",
           "PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
    program = subprocess.Popen(["/bin/sh", "-c", shell, "sh", *command], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, cwd="/", env=env, start_new_session=True, **identity(user))
    with contextlib.suppress(BrokenPipeError):  # it ended already, and wait_for() says so
        program.stdin.write(given.encode())
        program.stdin.close()
    return program


def identity(user: pwd.struct_passwd) -> dict:
    """Give the settings that make a new program run as an account, with none of root's groups.

    Args:
        user: The account's record.

    Returns:
        Arguments for subprocess.
    """
    return {"user": user.pw_uid, "group": user.pw_gid, "extra_groups": []}


def call(port: int, path: str, secret: str = "", body: object = None) -> int:
    """Send one request inside this Mac, and return the status.

    Args:
        port: The port to call.
        path: The address on that server.
        secret: The key or pass to show, or "" for none.
        body: What to send as JSON, or None to only read.

    Returns:
        The status number, or 0 when nothing answered.
    """
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {secret}"} if secret else {})}
    link = http.client.HTTPConnection("127.0.0.1", port, timeout=150)
    try:
        link.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), headers)
        return link.getresponse().status
    except (OSError, http.client.HTTPException):
        return 0
    finally:
        link.close()


def wait_for(program: subprocess.Popen, port: int, path: str, wanted: int, seconds: int, secret: str = "") -> bool:
    """Wait until a program answers.

    Args:
        program: The program. If it ends, waiting stops.
        port: Its port.
        path: The address to ask.
        wanted: The status that means it is ready.
        seconds: The longest time to wait.
        secret: Optional bearer token for readiness endpoints that accept auth.

    Returns:
        True when it is ready.
    """
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and program.poll() is None:
        if call(port, path, secret) == wanted:
            return True
        time.sleep(0.5)
    return False


# The model starts first, because the request checker is only useful once something answers behind it.
def start_both(options: argparse.Namespace, key: str, entry: str, running: list[subprocess.Popen]) -> bool:
    """Start the model, then the request checker.

    Args:
        options: The model's name, folder, memory limit, backend and binary path.
        key: The model's key.
        entry: The request checker's pass.
        running: Each started program is added here, so the caller can always stop it.

    Returns:
        True when both answer.
    """
    model, shell, ready_path = model_command(options)
    relay = [PYTHON, "-I", str(PROGRAMS / "model_relay.py"), "--port", str(RELAY_PORT),
             "--provider", f"http://127.0.0.1:{MODEL_PORT}", "--model", options.name]
    print("Starting the model. The first time can take several minutes.", flush=True)
    running.append(launch(MODEL, shell, model, f"{key}\n"))
    if not say(wait_for(running[-1], MODEL_PORT, ready_path, 200, FIRST_START, key), f"the model runs as {MODEL}. Its log is model.log in that account"):
        return False
    running.append(launch(RELAY, RELAY_SHELL, relay, f"{entry}\n{key}\n"))
    return say(wait_for(running[-1], RELAY_PORT, "/", 401, 30), f"the request checker runs as {RELAY}. Its log is relay.log in that account")


def listener(port: int) -> tuple[set[int], set[str]]:
    """Say which accounts listen on a port, and at which addresses.

    Args:
        port: The port.

    Returns:
        The user numbers and the addresses. Empty when nothing was found.
    """
    found = subprocess.run(["/usr/sbin/lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fun"], capture_output=True, text=True).stdout.splitlines()
    return {int(line[1:]) for line in found if line.startswith("u")}, {line[1:] for line in found if line.startswith("n")}


# ps shows a program's settings to its own account and to root only. This proves it instead of trusting it.
def hidden(given: list[str], viewer: str) -> bool:
    """Check that no other account can see the secrets in the list of programs.

    Args:
        given: The secrets.
        viewer: The account that looks.

    Returns:
        True when the list could be read and holds none of them.
    """
    seen = subprocess.run(["/bin/ps", "-axwwE", "-o", "command="], capture_output=True, text=True, errors="replace",
                          env={}, cwd="/", **identity(pwd.getpwnam(viewer))).stdout
    return "model_relay.py" in seen and not any(secret in seen for secret in given)


# Every check runs, so one failure doesn't hide another.
def checks(name: str, key: str, entry: str) -> bool:
    """Check both programs from the outside.

    Args:
        name: The model's name.
        key: The model's key.
        entry: The request checker's pass.

    Returns:
        True when every check works.
    """
    chat = {"model": name, "messages": [{"role": "user", "content": "Say OK."}], "max_tokens": 16}
    path = "/v1/chat/completions"
    results = [
        say(call(MODEL_PORT, path, body=chat) == 401, "the model refuses a request without its key"),
        say(call(MODEL_PORT, path, entry, chat) == 401, "the model refuses the request checker's pass, so nobody can go around the checker"),
        say(call(RELAY_PORT, path, body=chat) == 401, "the request checker refuses a request without its pass"),
        say(call(RELAY_PORT, path, entry, {**chat, "web_search": True}) == 400, "the request checker refuses a setting it doesn't know"),
        say(call(RELAY_PORT, path, entry, chat) == 200, "an approved request gets an answer from the model"),
    ]
    for account, port in ((MODEL, MODEL_PORT), (RELAY, RELAY_PORT)):
        found = listener(port)
        results.append(say(found == ({pwd.getpwnam(account).pw_uid}, {f"127.0.0.1:{port}"}), f"only {account} listens on port {port}, and only inside this Mac"))
    results.append(say(hidden([key, entry], "nobody"), "another account can't see the key or the pass in the list of programs"))
    return all(results)


def end(running: list[subprocess.Popen]) -> None:
    """Stop what this script started. The request checker goes first, so no request is cut off halfway.

    Args:
        running: The programs, in the order they started.
    """
    for program in reversed(running):
        for sign, seconds in ((signal.SIGTERM, 40), (signal.SIGKILL, 5)):
            with contextlib.suppress(ProcessLookupError, subprocess.TimeoutExpired):
                os.killpg(program.pid, sign)
                program.wait(seconds)
                break


# Anything unexpected, Ctrl+C included, also ends in stopping both.
def as_root(options: argparse.Namespace) -> int:
    """The administrator's side: install, start, check, and stop both if a check fails.

    Args:
        options: The model's name, folder, memory limit and the path of splash.

    Returns:
        0 when both run and every check works, otherwise 1.
    """
    key, entry, good = secrets.token_hex(32), secrets.token_hex(32), False
    running: list[subprocess.Popen] = []
    try:
        print("Checking the model's files. This can take a minute or two.", flush=True)
        problem = folder_problem(options.folder)
        if not say(not problem, problem or "the model's files match their checksums"):
            return 1
        install(project.root() / "scripts")
        good = start_both(options, key, entry, running) and checks(options.name, key, entry)
    except (OSError, RuntimeError, KeyError, subprocess.SubprocessError) as problem:
        say(False, str(problem))
    finally:
        if not good:
            end(running)
            print("Nothing was left running.")
    return 0 if good else 1


def settings(args: argparse.Namespace) -> argparse.Namespace:
    """Take the options, or the ones saved last time.

    Args:
        args: The options from the command line.

    Returns:
        The same options, with the gaps filled in.
    """
    saved = json.loads(SAVED.read_text()) if SAVED.is_file() else {}
    args.name = args.name or saved.get("name", "")
    args.folder = Path(args.folder or saved.get("folder") or "/Users/Shared/agent-model")
    args.memory = args.memory or saved.get("memory", "")
    args.backend = getattr(args, "backend", None) or saved.get("backend", "splash")
    return args


# Everything that can be checked without a password is checked before macOS asks for one.
def main() -> int:
    """Look, or ask for the owner's password and start.

    Returns:
        0 when it worked, 1 when something is wrong, 2 for wrong options and 3 when something is missing.
    """
    parser = argparse.ArgumentParser(description="Start the local model and the request checker in their own accounts.")
    parser.add_argument("action", nargs="?", choices=("check", "start", "root"), default="check", help="'root' is used by this script itself")
    parser.add_argument("--name", help="the model's name, as requests use it")
    parser.add_argument("--folder", help="the folder with the model's files and SHA256SUMS")
    parser.add_argument("--memory", help="the most memory the model may use, such as 28G")
    parser.add_argument("--backend", choices=APPROVED_BACKENDS, help="approved local inference backend (ADR 0015)")
    parser.add_argument("--splash", help=argparse.SUPPRESS)
    parser.add_argument("--binary", help=argparse.SUPPRESS)
    args = settings(parser.parse_args())
    if args.action == "root":
        return as_root(args) if os.getuid() == 0 else 2
    gaps = missing(args.folder, args.backend)
    for gap in gaps:
        print("TO DO       " + gap)
    if gaps:
        return 3
    if args.action == "check":
        print(f"Ready to start ({args.backend}).")
        return 0
    if not args.name or (args.backend == "splash" and not args.memory):
        print("The first time, give --name, --folder and --memory (for Splash).")
        return 2
    print("macOS asks for your password, because only an administrator can start programs in other accounts.", flush=True)
    binary = shutil.which(backend_binary(args.backend))
    chosen = ["--name", args.name, "--folder", str(args.folder.resolve()), "--memory", args.memory or "0", "--backend", args.backend]
    done = subprocess.run([SUDO, PYTHON, "-I", os.path.abspath(__file__), "root", *chosen, "--binary", binary]).returncode
    if done == 0:
        SAVED.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        SAVED.write_text(json.dumps({"name": args.name, "folder": str(args.folder.resolve()), "memory": args.memory, "backend": args.backend}) + "\n")
        print(f"Both are running ({args.backend}). OpenShell isn't connected to them yet.")
    return done


if __name__ == "__main__":
    sys.exit(main())
