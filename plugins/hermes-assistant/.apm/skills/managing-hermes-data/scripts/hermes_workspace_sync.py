#!/usr/bin/env python3
"""Bring Hermes's finished work out to the owner's folder, and send the approved project list in.

  python3 scripts/hermes_workspace_sync.py init --workspace ~/Projects/hermes-workspace
  python3 scripts/hermes_workspace_sync.py push-index
  python3 scripts/hermes_workspace_sync.py export

Purpose:
    Runs as the owner, on the Mac. The sandbox never gets a path to the owner's files (ADR 0012, ADR 0019).
    Everything that comes out is treated as hostile: only plain-text documents in known folders pass, within
    size limits, and never a file that could run or give instructions to another tool or agent. A file the owner
    has edited is never overwritten: Hermes's version is put beside it. Replaced versions are kept.
    Backups are a separate job: scripts/hermes_backup.py. Running this by itself is scripts/workspace_schedule.py.

Usage Examples:
    python3 scripts/hermes_workspace_sync.py init --workspace ~/Projects/hermes-workspace
    python3 scripts/hermes_workspace_sync.py --sandbox hermes-rehearsal export

Key Input Dependencies:
    - ~/.config/secure-agent-host/workspace.json, which holds the owner's folder locations
    - The owner's OpenShell client settings in temp/podman-sandbox-trial/ and temp/upstream-build/bin/openshell
    - The project's scripts/content_rules.py, for the lists of risky names and hidden characters
    - installed.json beside this file, in the timers' installed copy only. It names the project's folder
    - Python 3.12 or later, standard library only

Output:
    WORKSPACE/{inbox,projects,research,briefings,handoffs}, and STATE/{exported.json,versions/}.

Key Functions:
    project_folder() - Find the project's folder, also from the timers' installed copy.
    load_config() - Read the owner's folder locations.
    resolve_workspace_dir() - Find the workspace folder.
    state_dir() - Find the protected folder for records, versions and backups.
    write_atomic() - Replace a file in one step, never through a link.
    save_workspace_config() - Save the workspace location for later runs.
    check_index() - List what is wrong with a project list.
    init_workspace() - Create the workspace folders and a first project list.
    sandbox_ssh() - Build the command that runs a program inside a sandbox.
    push_project_index() - Send the approved project list into the sandbox.
    name_problem() - Say why a returned name isn't allowed.
    content_problem() - Say why a returned file's content isn't allowed.
    Limited.__init__() - Wrap a stream with a size limit.
    Limited.read() - Read, and refuse to pass the limit.
    read_export() - Read the returned archive without unpacking it.
    digest() - Return a file's fingerprint.
    keep_version() - Keep a copy of a file that is about to be replaced.
    place_file() - Put one file in the workspace without losing the owner's edits.
    place_all() - Put every accepted file in the workspace.
    write_receipt() - Write an atomic, owner-only export receipt.
    export_workspace() - Fetch, check and place Hermes's work.
    main() - Read the command line and run one action.
"""
from __future__ import annotations

import argparse
import datetime
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tarfile
import tempfile
import time
from fnmatch import fnmatchcase
from pathlib import Path
from typing import IO, Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))


# The timers run an installed copy, outside the project. The OpenShell program and settings stay in the project's temp/.
def project_folder(here: Path = Path(__file__).resolve().parent) -> Path:
    """Find the project's folder.

    Args:
        here: The folder that holds this script.

    Returns:
        The folder named in installed.json when this is the timers' installed copy. Otherwise the project that holds
        this skill, or the one SECURE_AGENT_HOST names.

    Raises:
        SystemExit: With code 2, before anything is done, when the project isn't there.
    """
    note = here / "installed.json"
    if note.is_file():
        return Path(json.loads(note.read_text(encoding="utf-8"))["project"])
    named = os.environ.get("SECURE_AGENT_HOST", "")
    places = [*here.parents, *([Path(named).expanduser().resolve()] if named else [])]
    found = next((p for p in places if (p / "architecture/baseline.json").is_file() and (p / "scripts/content_rules.py").is_file()), None)
    if not found:
        print("Nothing was done: this needs the secure-agent-host project. Set SECURE_AGENT_HOST to its folder.", file=sys.stderr)
        raise SystemExit(2)
    return found


