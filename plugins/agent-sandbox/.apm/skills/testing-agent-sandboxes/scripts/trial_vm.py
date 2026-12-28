#!/usr/bin/env python3
"""Throwaway trial of the OpenShell VM driver on an Apple Silicon Mac.

Answers "does it run here?", never "is it safe?".

  trial_vm.py ready    read-only checks (default)
  trial_vm.py create-account  add the standard account the VM runs in (asks first)
  trial_vm.py trial    download, verify, test, and leave one small VM running
  trial_vm.py results  show the last trial's results; succeeds only if every check worked
  trial_vm.py recheck  repeat the checks inside the running VM and update the results
  trial_vm.py start    start a stopped trial again, with its files
  trial_vm.py stop     stop the VM and gateway, but keep every file
  trial_vm.py remove   remove what the trial added

Run it in Terminal from the owner's account. The VM runs in a separate standard
account; macOS asks for that account's password, and this script never sees it.
Uses only the Python standard library.

Purpose:
    Runs the OpenShell VM trial in two halves. The owner's half checks the Mac and downloads
    verified files; the test account's half starts the gateway and VMs and writes every result
    to a results file. A check counts as working only when it actually passed.

Usage Examples:
    python3 scripts/trial_vm.py                  # read-only checks, same as 'ready'
    python3 scripts/trial_vm.py create-account   # add the test account (asks first; run in Terminal)
    python3 scripts/trial_vm.py trial            # download, verify and test; leaves one VM running
    python3 scripts/trial_vm.py results          # show the last results; exit 0 only if all worked
    python3 scripts/trial_vm.py stop             # stop the VM and gateway, keep every file
    python3 scripts/trial_vm.py remove           # remove what the trial added

Key Input Dependencies:
    - macOS tools: sysctl, memory_pressure, ps, du, pgrep, curl, sh, dsmemberutil, sysadminctl,
      createhomedir, su, sudo; brew only to install e2fsprogs
    - Internet: the three OpenShell 0.1.12 release files on GitHub (checked by SHA-256) and the
      GitHub API for the newest release
    - The OpenShell programs (openshell, openshell-gateway, openshell-driver-vm) in the shared folder
    - explain.py in the same folder, which describes OpenShell and asks the owner before any download
    - The standard test account named in ACCOUNT, and its folders under /tmp and the shared folder
    - An Apple Silicon Mac with macOS support for VMs (kern.hv_support)

Key Functions:
    visible() - Shows control and hidden characters as codes.
    output() - Runs a command and returns its text, or an empty string if it fails.
    sha256() - Returns the SHA-256 checksum of a file.
    port_open() - Returns True when something answers on the gateway port.
    our_trial() - Returns True when the test account's own gateway is using the gateway port.
    account() - Returns the test account's user record, or None if it does not exist.
    ask() - Asks a yes or no question. Only yes counts as yes; no input counts as no.
    capacity() - Returns the memory, disk and port checks as (passed, text) pairs.
    ready() - Prints the read-only checks and returns True when nothing blocks the trial.
    verified() - Returns True when a downloaded file exists and its checksum matches.
    download() - Downloads any missing OpenShell file, deletes one with a wrong checksum, and stops.
    as_account() - Copies this script to the shared folder and runs one inner mode as the test account.
    trial() - Owner's side: confirms, downloads, installs e2fsprogs if missing, then runs the test account's part.
    Runner.__init__() - Sets up the counters and the environment the OpenShell commands run in.
    Runner.say() - Prints one result line and appends it to the results file.
    Runner.cli() - Runs an OpenShell command with a time limit and returns (worked, output).
    Runner.tail() - Returns the last few lines of a log file, for error messages.
    Runner.start_gateway() - Copies the programs out of their archives, writes the gateway settings, and starts the gateway.
    Runner.launch_gateway() - Starts the gateway process and waits until its port answers.
    Runner.make_vm() - Creates a VM with the given name and returns how many seconds it took.
    Runner.in_vm() - Runs a command inside the trial VM and returns (worked, output).
    Runner.check() - Runs a command in the VM and records WORKS, NOT WORKING or NOT TESTED.
    Runner.look_inside() - Checks the VM's kernel, processor limit, memory limit and network.
    Runner.test_vms() - Starts a VM, stops it, starts a second VM, and checks the first VM's file survived.
    Runner.vm() - Runs one stop, start or delete action on a VM and records it.
    leftover() - Lists this user's processes that run from the trial folder.
    stop_all() - Stops the gateway and any other trial process, gently first and then forcibly.
    run_inner() - Test account's side: runs the checks, keeps one VM running if all worked, and writes the results.
    recheck_inner() - Repeats the checks inside the running VM and replaces only their result lines.
    start_inner() - Starts a stopped trial again and checks that the VM's file is still there.
    results() - Prints the last results and returns 0 only if every check worked.
    has_account() - Reports whether the test account exists and is a Standard account.
    create_account() - Creates the Standard test account; macOS asks for the passwords, not this script.
    stop_inner() - Test account's side: stops every trial process and keeps every file.
    remove_inner() - Test account's side: stops trial processes, then deletes the trial and results folders.
    remove_shared_files() - Asks, then deletes the downloads and uninstalls e2fsprogs if the trial installed it.
    remove() - Owner's side: removes the trial files after asking, and can uninstall e2fsprogs.
    main() - Reads the mode from the command line and runs it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import pwd
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import time
from collections.abc import Callable
from pathlib import Path

# The last release that publishes a Mac VM driver. It has known critical flaws,
# so it is for this trial only. Change version and checksums together.
VERSION = "0.1.12"
BASE = "https://github.com/ai-openshell/openshell/releases/download"
LATEST = "https://api.github.com/repos/ai-openshell/openshell/releases/latest"
SUFFIX = "-aarch64-apple-darwin.tar.gz"
FILES = {
    "openshell" + SUFFIX: "d0d13a5a7b8e7b6d9d2a51ea626325c5fbb4f061b01b822d45310346c2677041",
    "openshell-gateway" + SUFFIX: "5b38d9f77a8ed0eee448dea8d2266dae0f4bbc880f6769e7604bf595c93ef6cc",
    "openshell-driver-vm" + SUFFIX: "f1c11371e44e00e1597b40b822dfb88ef1939ec04836a08e0e515d2700f22788",
}
IMAGE = "nvcr.io/nvidia/base/ubuntu:24.04"
ACCOUNT = "agenttest"
SHARED = Path("/Users/Shared/openshell-trial")  # owner writes, test account reads
WORK = Path("/tmp/osht")  # short, because macOS limits socket path length
RESULTS = Path("/tmp/osht-results")  # test account writes, owner reads
MKE2FS = Path("/opt/homebrew/opt/e2fsprogs/sbin/mke2fs")
PORT = 18081
CPUS, MEMORY_MB = 2, 2048
DISK_MB = 8192  # one size for every VM: OpenShell won't start a VM whose disk differs from this setting
MIN_FREE_MEMORY, MIN_FREE_DISK_GB = 40, 15
BOOT_WAIT = 600


def visible(text: str) -> str:
    """Show control and hidden characters as codes, so text from the VM can't rewrite the screen.

    It repeats report.visible(), because the copy of this script that the other account runs stands alone.

    Args:
        text: Text that may come from the VM.

    Returns:
        The same text, with each character that doesn't print written as <U+XXXX>. New lines and tabs stay.
    """
    return "".join(c if c.isprintable() or c in "\n\t" else f"<U+{ord(c):04X}>" for c in text)


def output(*cmd: str) -> str:
    """Return a command's output, or an empty string if it fails.

    Args:
        *cmd: The program and its arguments.

    Returns:
        The command's standard output with spaces trimmed, or "" if it fails or times out.
    """
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        return done.stdout.strip() if done.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def sha256(path: Path) -> str:
    """Return the SHA-256 checksum of a file.

    Args:
        path: The file to read.

    Returns:
        The checksum as a hex string.
    """
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def port_open() -> bool:
    """Return True when something answers on the gateway port.

    Returns:
        True if a connection to 127.0.0.1 on the gateway port succeeds within a second.
    """
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", PORT)) == 0


def our_trial() -> bool:
    """Return True when the test account's own OpenShell gateway is using the gateway port.

    Returns:
        True if the test account runs a gateway that was started with this port.
    """
    return any("openshell-gateway" in line and f"--port {PORT} " in line + " "
               for line in output("ps", "-U", ACCOUNT, "-o", "command=").splitlines())


def account() -> pwd.struct_passwd | None:
    """Return the test account's user record.

    Returns:
        The account's password-database entry, or None if the account does not exist.
    """
    try:
        return pwd.getpwnam(ACCOUNT)
    except KeyError:
        return None


def ask(question: str) -> bool:
    """Ask a yes or no question. Only yes counts as yes.

    Args:
        question: The question to show, without the [y/N] hint.

    Returns:
        True only for 'y' or 'yes'. End of input counts as no.
    """
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


# ---------- ready ----------

def capacity() -> list[tuple[bool, str]]:
    """Return (ok, text) for memory, disk and port.

    Returns:
        Three pairs: memory free, disk free and whether the gateway port is free or used by this trial.
    """
    ours = our_trial()
    match = re.search(r"free percentage:\s*(\d+)%", output("memory_pressure", "-Q"))
    memory = int(match.group(1)) if match else 0
    disk = shutil.disk_usage("/tmp").free // 10**9
    return [
        (ours or memory >= MIN_FREE_MEMORY, f"memory: {memory}% free (needs {MIN_FREE_MEMORY}%)"),
        (disk >= MIN_FREE_DISK_GB, f"disk: {disk} GB free (needs {MIN_FREE_DISK_GB} GB)"),
        (ours or not port_open(), f"port {PORT} is " + ("used by this trial, which is running" if ours else "free")),
    ]


# Read-only: nothing is changed here, so it is safe to run at any time.
def ready() -> bool:
    """Print read-only checks. Return True when nothing blocks the trial.

    Returns:
        True when every blocking check passed. The newest-release check is information only.
    """
    checks = [
        (platform.system() == "Darwin" and platform.machine() == "arm64", "Apple Silicon Mac"),
        (output("sysctl", "-n", "kern.hv_support") == "1", "macOS can run VMs"),
        *capacity(),
    ]
    for name in FILES:
        found = verified(name) or bool(output("curl", "-fsIL", f"{BASE}/v{VERSION}/{name}"))
        checks.append((found, f"{VERSION} published: {name}"))
    for good, text in checks:
        print(f"{'OK      ' if good else 'BLOCKED '} {text}")
    if not checks[2][0]:
        print("\nUsing the most memory:\n" + output("sh", "-c", "ps -Aceo rss,comm | sort -rn | head -5"))

    user = account()
    print("OK      " if user else "TO DO   ", f"standard account '{ACCOUNT}'")
    print("OK      " if MKE2FS.exists() else "TO DO   ", "e2fsprogs (the trial offers to install it)")
    try:
        latest = json.loads(output("curl", "-fsSL", LATEST))
        has_driver = any(a["name"] == "openshell-driver-vm" + SUFFIX for a in latest["assets"])
        print("INFO    ", f"newest release {latest['tag_name']} {'has' if has_driver else 'has NO'} Mac VM driver")
    except (ValueError, KeyError):
        print("INFO     newest release: not tested")
    return all(good for good, _ in checks)


# ---------- trial, owner's side ----------

def verified(name: str) -> bool:
    """Return True when a downloaded file exists and its checksum matches.

    Args:
        name: The release file name, as a key of FILES.

    Returns:
        True only if the file is present in the shared folder and its SHA-256 matches.
    """
    path = SHARED / f"v{VERSION}" / name
    return path.is_file() and sha256(path) == FILES[name]


# Files are checked before they are kept; a bad download is deleted, never used.
def download() -> None:
    """Download any missing OpenShell file, check its checksum, and keep only good files.

    Exits the script with a message if a folder belongs to someone else or a checksum is wrong.
    """
    folder = SHARED / f"v{VERSION}"
    for path in (SHARED, folder):
        path.mkdir(mode=0o755, exist_ok=True)
        if path.is_symlink() or path.stat().st_uid != os.getuid():
            sys.exit(f"Stop: {path} belongs to someone else.")
        path.chmod(0o755)
    for name in FILES:
        if not verified(name):
            part = folder / (name + ".part")
            if subprocess.run(["curl", "-fL", "--progress-bar", "-o", str(part), f"{BASE}/v{VERSION}/{name}"]).returncode:
                part.unlink(missing_ok=True)
                sys.exit(f"Stop: {name} couldn't be downloaded. Nothing was kept.")
            if sha256(part) != FILES[name]:
                part.unlink()
                sys.exit(f"Stop: checksum is wrong for {name}. The file was deleted.")
            part.replace(folder / name)
        (folder / name).chmod(0o644)
        print(f"OK       checksum: {name}")


# Verifies ownership and avoids symlinks before copying so the test account never executes a tampered script.
def as_account(mode: str) -> int:
    """Run this script's inner mode as the test account. macOS asks for the password.

    Args:
        mode: The inner mode to run, such as "_run" or "_stop".

    Returns:
        The exit code of the test account's run.
    """
    SHARED.mkdir(mode=0o755, exist_ok=True)
    if SHARED.is_symlink() or SHARED.stat().st_uid != os.getuid():
        sys.exit(f"Stop: {SHARED} belongs to someone else.")
    copy = SHARED / "trial_vm.py"
    if copy.is_symlink() or (copy.exists() and copy.stat().st_uid != os.getuid()):
        sys.exit(f"Stop: {copy} belongs to someone else or is a link.")
    if Path(__file__).resolve() != copy.resolve():  # it may already be running from there
        part = SHARED / "trial_vm.py.part"
        shutil.copyfile(__file__, part)
        part.chmod(0o644)
        part.replace(copy)
    print(f"\nEnter the password for '{ACCOUNT}' (nothing shows as you type).")
    command = f"/usr/bin/python3 -I {shlex.quote(str(copy))} {mode}"
    return subprocess.run(["su", "-", ACCOUNT, "-c", command]).returncode


# Owner's side. It asks before any download, and it never sees the test account's password.
def trial() -> int:
    """Owner's side: check the Mac, confirm, download, install e2fsprogs if missing, then run the test account's part.

    Returns:
        The exit code of the test account's run.
    """
    if not ready():
        sys.exit("\nStop: fix the BLOCKED lines first. Nothing was changed.")
    user = account()
    if not user:
        print(f"\nThe trial needs the '{ACCOUNT}' account first.")
        if create_account():
            sys.exit("\nStop: the account isn't ready, so the trial didn't start.")
        user = account()
    if user.pw_uid == os.getuid():
        sys.exit("\nStop: run this from the owner's account.")
    if "is a member" in output("dsmemberutil", "checkmembership", "-U", ACCOUNT, "-G", "admin"):
        sys.exit(f"\nStop: '{ACCOUNT}' is an administrator. It must be a Standard account.")
    if WORK.exists() or RESULTS.exists():
        sys.exit("\nStop: an earlier trial is still here. Run 'remove' first.")
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # here, because the copy run by the other account stands alone
    import explain
    print(f"\nThis uses OpenShell {VERSION}, which has known critical security flaws. It is only for this\n"
          f"trial: no agent, no real keys, no personal files.\n"
          f"Downloads: OpenShell from GitHub (about 84 MB), an Ubuntu image from nvcr.io (31 MB)"
          + ("." if MKE2FS.exists() else ",\nand e2fsprogs from Homebrew (about 2 MB)."))
    if not explain.agree("openshell", "Continue?"):
        sys.exit("Nothing was changed.")
    download()
    if not MKE2FS.exists():
        subprocess.run(["brew", "install", "e2fsprogs"], check=True, env={**os.environ, "HOMEBREW_NO_AUTO_UPDATE": "1"})
        (SHARED / "installed-e2fsprogs").touch()
    return as_account("_run")


# ---------- trial, test account's side ----------

class Failed(Exception):
    """A step didn't work, so later steps can't be tested."""


# Runs as the test account. Every line it prints is also written to the results file.
class Runner:
    """Runs the trial's checks as the test account, and keeps the list of result lines."""

    def __init__(self) -> None:
        """Set up the counters, the empty gateway slot and the environment for OpenShell commands."""
        self.gateway = None
        self.saving = True  # recheck turns this off, because it writes the whole file itself
        self.bad = 0
        self.lines = []
        self.env = {
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": "/tmp", "USER": ACCOUNT, "LOGNAME": ACCOUNT,
            "HOME": f"{WORK}/home", "XDG_CONFIG_HOME": f"{WORK}/home/config", "XDG_STATE_HOME": f"{WORK}/home/state",
            "XDG_DATA_HOME": f"{WORK}/home/data", "XDG_CACHE_HOME": f"{WORK}/home/cache",
        }

    def say(self, status: str, text: str) -> None:
        """Print one result line, count it if it is a failure, and append it to the results file.

        Args:
            status: WORKS, NOT WORKING, NOT TESTED, INFO or RESULT.
            text: What the line says.
        """
        self.bad += status in ("NOT WORKING", "NOT TESTED")
        line = f"{status:<11} {visible(text)}"
        print(line, flush=True)
        self.lines.append(line)
        if self.saving:
            with open(RESULTS / "results.txt", "a") as handle:
                handle.write(line + "\n")

    # A timeout counts as a failure, so a hung command can never pass a check.
    def cli(self, *args: str, wait: float = 60) -> tuple[bool, str]:
        """Run the OpenShell command. Return (worked, output); a timeout is not a pass.

        Args:
            *args: The arguments after the openshell program.
            wait: Seconds to wait before giving up.

        Returns:
            A pair: whether the command exited with 0, and its trimmed standard output.
        """
        with open(WORK / "cli.log", "a") as log:
            log.write(f"$ {' '.join(args)}\n")
            log.flush()
            try:
                done = subprocess.run([f"{WORK}/bin/openshell", *args], env=self.env, timeout=wait, text=True,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log)
            except subprocess.TimeoutExpired:
                log.write("TIMED OUT\n")
                return False, ""
            log.write(done.stdout)
            return done.returncode == 0, done.stdout.strip()

    def tail(self, name: str) -> str:
        """Return the last four lines of a log file, joined by ' | ', for error messages.

        Args:
            name: The log file's name inside the trial folder.

        Returns:
            The last lines, or "no log" if the file does not exist.
        """
        path = WORK / name
        return " | ".join(path.read_text(errors="replace").splitlines()[-4:]) if path.exists() else "no log"

    # Only the archives verified in this run are unpacked, so a changed download is never started.
    def start_gateway(self) -> None:
        """Copy the programs out of their checked archives, write the gateway settings, and start the gateway.

        Raises:
            Failed: If a file's checksum is wrong, an archive has unexpected contents, certificates
                can't be made, or the gateway status check fails.
        """
        for name in FILES:
            if not verified(name):
                raise Failed(f"checksum: {name}")
            with tarfile.open(SHARED / f"v{VERSION}" / name) as archive:
                member = archive.getmember(name[: -len(SUFFIX)])
                if not member.isfile():
                    raise Failed(f"unexpected contents: {name}")
                target = WORK / "bin" / member.name
                with archive.extractfile(member) as source, open(target, "wb") as dest:
                    shutil.copyfileobj(source, dest)
                target.chmod(0o700)
        sans = [x for host in ("127.0.0.1", "localhost", "host.openshell.internal") for x in ("--server-san", host)]
        with open(WORK / "gateway.log", "w") as log:
            binary = f"{WORK}/bin/openshell-gateway"
            if subprocess.run([binary, "generate-certs", "--output-dir", f"{WORK}/tls", *sans], env=self.env,
                              stdout=log, stderr=log, timeout=60).returncode:
                raise Failed(f"making local certificates: {self.tail('gateway.log')}")
            # No sign-in: only this Mac can connect, and only while the trial runs.
            (WORK / "gateway.toml").write_text(f"""[openshell]
version = 2
[openshell.gateway]
name = "trial"
compute_driver = "vm"
driver_dir = "{WORK}/bin"
disable_tls = true
[openshell.gateway.auth]
allow_unauthenticated_users = true
[openshell.gateway.gateway_jwt]
signing_key_path = "{WORK}/tls/jwt/signing.pem"
public_key_path = "{WORK}/tls/jwt/public.pem"
kid_path = "{WORK}/tls/jwt/kid"
gateway_id = "trial"
[openshell.drivers.vm]
default_image = "{IMAGE}"
grpc_endpoint = "http://127.0.0.1:{PORT}"
state_dir = "{WORK}/vm"
vcpus = {CPUS}
mem_mib = {MEMORY_MB}
overlay_disk_mib = {DISK_MB}
""")
        self.launch_gateway()
        self.cli("gateway", "add", f"http://127.0.0.1:{PORT}", "--local", "--name", "trial")
        if not self.cli("--gateway", "trial", "status")[0]:
            raise Failed(f"gateway status: {self.tail('cli.log')}")
        self.say("WORKS", "gateway starts with the VM driver")

    # Raises Failed if the gateway exits or does not open its port within a minute.
    def launch_gateway(self) -> None:
        """Start the gateway from the settings already in WORK, and wait until it answers.

        Raises:
            Failed: If the gateway exits, or its port doesn't open within 60 seconds.
        """
        with open(WORK / "gateway.log", "a") as log:
            if not os.access(f"{WORK}/bin/openshell-gateway", os.X_OK):
                raise Failed("the gateway program is missing. Run 'remove', then 'trial'")
            self.gateway = subprocess.Popen(
                [f"{WORK}/bin/openshell-gateway", "--config", f"{WORK}/gateway.toml", "--port", str(PORT), "--compute-driver", "vm",
                 "--disable-tls", "--db-url", f"sqlite:{WORK}/gateway.db?mode=rwc"],
                env=self.env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        (WORK / "gateway.pid").write_text(str(self.gateway.pid))
        deadline = time.time() + 60
        while not port_open():
            if self.gateway.poll() is not None or time.time() > deadline:
                raise Failed(f"gateway did not start: {self.tail('gateway.log')}")
            time.sleep(0.5)

    def make_vm(self, name: str, wait: int) -> int:
        """Create a VM with the given name and return how long it took.

        Args:
            name: The VM's name.
            wait: Seconds to wait for the VM to start.

        Returns:
            The number of whole seconds the creation took.

        Raises:
            Failed: If the VM does not start in time.
        """
        start = time.time()
        if not self.cli("--gateway", "trial", "sandbox", "create", "--name", name, "--detach", "--no-auto-providers",
                        "--", "sleep", "infinity", wait=wait)[0]:
            raise Failed(f"VM did not start: {self.tail('cli.log')}")
        return round(time.time() - start)

    def in_vm(self, command: str) -> tuple[bool, str]:
        """Run a command inside the trial VM.

        Args:
            command: The shell command to run in the VM.

        Returns:
            A pair: whether the command worked, and its output.
        """
        return self.cli("--gateway", "trial", "sandbox", "exec", "-n", "trial1", "--", "sh", "-c", command)

    # Runs in the VM; a judge that raises a value or attribute error gives NOT TESTED, never a pass.
    def check(self, label: str, command: str, judge: Callable[[str], tuple[bool | None, str]]) -> None:
        """Judge a command's output inside the VM. No clear answer means not tested.

        Args:
            label: The name of the check, shown in the results.
            command: The shell command to run in the VM.
            judge: Reads the output and returns (True, detail) for WORKS, (False, detail) for NOT WORKING,
                or (None, detail) for NOT TESTED.
        """
        worked, text = self.in_vm(command)
        try:
            good, detail = judge(text) if worked else (None, "no answer")
        except (ValueError, AttributeError):
            good, detail = None, "no clear answer"
        self.say({True: "WORKS", False: "NOT WORKING"}.get(good, "NOT TESTED"), f"{label}: {detail}")

    # Reads what the VM itself reports, so the limits set on the host are checked from inside.
    def look_inside(self) -> None:
        """Check the VM's own view of its kernel, limits and network."""
        self.check("own kernel", "uname -sr", lambda t: (t.startswith("Linux") or None, t or "no answer"))
        self.check(f"processor limit of {CPUS}", "nproc", lambda t: (int(t) == CPUS, f"VM sees {int(t)}"))

        def memory(text: str) -> tuple[bool, str]:
            """Compare the memory the VM sees with the limit.

            Args:
                text: The output of 'cat /proc/meminfo' inside the VM.

            Returns:
                Whether the seen memory is within the limit, and a short detail.
            """
            seen = int(re.search(r"MemTotal:\s+(\d+)", text).group(1)) // 1024
            return seen <= MEMORY_MB, f"VM sees {seen} MB"
        self.check(f"memory limit of {MEMORY_MB} MB", "cat /proc/meminfo", memory)

        # dummy0 is Linux's placeholder card that drops all traffic, so it is not counted as a real card.
        def network(text: str) -> tuple[bool, str]:
            """Check that the VM has no card other than lo, no route out, and no direct internet link.

            Args:
                text: The combined output of the network commands inside the VM, split by '---'.

            Returns:
                Whether the network is closed, and a short detail listing anything found.

            Raises:
                ValueError: If the output doesn't have the expected parts.
            """
            # OpenShell hides /sys, so read /proc. dummy0 is Linux's pretend card: it throws everything away.
            cards, routes, direct = text.split("---")
            names = re.findall(r"^\s*([^\s:|]+):", cards, re.M)
            if "lo" not in names or "Iface" not in routes or direct.strip() not in ("blocked", "REACHED"):
                raise ValueError
            extra = [n for n in names if n not in ("lo", "dummy0")]
            found = ([f"has {', '.join(extra)}"] if extra else []) + (
                ["has a route out"] if len(routes.strip().splitlines()) > 1 else []) + (
                ["reached the internet directly"] if direct.strip() == "REACHED" else [])
            return not found, "; ".join(found) or "no card, no route, direct connection blocked"
        self.check("no network interface", "cat /proc/net/dev; echo ---; cat /proc/net/route; echo ---; "
                   "timeout 5 bash -c true || echo tool missing; "
                   "if timeout 5 bash -c 'exec 3<>/dev/tcp/1.1.1.1/443' 2>/dev/null; then echo REACHED; else echo blocked; fi",
                   network)

    # Proves the files survive a stop and start, which shows the VM's disk is kept.
    def test_vms(self) -> None:
        """Start a VM, check its limits and network, then stop it, start a second VM, and check the first VM's file.

        Raises:
            Failed: If a VM can't be created, stopped, deleted or started.
        """
        print("Fetching the Ubuntu image and starting the first VM. Allow up to 10 minutes...", flush=True)
        self.say("WORKS", f"first VM started in {self.make_vm('trial1', BOOT_WAIT)}s, including the download")
        self.look_inside()

        rows = output("ps", "-U", str(os.getuid()), "-o", "rss=,command=").splitlines()
        used = sum(int(r.split()[0]) for r in rows if f"{WORK}/" in r) // 1024
        size = output("du", "-sm", str(WORK)).split()
        self.say("INFO", f"trial is using {used} MB of memory and {size[0] if size else 'unknown'} MB of disk")

        # Stop the first VM, use a second one, then see whether the first comes back intact.
        self.in_vm("echo kept > /sandbox/trial-note && sync")
        self.vm("stop", "trial1")
        self.say("WORKS", f"second VM started in {self.make_vm('trial2', 180)}s, with the image already here")
        self.vm("delete", "trial2")
        self.vm("start", "trial1")
        for _ in range(12):
            if self.in_vm("true")[0]:
                break
            time.sleep(5)
        self.check("files survive stop and start", "cat /sandbox/trial-note",
                   lambda t: (t == "kept", "yes" if t == "kept" else "no"))

    def vm(self, action: str, name: str) -> None:
        """Run one stop, start or delete action on a VM and record it.

        Args:
            action: The sandbox action, such as "stop", "start" or "delete".
            name: The VM's name.

        Raises:
            Failed: If the action does not succeed.
        """
        if not self.cli("--gateway", "trial", "sandbox", action, name, wait=120)[0]:
            raise Failed(f"VM {action}: {self.tail('cli.log')}")
        self.say("WORKS", f"VM {action}: {name}")
        time.sleep(3)


def leftover() -> list[str]:
    """List this user's processes that run from the trial folder.

    Returns:
        The process IDs, as strings, or an empty list when none are running.
    """
    return output("pgrep", "-U", str(os.getuid()), "-f", f"{WORK}/").split()


# Escalates from a polite stop to a forced kill, so a stuck process cannot block the trial forever.
def stop_all(gateway: subprocess.Popen | None = None) -> bool:
    """Stop the gateway gently, then anything left. Return True when nothing is left.

    Args:
        gateway: The gateway process, if this run started it, so its exit can be collected.

    Returns:
        True when no trial process is left running, otherwise False.
    """
    pid_file = WORK / "gateway.pid"
    main_pid = pid_file.read_text().strip() if pid_file.exists() else ""
    for sig, only_gateway, wait in ((signal.SIGTERM, True, 40), (signal.SIGTERM, False, 10), (signal.SIGKILL, False, 5)):
        for pid in leftover():
            if not only_gateway or pid == main_pid:
                try:
                    os.kill(int(pid), sig)
                except ProcessLookupError:
                    pass
        for _ in range(wait):
            if gateway:
                gateway.poll()
            if not leftover():
                return True
            if only_gateway and main_pid not in leftover():
                break
            time.sleep(1)
    return False


# Runs as the test account. Any error is recorded as NOT TESTED, so a crash is never a pass.
def run_inner() -> int:
    """Run as the test account: start the gateway, test VMs, and leave one running if all went well.

    Returns:
        0 when every check worked and was tested, otherwise 1.

    Raises:
        SystemExit: If this is run by an account other than the test account.
    """
    if pwd.getpwuid(os.getuid()).pw_name != ACCOUNT:
        sys.exit(f"Stop: this part runs only as '{ACCOUNT}'.")
    os.chdir("/")
    RESULTS.mkdir(mode=0o755)
    WORK.mkdir(mode=0o700)
    for name in ("bin", "home", "vm"):
        (WORK / name).mkdir(mode=0o700)
    runner, worked = Runner(), False
    runner.say("INFO", f"OpenShell {VERSION}, macOS {platform.mac_ver()[0]}, {time.strftime('%Y-%m-%d %H:%M')}")
    try:
        blocked = [text for good, text in capacity() if not good]
        if blocked:
            raise Failed("; ".join(blocked))
        runner.start_gateway()
        runner.test_vms()
        worked = True
    except Failed as error:
        runner.say("NOT WORKING", str(error))
        runner.say("NOT TESTED", "every later step")
    except KeyboardInterrupt:
        runner.say("NOT TESTED", "stopped early by the user")
    except Exception as error:  # record it, so a crash is never read as a pass
        runner.say("NOT TESTED", f"script error: {error!r}")
    finally:
        if worked:
            runner.say("INFO", "one VM (trial1) is still running for more tests; use 'stop' or 'remove' when done")
        else:
            stopped = stop_all(runner.gateway)
            runner.say("INFO" if stopped else "NOT WORKING", "stopped the trial's processes; files kept")
        for log in [*WORK.glob("*.log"), *(WORK / "vm").rglob("*.log")]:
            shutil.copyfile(log, RESULTS / log.name)
            (RESULTS / log.name).chmod(0o644)
    worked = worked and not runner.bad
    runner.say("RESULT", "every check worked" if worked else "at least one check didn't work or wasn't tested")
    print("Not part of this trial: running after logout, and the content guard.")
    print(f"\nFinished. Results: {RESULTS}/results.txt")
    return 0 if worked else 1


# Only the lines for the checks repeated here are replaced; other lines stay as they were.
def recheck_inner() -> int:
    """Repeat the checks inside the running VM, and replace only their lines in the results.

    Returns:
        0 when every check now works, 1 when one doesn't, and 3 when there is no running trial.

    Raises:
        SystemExit: If this is run by an account other than the test account.
    """
    if pwd.getpwuid(os.getuid()).pw_name != ACCOUNT:
        sys.exit(f"Stop: this part runs only as '{ACCOUNT}'.")
    path = RESULTS / "results.txt"
    if not path.is_file() or not port_open():
        print("Not tested: there is no running trial. Run 'trial' first.")
        return 3
    os.chdir("/")
    old = [line for line in path.read_text().splitlines() if not line.startswith("RESULT")]
    runner = Runner()
    runner.saving = False
    runner.look_inside()

    def label(line: str) -> str:
        """Return a check's name from one result line, without its status or detail.

        Args:
            line: One result line, such as 'WORKS       own kernel: Linux 6.12'.

        Returns:
            The text before the first colon, after the 12-character status column.
        """
        return line[12:].split(":")[0]
    new = {label(line): line for line in runner.lines}
    lines = [new.pop(label(line), line) for line in old] + list(new.values())
    lines.append(f"INFO        checks inside the VM repeated {time.strftime('%Y-%m-%d %H:%M')}")
    good = not any(line.startswith("NOT ") for line in lines)
    lines.append("RESULT      " + ("every check worked" if good else "at least one check didn't work or wasn't tested"))
    path.write_text("\n".join(lines) + "\n")
    print(visible(lines[-1]))
    return 0 if good else 1


# Retries because the gateway may take a moment to notice the VM is off after a sudden stop.
def start_inner() -> int:
    """Start a stopped trial again: the gateway, then the first VM with its files.

    Returns:
        0 when the VM's file is still there, 1 if it is missing or the VM doesn't come back, 3 if there is no trial.

    Raises:
        SystemExit: If this is run by an account other than the test account.
    """
    if pwd.getpwuid(os.getuid()).pw_name != ACCOUNT:
        sys.exit(f"Stop: this part runs only as '{ACCOUNT}'.")
    if not (WORK / "gateway.toml").is_file():
        print("There is no trial to start. Run 'trial' first.")
        return 3
    if port_open():
        print("The trial is already running.")
        return 0
    os.chdir("/")
    runner = Runner()
    try:
        runner.launch_gateway()
        for _ in range(12):  # after a sudden stop, the gateway may need a moment to notice the VM is off
            runner.cli("--gateway", "trial", "sandbox", "start", "trial1", wait=60)
            if runner.in_vm("true")[0]:
                break
            time.sleep(3)
        else:
            raise Failed(f"the VM didn't come back: {runner.tail('cli.log')}")
        kept = runner.in_vm("cat /sandbox/trial-note")[1] == "kept"
        print("Started. " + ("The VM's file is still there." if kept else "WARNING: the VM's test file is missing."))
        return 0 if kept else 1
    except Failed as error:
        stop_all(runner.gateway)
        print(f"NOT WORKING {error}")
        return 1


# Judges by the file's lines, so a missing RESULT line counts as not finished (exit 3).
def results() -> int:
    """Judge the last trial. Exit 3 means there is nothing to judge.

    Returns:
        0 when the results say every check worked and none is NOT WORKING or NOT TESTED, 1 otherwise,
        and 3 when there is no finished trial.
    """
    path = RESULTS / "results.txt"
    user = account()
    if not path.is_file() or not user or path.stat().st_uid != user.pw_uid:
        print("No finished trial found. Run 'trial' first.")
        return 3
    lines = path.read_text().splitlines()
    print(time.strftime("Saved results from %Y-%m-%d %H:%M. Nothing was run now.", time.localtime(path.stat().st_mtime)))
    print(visible("\n".join(lines)))
    if not any(line.startswith("RESULT") for line in lines):
        return 3
    good = "RESULT      every check worked" in lines
    return 0 if good and not any(line.startswith("NOT ") for line in lines) else 1


def has_account() -> int:
    """Report whether the test account exists and is a Standard account.

    Returns:
        0 when the account is a Standard account, 1 when it is an administrator, 3 when it is missing.
    """
    user = account()
    if not user:
        print(f"TO DO: create the '{ACCOUNT}' account: python3 {__file__} create-account")
        return 3
    if "is a member" in output("dsmemberutil", "checkmembership", "-U", ACCOUNT, "-G", "admin"):
        print(f"'{ACCOUNT}' is an administrator. It must be a Standard account.")
        return 1
    print(f"OK: '{ACCOUNT}' is a standard account.")
    return 0


# Judges success by the accounts that exist, since the tool's exit code is not documented.
def create_account() -> int:
    """Add the standard account. macOS asks for both passwords, so this script never sees them.

    Returns:
        0 when the account exists and its password works, 1 on failure, 3 when nothing was done.
    """
    if account():
        return has_account()
    if not sys.stdin.isatty():
        print("Not done: the owner has to run this in Terminal.")
        return 3
    print(f"This adds a Mac account named '{ACCOUNT}'. It is a Standard account, not an administrator.\n"
          "First choose a new password for it and save it in your password manager.\n"
          "macOS then asks for two passwords, and nothing shows as you type:\n"
          "  1. 'Password:' is YOUR Mac password, to allow the change.\n"
          f"  2. The next one is the NEW password for '{ACCOUNT}'.")
    if not ask("Create the account?"):
        print("Nothing was changed.")
        return 3
    if subprocess.run(["sudo", "-v"]).returncode:
        print("Your Mac password wasn't accepted. Nothing was changed.")
        return 1
    print(f"\nNow type the NEW password for '{ACCOUNT}'.")
    subprocess.run(["sudo", "sysadminctl", "-addUser", ACCOUNT, "-fullName", ACCOUNT, "-password", "-"])
    user = account()  # judge by what exists, because the tool's exit code isn't documented
    if not user:
        print("NOT WORKING: macOS didn't create the account.")
        return 1
    if not Path(user.pw_dir).exists():
        subprocess.run(["sudo", "createhomedir", "-c", "-u", ACCOUNT], stdout=subprocess.DEVNULL)
    if has_account():
        return 1
    print(f"\nCheck the password: type the '{ACCOUNT}' password once more.")
    if subprocess.run(["su", "-", ACCOUNT, "-c", "true"]).returncode:
        print("NOT WORKING: the account exists, but that password didn't work. Reset it in System Settings > Users & Groups.")
        return 1
    print("OK: the password works.")
    return 0


# ---------- stop and remove ----------

def stop_inner() -> int:
    """Test account's side: stop every trial process and keep every file.

    Returns:
        0 when every trial process has stopped, otherwise 1.

    Raises:
        SystemExit: If this is run by an account other than the test account.
    """
    if pwd.getpwuid(os.getuid()).pw_name != ACCOUNT:
        sys.exit(f"Stop: this part runs only as '{ACCOUNT}'.")
    stopped = stop_all()
    print("Stopped. Every file is kept." if stopped else "A trial process is still running.")
    return 0 if stopped else 1


# Refuses to delete while any trial process still runs, so no files are removed under a running VM.
def remove_inner() -> int:
    """Test account's side: stop trial processes, then delete the trial and results folders.

    Returns:
        0 when the folders are removed, 1 when a trial process is still running and nothing was deleted.

    Raises:
        SystemExit: If this is run by an account other than the test account.
    """
    if pwd.getpwuid(os.getuid()).pw_name != ACCOUNT:
        sys.exit(f"Stop: this part runs only as '{ACCOUNT}'.")
    if not stop_all():
        print("A trial process is still running, so nothing was deleted.")
        return 1
    for path in (WORK, RESULTS):
        if path.exists():
            shutil.rmtree(path)
    print("Removed the VM files and results. No trial process is left.")
    return 0


# A marker file records that the trial installed e2fsprogs, so the owner's own copy is never uninstalled.
def remove_shared_files() -> None:
    """Ask, then delete the downloads and uninstall e2fsprogs if the trial installed it. Remove folders left empty."""
    folder = SHARED / f"v{VERSION}"
    ours = [p for p in (*(folder / n for n in FILES), SHARED / "trial_vm.py") if p.exists()]
    if ours and ask(f"Delete the {len(ours)} files the trial put in {SHARED}?"):
        for path in ours:
            path.unlink()
    marker = SHARED / "installed-e2fsprogs"
    if marker.exists() and ask("Uninstall e2fsprogs, which the trial installed?"):
        subprocess.run(["brew", "uninstall", "e2fsprogs"], check=True)
        marker.unlink()
    for path in (folder, SHARED):
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()


# Asks before each deletion; the test account's folders are removed by the test account itself.
def remove() -> int:
    """Owner's side: remove the trial files after asking, and optionally uninstall e2fsprogs.

    Returns:
        0 when the owner's part finished, 1 when the test account's part failed.
    """
    if WORK.exists() or RESULTS.exists():
        print(f"This stops the trial and permanently deletes {WORK} and {RESULTS}, including the results.")
        if not ask("Continue?"):
            sys.exit("Nothing was removed.")
        if as_account("_remove"):
            return 1
    remove_shared_files()
    if SHARED.exists():
        print(f"Left in {SHARED}: " + ", ".join(sorted(p.name for p in SHARED.iterdir())))
    if account():
        print(f"The '{ACCOUNT}' account is still here. Delete it in System Settings > Users & Groups.")
    return 0


def main() -> int:
    """Read the mode from the command line and run it.

    Returns:
        The exit code of the chosen mode. Modes that run as the test account return that run's code.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\nPurpose:")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", nargs="?", default="ready", choices=["ready", "account", "create-account", "trial", "results", "recheck", "start", "stop", "remove", "_recheck", "_start", "_run", "_stop", "_remove"],
                        metavar="{ready,account,create-account,trial,results,recheck,start,stop,remove}")
    mode = parser.parse_args().mode
    if mode == "ready":
        return 0 if ready() else 1
    if mode in ("start", "stop", "recheck"):
        return as_account("_" + mode)
    return {"trial": trial, "results": results, "account": has_account, "create-account": create_account, "remove": remove, "_run": run_inner, "_recheck": recheck_inner, "_start": start_inner, "_stop": stop_inner, "_remove": remove_inner}[mode]()


if __name__ == "__main__":
    sys.exit(main())