ROOT = project_folder()
sys.path.append(str(ROOT / "scripts"))  # the installed copy has its own content_rules.py, found first
import content_rules  # noqa: E402

TRIAL = ROOT / "temp" / "podman-sandbox-trial"
OSHELL_BIN = ROOT / "temp" / "upstream-build" / "bin" / "openshell"
CONFIG_FILE = Path.home() / ".config" / "secure-agent-host" / "workspace.json"
SANDBOX = "hermes-dev"
EXPORT_SUBDIRS = ("inbox", "projects", "research", "briefings", "handoffs")
ALLOWED_TYPES = {".md", ".txt", ".csv", ".json", ".jsonl"}
MAX_FILE, MAX_TOTAL, MAX_FILES, MAX_DEPTH, KEEP_VERSIONS = 2 * 2**20, 64 * 2**20, 5000, 8, 20
FROM_HERMES = ".from-hermes"
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
# An emoji made of several joined together uses a zero-width joiner. That is ordinary phone text, not a disguise.
JOINED_EMOJI = re.compile("(?<=[\U0001F000-\U0001FAFF\u2600-\u27BF\ufe0f])\u200d(?=[\U0001F000-\U0001FAFF\u2600-\u27BF])")
STARTER_PROJECT_INDEX = {"version": 1, "projects": [{
    "name": "Secure Agent Host", "slug": "secure-agent-host", "aliases": ["hermes-host", "agent-host", "openshell"],
    "description": "Self-hosted hardened AI agent envelope, remote access, and local inference."}]}


class TooBig(Exception):
    """The sandbox sent more than the limit."""


def load_config(config_file: Path = CONFIG_FILE) -> dict[str, str]:
    """Read the owner's folder locations.

    Args:
        config_file: The settings file.

    Returns:
        The settings, or an empty dictionary when there is no file.
    """
    return json.loads(config_file.read_text(encoding="utf-8")) if config_file.is_file() else {}


def resolve_workspace_dir(explicit: Optional[Path] = None, config_file: Path = CONFIG_FILE) -> Path:
    """Find the workspace folder.

    Args:
        explicit: The folder from the command line, if any.
        config_file: The settings file.

    Returns:
        The command line's folder, HERMES_WORKSPACE_DIR, the saved one, or the default, in that order.
    """
    chosen = explicit or os.environ.get("HERMES_WORKSPACE_DIR", "").strip() or load_config(config_file).get("workspace_dir")
    return Path(chosen or Path.home() / "Projects" / "hermes-workspace").expanduser().resolve()


def state_dir(config_file: Path = CONFIG_FILE) -> Path:
    """Find the protected folder for records, versions and backups.

    Args:
        config_file: The settings file.

    Returns:
        The folder, created so that only the owner can open it. It is never inside the workspace.
    """
    chosen = load_config(config_file).get("state_dir") or Path.home() / "Library" / "Application Support" / "secure-agent-host"
    path = Path(chosen).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
    return path


# A new file is written beside the old one and then renamed, so a crash leaves one or the other, never half.
def write_atomic(path: Path, content: bytes, mode: int = 0o600) -> None:
    """Replace a file in one step, never through a link.

    Args:
        path: The file to write. Its folder is created when missing.
        content: The bytes.
        mode: The file's permissions. Nothing written here is ever runnable.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{secrets.token_hex(8)}.tmp")
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def save_workspace_config(workspace_dir: Path, config_file: Path = CONFIG_FILE) -> None:
    """Save the workspace location for later runs.

    Args:
        workspace_dir: The workspace folder.
        config_file: The settings file. Its other settings are kept.
    """
    settings = {**load_config(config_file), "workspace_dir": str(workspace_dir)}
    write_atomic(config_file, (json.dumps(settings, indent=2) + "\n").encode())


# The sandbox turns a slug into a folder name and matches ideas by alias, so both must be safe and unique.
def check_index(data: Any) -> list[str]:
    """List what is wrong with a project list.

    Args:
        data: The parsed projects-index.json.

    Returns:
        One line for each problem, or an empty list.
    """
    if not isinstance(data, dict) or not isinstance(data.get("projects"), list):
        return ["it must be an object with a 'projects' list"]
    problems, owners = [], {}
    for number, item in enumerate(data["projects"], 1):
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not SLUG.fullmatch(str(item.get("slug", ""))):
            problems.append(f"project {number} needs a name, and a slug of lower-case letters, digits and hyphens")
            continue
        aliases = item.get("aliases") or []
        if not isinstance(aliases, list) or not all(isinstance(a, str) and a.strip() for a in aliases):
            problems.append(f"{item['slug']}: aliases must be a list of words")
            continue
        for name in {n.strip().lower() for n in (item["name"], item["slug"], *aliases)}:
            if owners.setdefault(name, number) != number:
                problems.append(f"'{name}' is used by two projects, so a match would be a guess")
    return problems


def init_workspace(workspace_dir: Path, config_file: Path = CONFIG_FILE) -> Path:
    """Create the workspace folders and a first project list.

    Args:
        workspace_dir: The workspace folder.
        config_file: The settings file.

    Returns:
        The workspace folder.
    """
    for name in EXPORT_SUBDIRS:
        (workspace_dir / name).mkdir(parents=True, exist_ok=True)
    index = workspace_dir / "projects-index.json"
    if not index.exists():
        write_atomic(index, (json.dumps(STARTER_PROJECT_INDEX, indent=2) + "\n").encode())
    save_workspace_config(workspace_dir, config_file)
    return workspace_dir


# Asks OpenShell for the connection each time, so a recreated sandbox never leaves an old one in use.
def sandbox_ssh(sandbox: str = SANDBOX) -> tuple[list[str], dict[str, str]]:
    """Build the command that runs a program inside a sandbox.

    Args:
        sandbox: The sandbox's name.

    Returns:
        The start of the ssh command, and the environment to run it with.

    Raises:
        RuntimeError: When OpenShell doesn't know the sandbox or isn't running.
    """
    env = {**os.environ, "XDG_CONFIG_HOME": str(TRIAL / "xdg-config"), "XDG_DATA_HOME": str(TRIAL / "xdg-data"),
           "XDG_STATE_HOME": str(TRIAL / "xdg-state")}
    done = subprocess.run([str(OSHELL_BIN), "sandbox", "ssh-config", sandbox], capture_output=True, text=True, env=env, timeout=60)
    if done.returncode or not done.stdout.strip():
        raise RuntimeError(f"OpenShell can't reach the sandbox {sandbox}: {done.stderr.strip()[:300]}")
    config = state_dir() / f"ssh-{sandbox}.conf"
    write_atomic(config, done.stdout.encode())
    return ["ssh", "-o", "ConnectTimeout=20", "-F", str(config), f"openshell-{sandbox}.default"], env


# The sandbox gets a checked copy, written out again, never the owner's file itself.
def push_project_index(workspace_dir: Path, sandbox: str = SANDBOX) -> int:
    """Send the approved project list into the sandbox.

    Args:
        workspace_dir: The workspace folder, which holds projects-index.json.
        sandbox: The sandbox's name.

    Returns:
        0 when it was sent, 1 when the list has a problem.
    """
    try:
        data = json.loads((workspace_dir / "projects-index.json").read_text(encoding="utf-8"))
        problems = check_index(data)
    except (OSError, ValueError) as error:
        problems = [str(error)]
    if problems:
        print("NOT SENT. Fix projects-index.json:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 1
    ssh, env = sandbox_ssh(sandbox)
    folders = " ".join(f"/sandbox/work/{name}" for name in EXPORT_SUBDIRS)
    remote = f"set -eu; mkdir -p {folders}; cd /sandbox/work; cat > .index.tmp; mv .index.tmp projects-index.json"
    subprocess.run([*ssh, remote], input=json.dumps(data, indent=2).encode(), env=env, check=True, timeout=60)
    print(f"Sent the project list ({len(data['projects'])} projects) to {sandbox}.")
    return 0


# Names such as CLAUDE.md or .vscode would be obeyed by a tool the owner opens this folder with.
def name_problem(name: str) -> str:
    """Say why a returned name isn't allowed.

    Args:
        name: The path inside the archive.

    Returns:
        A short reason, or an empty string when the name is fine.
    """
    parts = name.split("/")
    if any(content_rules.hidden(c) or c in "\\\n\t:" for c in name):
        return "unusual characters in the name"
    if len(parts) < 2 or len(parts) > MAX_DEPTH or parts[0] not in EXPORT_SUBDIRS or any(p in ("", ".", "..") or p.startswith((".", "-")) for p in parts):
        return "not in an approved folder"
    if len(name) > 400 or Path(name).suffix.lower() not in ALLOWED_TYPES or FROM_HERMES in name.lower():
        return "not an approved document type"
    risky = [pattern for _, patterns in content_rules.RISKS for pattern in patterns.split()]
    if any(fnmatchcase(part.lower(), pattern) for part in parts for pattern in risky):
        return "a name that other tools or agents act on"
    return ""


def content_problem(content: bytes) -> str:
    """Say why a returned file's content isn't allowed.

    Args:
        content: The file's bytes.

    Returns:
        A short reason, or an empty string when it is plain text with nothing hidden.
    """
    if not content_rules.is_text(content):
        return "not plain text"
    if content.startswith(b"#!"):
        return "starts like a program"
    text = JOINED_EMOJI.sub("", content.decode("utf-8"))
    found = sorted({code for line in text.split("\n") for code in content_rules.disguising(line)})
    return f"hidden characters {' '.join(found[:5])}" if found else ""


# Without a limit, a hijacked agent could fill the Mac's memory or disk.
class Limited:
    """A stream that refuses to give more than a set number of bytes."""

    def __init__(self, stream: IO[bytes], limit: int) -> None:
        """Wrap a stream with a size limit.

        Args:
            stream: Where the bytes come from.
            limit: The most bytes to allow.
        """
        self.stream, self.left = stream, limit

    def read(self, size: int = -1) -> bytes:
        """Read, and refuse to pass the limit.

        Args:
            size: How many bytes to read, or -1 for all.

        Returns:
            The bytes.

        Raises:
            TooBig: When the stream is longer than the limit.
        """
        data = self.stream.read(min(size, self.left + 1) if size >= 0 else self.left + 1)
        self.left -= len(data)
        if self.left < 0:
            raise TooBig("more data than the limit")
        return data


# The archive is read one entry at a time and never unpacked. A link or special file is refused by its type.
def read_export(stream: Any) -> tuple[dict[str, bytes], list[str]]:
    """Read the returned archive without unpacking it.

    Args:
        stream: The archive's bytes.

    Returns:
        The accepted files by path, and one line for each refused entry.

    Raises:
        TooBig: When there are too many entries or bytes.
        tarfile.TarError: When the archive is damaged or cut short.
    """
    files: dict[str, bytes] = {}
    refused, seen, count = [], set(), 0
    with tarfile.open(fileobj=stream, mode="r|") as archive:
        for item in archive:
            count += 1
            if count > MAX_FILES:
                raise TooBig(f"more than {MAX_FILES} entries")
            name = item.name.removeprefix("./")
            if item.isdir():
                continue
            why = "a link or special file" if not item.isreg() or item.issparse() else name_problem(name)
            why = why or (f"larger than {MAX_FILE} bytes" if item.size > MAX_FILE else "")
            why = why or ("the same name as another file on a Mac" if content_rules.fold(name) in seen else "")
            content = b"" if why else archive.extractfile(item).read()
            why = why or content_problem(content)
            if why:
                refused.append(f"{content_rules.shown(name)[:200]}: {why}")
                continue
            seen.add(content_rules.fold(name))
            files[name] = content
    return files, refused


def digest(content: bytes) -> str:
    """Return a file's fingerprint.

    Args:
        content: The file's bytes.

    Returns:
        Its SHA-256, in hex.
    """
    return hashlib.sha256(content).hexdigest()


def keep_version(name: str, content: bytes, versions: Path) -> None:
    """Keep a copy of a file that is about to be replaced.

    Args:
        name: The file's path inside the workspace.
        content: What it holds now.
        versions: The folder for old versions. The newest KEEP_VERSIONS of each file stay.
    """
    folder = versions / name
    write_atomic(folder / f"{time.time_ns()}{Path(name).suffix}", content)
    for old in sorted(folder.iterdir())[:-KEEP_VERSIONS]:
        old.unlink()


# The record holds the fingerprint of what was last placed. If the file on disk differs from it, the owner edited it.
def place_file(name: str, content: bytes, workspace: Path, record: dict[str, str], versions: Path) -> str:
    """Put one file in the workspace without losing the owner's edits.

    Args:
        name: The file's path inside the workspace.
        content: Hermes's version.
        workspace: The workspace folder.
        record: The fingerprint last placed for each path. It is updated.
        versions: The folder for old versions.

    Returns:
        "same", "new", "updated", "conflict", or "refused" when a link in the workspace leads outside it.
    """
    path, new, last = workspace / name, digest(content), record.get(name)
    if new == last:
        return "same"  # Hermes changed nothing, so an edited, moved or deleted copy is the owner's choice
    if path.is_symlink() or not path.resolve().is_relative_to(workspace.resolve()) or path.is_dir():
        return "refused"
    now = path.read_bytes() if path.exists() else None
    if now is not None and digest(now) not in (last, new):
        beside = Path(name).with_name(f"{Path(name).stem}{FROM_HERMES}{Path(name).suffix}")
        if FROM_HERMES in name:  # the owner edited that copy too, so keep both
            beside = Path(name).with_name(f"{Path(name).stem}-{new[:8]}{Path(name).suffix}")
            write_atomic(workspace / beside, content)
        elif place_file(str(beside), content, workspace, record, versions) == "refused":
            return "refused"
        record[name] = new
        return "conflict"
    if now is not None and digest(now) != new:
        keep_version(name, now, versions)
    if now is None or digest(now) != new:
        write_atomic(path, content)
    record[name] = new
    return "new" if now is None else "updated"


# One export at a time. The record is saved even when a later file fails, so a rerun continues correctly.
def place_all(files: dict[str, bytes], workspace: Path, state: Path) -> dict[str, list[str]]:
    """Put every accepted file in the workspace.

    Args:
        files: The accepted files by path.
        workspace: The workspace folder.
        state: The protected folder for the record and old versions.

    Returns:
        The paths by what happened to them.
    """
    book, results = state / "exported.json", {}
    with (state / "export.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = json.loads(book.read_text(encoding="utf-8")) if book.is_file() else {}
        record = records.setdefault(str(workspace), {})
        try:
            for name in sorted(files):
                try:
                    result = place_file(name, files[name], workspace, record, state / "versions")
                except (FileExistsError, NotADirectoryError):  # the owner has a file where this needs a folder
                    result = "refused"
                results.setdefault(result, []).append(name)
        finally:
            write_atomic(book, (json.dumps(records, indent=1) + "\n").encode())
    return results


# Every export writes a protected receipt so downstream importers can verify bytes and completeness.
def write_receipt(state: Path, workspace: Path, sandbox: str, files: dict[str, bytes],
                  results: dict[str, list[str]], refused: list[str], complete: bool) -> Path:
    """Write an atomic, owner-only export receipt.

    Args:
        state: The protected state directory.
        workspace: The workspace folder.
        sandbox: The sandbox origin name.
        files: Accepted files by relative path.
        results: Placed paths grouped by outcome.
        refused: Refusal messages from archive or placement checks.
        complete: Whether the export completed without refusals or conflicts.

    Returns:
        The path to the run-specific receipt file.
    """
    run_id = secrets.token_hex(16)
    items: dict[str, dict[str, Any]] = {}
    for outcome, paths in results.items():
        for rel_path in paths:
            if rel_path in files:
                content = files[rel_path]
                items[rel_path] = {"sha256": digest(content), "bytes": len(content), "outcome": outcome}
    payload = {
        "version": 1,
        "run_id": run_id,
        "origin": sandbox,
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "workspace_dir": str(workspace.resolve()),
        "complete": bool(complete) and not refused and not results.get("conflict"),
        "counts": {
            "new": len(results.get("new", [])),
            "updated": len(results.get("updated", [])),
            "same": len(results.get("same", [])),
            "conflict": len(results.get("conflict", [])),
            "refused": len(refused),
        },
        "items": dict(sorted(items.items())),
        "refused": list(refused),
    }
    encoded = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
    receipt_path = state / "receipts" / f"{run_id}.json"
    write_atomic(receipt_path, encoded, mode=0o600)
    write_atomic(state / "latest-receipt.json", encoded, mode=0o600)
    return receipt_path


# Nothing is placed until the whole archive has arrived and tar has reported success.
def export_workspace(workspace_dir: Path, sandbox: str = SANDBOX) -> int:
    """Fetch, check and place Hermes's work.

    Args:
        workspace_dir: The workspace folder.
        sandbox: The sandbox's name.

    Returns:
        0 when everything was placed, 1 when something was refused, 2 when the transfer failed and nothing was placed.
    """
    ssh, env = sandbox_ssh(sandbox)
    remote = ("set -eu; cd /sandbox/work; set --; for d in " + " ".join(EXPORT_SUBDIRS) + "; do if [ -d \"$d\" ]; then set -- \"$@\" \"$d\"; fi; done; "
              "[ $# -gt 0 ] || { echo 'no work folders' >&2; exit 9; }; exec tar -cf - -- \"$@\"")
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen([*ssh, remote], stdout=subprocess.PIPE, stderr=errors, stdin=subprocess.DEVNULL, env=env)
        try:
            stream = Limited(process.stdout, MAX_TOTAL)
            files, refused = read_export(stream)
            while stream.read(65536):
                pass
            code = process.wait(timeout=60)
        except (TooBig, tarfile.TarError, OSError, subprocess.TimeoutExpired) as error:
            process.kill()
            process.wait()
            code, files, refused = -1, {}, [str(error)]
        errors.seek(0)
        said = content_rules.shown(errors.read(500).decode("utf-8", "replace").strip())
    state = state_dir()
    if code:
        write_receipt(state, workspace_dir, sandbox, {}, {}, refused or [said or f"export failed with code {code}"], False)
        print(f"FAILED. Nothing was placed. {'; '.join(refused[:3])} {said}", file=sys.stderr)
        return 2
    results = place_all(files, workspace_dir, state)
    refused += [f"{name}: a link, or a file where a folder is needed, is in the way" for name in results.get("refused", [])]
    write_receipt(state, workspace_dir, sandbox, files, results, refused, not refused and not results.get("conflict"))
    print(f"Exported to {workspace_dir}: " + ", ".join(f"{len(results.get(k, []))} {k}" for k in ("new", "updated", "same", "conflict")) + f", {len(refused)} refused.")
    for name in results.get("conflict", []):
        print(f"CONFLICT: you edited {name}. Yours is unchanged. Hermes's version is beside it, with {FROM_HERMES} in its name.")
    for line in refused:
        print(f"REFUSED: {line}", file=sys.stderr)
    return 1 if refused else 0


# Exit 1 means something was refused, and 2 means nothing was moved.
def main(argv: Optional[list[str]] = None) -> int:
    """Read the command line and run one action.

    Args:
        argv: The arguments, for tests.

    Returns:
        The action's exit code.
    """
    parser = argparse.ArgumentParser(description="Bring Hermes's work out safely, and send the project list in.")
    parser.add_argument("--workspace", type=Path, help="the workspace folder, instead of the saved one")
    parser.add_argument("--sandbox", default=SANDBOX, help="the sandbox's name")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("init", help="create the folders and save their location").add_argument("--workspace", type=Path, dest="init_workspace")
    actions.add_parser("push-index", help="send projects-index.json into the sandbox")
    actions.add_parser("export", help="bring finished work out")
    args = parser.parse_args(argv)
    workspace = resolve_workspace_dir(getattr(args, "init_workspace", None) or args.workspace)
    if args.action == "init":
        print(f"Workspace ready: {init_workspace(workspace)}")
        return 0
    try:
        return (push_project_index if args.action == "push-index" else export_workspace)(workspace, args.sandbox)
    except (RuntimeError, subprocess.SubprocessError) as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
