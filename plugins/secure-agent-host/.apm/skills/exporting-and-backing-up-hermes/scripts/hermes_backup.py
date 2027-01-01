#!/usr/bin/env python3
"""Back up Hermes, prove that a backup works, and restore one.

  python3 scripts/hermes_backup.py create
  python3 scripts/hermes_backup.py verify FILE
  python3 scripts/hermes_backup.py rehearse FILE
  python3 scripts/hermes_backup.py restore FILE --yes

Purpose:
    Everything Hermes knows lives inside its sandbox, and is lost when the sandbox is deleted. This makes a copy
    on the Mac with Hermes's own `hermes backup`, which snapshots each database safely while it runs. Passes and
    settings are left out, because provisioning writes fresh ones. Every scheduled job in a backup is paused, so
    nothing runs by surprise after a restore. A restore stops Hermes first, and always backs up what is there.

Usage Examples:
    python3 scripts/hermes_backup.py create --rehearse
    python3 scripts/hermes_backup.py --sandbox hermes-rehearsal restore FILE --yes

Key Input Dependencies:
    - scripts/hermes_workspace_sync.py, for the connection and the protected folder, and the project's scripts/content_rules.py
    - Hermes v1.1.1 in the sandbox, for `hermes backup` and `hermes import`
    - Python 3.12 or later, standard library only

Output:
    STATE/backups/hermes-DATE.tar, readable only by the owner. It holds hermes.zip, work.tar and manifest.json.

Key Functions:
    backup_dir() - Return the protected backup folder.
    run_remote() - Run a Python program inside the sandbox and return its JSON answer.
    fetch() - Copy a backup out of the sandbox, within a size limit.
    unpack() - Take the parts out of a backup file, checking each fingerprint.
    count_database() - Check one database and count its rows.
    inspect() - Check a backup's parts and describe what they hold.
    digest_file() - Return a file's SHA-256 fingerprint.
    create() - Make a backup, check it, and only then keep it.
    verify() - Check a backup file on the Mac.
    differences() - Compare what a backup holds with what a sandbox holds.
    send_and_import() - Import a backup into a folder inside the sandbox.
    rehearse() - Restore into a scratch folder in the sandbox, compare, and delete it.
    restore() - Replace the sandbox's data with a backup.
    prune() - Delete the oldest automatic backups.
    main() - Read the command line and run one action.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hermes_workspace_sync as sync  # noqa: E402
import content_rules  # noqa: E402  (sync says where it is)

MAX_BACKUP, MAX_UNPACKED, KEEP = 2 * 2**30, 8 * 2**30, 14
PARTS = ("hermes.zip", "work.tar")
AUTOMATIC = re.compile(r"hermes-\d{8}T\d{6}Z\.tar")
HERMES = "/opt/hermes/.venv/bin/hermes"
PYTHON = "/opt/hermes/.venv/bin/python"

# Runs in the sandbox. Drops settings and passes, then sends both parts as one tar. Nothing the agent leaves lying
# about may stop a backup: links, special files and unreadable files are left out and named in a note.
MAKE = r"""
import io, os, pathlib, re, stat, subprocess, sys, tarfile, tempfile, zipfile
os.umask(0o077)
home = pathlib.Path("/sandbox/hermes-data")
env = {**os.environ, "HOME": str(home), "HERMES_HOME": str(home)}
secret_files = ("web-gateway.pass", "webapp-session.key", "webapp/session-token", ".env", "config.yaml")
secrets = set()
for name in secret_files:
    if (home / name).is_file():
        secrets |= {m.encode() for m in re.findall(r"[0-9a-f]{40,}", (home / name).read_text())}
drop = re.compile(r"(config\.yaml.*|\.env|auth\.json|vault\..*|.*\.(pass|key|pid|lock)|webapp/.*|plugins/(controlled_web|owner_workspace)/.*|start-webapp\.sh"
                  r"|gateway[-._].*|runtime/.*|state/.*|\.local/.*|logs/.*|webapp\.log|terminal-sessions/.*|cron/(ticker|dispatch).*|sessions/request_dump_.*)")
with tempfile.TemporaryDirectory(dir="/tmp") as folder:
    folder = pathlib.Path(folder)
    subprocess.run(["HERMES", "backup", "--routines-paused", "-k", "0", "-o", str(folder / "full.zip")], env=env, check=True, stdout=sys.stderr)
    with zipfile.ZipFile(folder / "full.zip") as old, zipfile.ZipFile(folder / "hermes.zip", "w", zipfile.ZIP_DEFLATED) as new:
        for item in old.infolist():
            if item.is_dir() or drop.fullmatch(item.filename):
                continue
            data = old.read(item)
            if any(s in data for s in secrets):
                print("NOTE: it holds a copy of a disposable pass, in", ascii(item.filename), file=sys.stderr)
            new.writestr(item.filename, data)
    work = pathlib.Path("/sandbox/work")
    with tarfile.open(folder / "work.tar", "w") as out:
        for path in sorted(p for p in work.rglob("*") if p.is_symlink() or not p.is_dir()):
            name = str(path.relative_to(work))
            try:
                if not stat.S_ISREG(path.lstat().st_mode): raise OSError("a link or special file")
                if path.stat().st_size > 256 * 2**20: raise OSError("too big")
                data = path.read_bytes()
            except OSError as error:
                print("NOTE: left out", ascii(name), "because it is", error.strerror or error, file=sys.stderr)
                continue
            if any(s in data for s in secrets):
                print("NOTE: it holds a copy of a disposable pass, in", ascii(name), file=sys.stderr)
            item = tarfile.TarInfo(name)
            item.size, item.mode, item.mtime = len(data), 0o755 if os.access(path, os.X_OK) else 0o644, int(path.lstat().st_mtime)
            out.addfile(item, io.BytesIO(data))
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as out:
        for name in ("hermes.zip", "work.tar"):
            out.add(folder / name, arcname=name)
""".replace("HERMES\", \"backup", f"{HERMES}\", \"backup")

# Runs in the sandbox. Describes the data in one Hermes folder and one work folder, in the same form as inspect().
DESCRIBE = r"""
import hashlib, json, os, pathlib, sqlite3, sys
home, work = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
rows, bad = {}, []
for path in sorted(home.rglob("*.db")):
    name = str(path.relative_to(home))
    if name.startswith(("backups/", "cache/", "state-snapshots/")): continue
    base = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    if base.execute("pragma integrity_check").fetchone()[0] != "ok": bad.append(name)
    rows[name] = {t: base.execute(f'select count(*) from "{t}"').fetchone()[0] for (t,) in base.execute(
        "select name from sqlite_master where type='table' and sql not like 'CREATE VIRTUAL%' and name not like '%fts%' and name not like 'sqlite_%'")}
def prints(base, names): return {str(p.relative_to(base)): hashlib.sha256(p.read_bytes()).hexdigest() for n in names for p in sorted(base.glob(n)) if not p.is_symlink() and p.is_file() and os.access(p, os.R_OK)}
jobs = home / "cron/jobs.json"
jobs = json.loads(jobs.read_text()).get("jobs", []) if jobs.is_file() else []
print(json.dumps({"databases": rows, "damaged": bad, "memories": prints(home, ["memories/*", "SOUL.md"]), "work": prints(work, ["**/*"]),
    "jobs": {j["id"]: {"name": j.get("name"), "enabled": bool(j.get("enabled", True))} for j in jobs}}))
"""

# Runs in the sandbox. Unpacks the parts sent to it, then lets Hermes check and import them. A marker in a scratch
# home stops `hermes import` from trying to install a background service.
IMPORT = r"""
import os, pathlib, subprocess, sys, tarfile, tempfile
os.umask(0o077)
home, work = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
home.mkdir(parents=True, exist_ok=True); work.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir="/tmp") as folder:
    folder = pathlib.Path(folder)
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as parts:
        for item in parts:
            if item.name in ("hermes.zip", "work.tar") and item.isreg():
                with open(folder / item.name, "wb") as out:
                    source = parts.extractfile(item)
                    while block := source.read(1 << 20): out.write(block)
    (folder / "home/.hermes").mkdir(parents=True); (folder / "home/.hermes/config.yaml").write_text("{}\n")
    env = {**os.environ, "HOME": str(folder / "home"), "HERMES_HOME": str(home)}
    subprocess.run(["HERMES", "import", "--force", str(folder / "hermes.zip")], env=env, check=True, stdout=sys.stderr, stdin=subprocess.DEVNULL)
    with tarfile.open(folder / "work.tar") as archive:
        archive.extractall(work, filter="data")
print("{}")
""".replace("[\"HERMES", f"[\"{HERMES}")

# Runs in the sandbox. Stops every Hermes process that holds the data, and proves that none is left.
STOP = r"""
import os, pathlib, signal, sys, time
def holders():
    found = []
    for folder in pathlib.Path("/proc").glob("[0-9]*"):
        if int(folder.name) in (os.getpid(), os.getppid()): continue
        try: links = [os.readlink(f) for f in (folder / "fd").iterdir()]
        except OSError: continue
        if any(l.startswith("/sandbox/hermes-data/") for l in links): found.append(int(folder.name))
    return found
for sign, wait in ((signal.SIGTERM, 60), (signal.SIGKILL, 10)):
    for pid in holders():
        try: os.kill(pid, sign)
        except ProcessLookupError: pass
    end = time.monotonic() + wait
    while holders() and time.monotonic() < end: time.sleep(0.5)
left = holders()
print("{}" if not left else "")
sys.exit(f"still running: {left}" if left else 0)
"""


def backup_dir() -> Path:
    """Return the protected backup folder.

    Returns:
        STATE/backups, which only the owner can open.
    """
    path = sync.state_dir() / "backups"
    path.mkdir(mode=0o700, exist_ok=True)
    return path


# The program goes in as an argument and any data through the input, so nothing is left on the sandbox's disk.
def run_remote(sandbox: str, program: str, *args: str, data: Optional[Path] = None) -> dict[str, Any]:
    """Run a Python program inside the sandbox and return its JSON answer.

    Args:
        sandbox: The sandbox's name.
        program: The Python source.
        args: Plain words for the program. They must need no quoting.
        data: A file to send as the program's input, if any.

    Returns:
        The program's answer.

    Raises:
        RuntimeError: When the program fails.
    """
    ssh, env = sync.sandbox_ssh(sandbox)
    encoded = program.encode().hex()
    command = f"{PYTHON} -I -c 'exec(bytes.fromhex(\"{encoded}\").decode())' {' '.join(args)}"
    with (data or Path(os.devnull)).open("rb") as source:
        done = subprocess.run([*ssh, command], stdin=source, capture_output=True, env=env, timeout=1800)
    if done.returncode:
        raise RuntimeError(f"it failed inside {sandbox}: {done.stderr.decode('utf-8', 'replace')[-1500:]}")
    return json.loads(done.stdout.decode().strip().splitlines()[-1])


# The file is written as it arrives, so a large backup never has to fit in memory.
def fetch(sandbox: str, target: Path) -> list[str]:
    """Copy a backup out of the sandbox, within a size limit.

    Args:
        sandbox: The sandbox's name.
        target: The file to write.

    Returns:
        Notes about what was left out, safe to print.

    Raises:
        RuntimeError: When the sandbox reports a failure or sends too much.
    """
    ssh, env = sync.sandbox_ssh(sandbox)
    command = f"{PYTHON} -I -c 'exec(bytes.fromhex(\"{MAKE.encode().hex()}\").decode())'"
    with tempfile.TemporaryFile() as errors, target.open("wb") as out:
        process = subprocess.Popen([*ssh, command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, env=env)
        stream = sync.Limited(process.stdout, MAX_BACKUP)
        try:
            while block := stream.read(1 << 20):
                out.write(block)
            code = process.wait(timeout=60)
        except (sync.TooBig, OSError, subprocess.TimeoutExpired) as error:
            process.kill()
            process.wait()
            raise RuntimeError(f"the copy was stopped: {error}") from error
        errors.seek(0)
        said = errors.read(1 << 20).decode("utf-8", "replace")
    if code:
        raise RuntimeError(f"the backup failed inside {sandbox}: {said[-1500:]}")
    return [content_rules.shown(line)[:300] for line in said.splitlines() if line.startswith("NOTE: ")][:50]


# Only the three expected names are ever written, so the archive can't choose where a file lands.
def unpack(archive: Path, folder: Path) -> dict[str, Any]:
    """Take the parts out of a backup file, checking each fingerprint.

    Args:
        archive: The backup file, or the copy just fetched, which has no manifest yet.
        folder: An empty folder for the parts.

    Returns:
        The manifest, or an empty dictionary when there is none.

    Raises:
        RuntimeError: When a part is missing, repeated or changed.
    """
    with tarfile.open(archive, "r:") as parts:
        members = {m.name: m for m in parts.getmembers() if m.isreg()}
        if len(parts.getmembers()) != len(members) or not set(PARTS) <= set(members) <= {*PARTS, "manifest.json"}:
            raise RuntimeError("this isn't a backup made by this script, or it is damaged")
        manifest = json.loads(parts.extractfile(members["manifest.json"]).read()) if "manifest.json" in members else {}
        for name in PARTS:
            seen, source = hashlib.sha256(), parts.extractfile(members[name])
            with (folder / name).open("wb") as out:
                while block := source.read(1 << 20):
                    seen.update(block)
                    out.write(block)
            if manifest and manifest["sha256"][name] != seen.hexdigest():
                raise RuntimeError(f"{name} has changed since the backup was made")
    return manifest


# A database from the sandbox is hostile input, so nothing stored in it may run.
def count_database(path: Path) -> dict[str, int]:
    """Check one database and count its rows.

    Args:
        path: The database file. It came from the sandbox, so it is opened read-only with its own code switched off.

    Returns:
        The number of rows in each ordinary table.

    Raises:
        RuntimeError: When the database is damaged.
    """
    base = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
    try:
        base.execute("pragma trusted_schema=off")
        if base.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise RuntimeError(f"{path.name} is damaged")
        tables = base.execute("select name from sqlite_master where type='table' and sql not like 'CREATE VIRTUAL%' "
                              "and name not like '%fts%' and name not like 'sqlite_%'").fetchall()
        return {t: base.execute('select count(*) from "' + t.replace('"', '""') + '"').fetchone()[0] for (t,) in tables}
    except sqlite3.DatabaseError as error:
        raise RuntimeError(f"{path.name} can't be read: {error}") from error
    finally:
        base.close()


# This reads the copy on the Mac, not the sandbox's own account of it.
def inspect(folder: Path) -> dict[str, Any]:
    """Check a backup's parts and describe what they hold.

    Args:
        folder: The folder with hermes.zip and work.tar.

    Returns:
        Rows in each database, fingerprints of memories and work files, and the scheduled jobs.

    Raises:
        RuntimeError: When a part is damaged, a database is missing, or a job isn't paused.
    """
    found: dict[str, Any] = {"databases": {}, "memories": {}, "work": {}, "jobs": {}}
    with zipfile.ZipFile(folder / "hermes.zip") as archive:
        if archive.testzip() or sum(i.file_size for i in archive.infolist()) > MAX_UNPACKED:
            raise RuntimeError("hermes.zip is damaged or too big")
        for name in archive.namelist():
            if name.endswith(".db"):
                copy = folder / "check.db"
                copy.write_bytes(archive.read(name))
                found["databases"][name] = count_database(copy)
                copy.unlink()
            elif name.startswith("memories/") or name == "SOUL.md":
                found["memories"][name] = sync.digest(archive.read(name))
            elif name == "cron/jobs.json":
                found["jobs"] = {j["id"]: {"name": j.get("name"), "enabled": bool(j.get("enabled", True))} for j in json.loads(archive.read(name)).get("jobs", [])}
    if "state.db" not in found["databases"]:
        raise RuntimeError("the conversations (state.db) are missing")
    if any(job["enabled"] for job in found["jobs"].values()):
        raise RuntimeError("a scheduled job isn't paused, so it could run by itself after a restore")
    with tarfile.open(folder / "work.tar", "r:") as archive:
        if any(not (m.isreg() or m.isdir()) for m in archive.getmembers()):
            raise RuntimeError("work.tar holds a link or special file, so it couldn't be restored")
        found["work"] = {m.name.removeprefix("./"): sync.digest(archive.extractfile(m).read()) for m in archive if m.isreg()}
    return found


def digest_file(path: Path) -> str:
    """Return a file's SHA-256 fingerprint.

    Args:
        path: The file.

    Returns:
        The fingerprint in hexadecimal.
    """
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


# The file gets its real name only after it has passed, so a half-made backup can never look like a good one.
def create(sandbox: str, label: str = "", rehearsed: bool = False) -> Path:
    """Make a backup, check it, and only then keep it.

    Args:
        sandbox: The sandbox's name.
        label: A word to add to the name. A labelled backup is never deleted automatically.
        rehearsed: True to also restore it into a scratch folder first.

    Returns:
        The backup file.

    Raises:
        RuntimeError: When any check fails. Nothing is kept.
    """
    now = datetime.now(timezone.utc)
    target = backup_dir() / f"hermes-{now:%Y%m%dT%H%M%SZ}{'-' + label if label else ''}.tar"
    live = run_remote(sandbox, DESCRIBE, "/sandbox/hermes-data", "/sandbox/work")["jobs"]
    with tempfile.TemporaryDirectory(dir=backup_dir()) as name:
        folder = Path(name)
        notes = fetch(sandbox, folder / "fetched.tar")
        unpack(folder / "fetched.tar", folder)
        holds = inspect(folder)
        manifest = {"format": 1, "made": now.isoformat(timespec="seconds"), "sandbox": sandbox, "holds": holds, "notes": notes,
                    "jobs_that_were_on": sorted(i for i, j in live.items() if j["enabled"]),
                    "sha256": {part: digest_file(folder / part) for part in PARTS}}
        with tarfile.open(folder / "done.tar", "w") as out:
            data = json.dumps(manifest, indent=1).encode()
            entry = tarfile.TarInfo("manifest.json")
            entry.size = len(data)
            out.addfile(entry, io.BytesIO(data))
            for part in PARTS:
                out.add(folder / part, arcname=part)
        os.chmod(folder / "done.tar", 0o600)
        if rehearsed:
            rehearse(folder / "done.tar", sandbox)
        os.replace(folder / "done.tar", target)
    print("\n".join(notes) + "\n" if notes else "", end="")
    if any("disposable pass" in note for note in notes):
        print("Replace the passes: install_four_account_daemons.py install --rotate-keys, then provision_agenthost_sandbox.py --configure-only")
    print(f"Backed up: {target} ({target.stat().st_size:,} bytes, {holds['databases']['state.db'].get('messages', 0)} messages, "
          f"{len(holds['work'])} work files, {len(holds['jobs'])} scheduled jobs)")
    return target


def verify(archive: Path) -> dict[str, Any]:
    """Check a backup file on the Mac.

    Args:
        archive: The backup file.

    Returns:
        Its manifest.

    Raises:
        RuntimeError: When anything is damaged or differs from the manifest.
    """
    with tempfile.TemporaryDirectory(dir=backup_dir()) as name:
        manifest = unpack(archive, Path(name))
        if not manifest or inspect(Path(name)) != manifest["holds"]:
            raise RuntimeError("the contents don't match the manifest")
    return manifest


# Hermes adds rows of its own when it opens a store, so more rows are fine and fewer are not.
def differences(holds: dict[str, Any], found: dict[str, Any]) -> list[str]:
    """Compare what a backup holds with what a sandbox holds.

    Args:
        holds: The description in the backup's manifest.
        found: The description from the sandbox after an import.

    Returns:
        One line for each thing that is missing, changed or damaged.
    """
    wrong = [f"{name} is damaged" for name in found["damaged"]]
    for name, tables in holds["databases"].items():
        wrong += [f"{name}: {table} has {found['databases'].get(name, {}).get(table, 0)} rows, not {rows}"
                  for table, rows in tables.items() if found["databases"].get(name, {}).get(table, 0) < rows]
    for kind in ("memories", "work"):
        wrong += [f"{name} is missing or different" for name, seen in holds[kind].items() if found[kind].get(name) != seen]
    wrong += [f"the job {job} is missing or not paused" for job in holds["jobs"] if found["jobs"].get(job, {"enabled": True})["enabled"]]
    return wrong


def send_and_import(archive: Path, sandbox: str, home: str, work: str) -> list[str]:
    """Import a backup into a folder inside the sandbox.

    Args:
        archive: The backup file.
        sandbox: The sandbox's name.
        home: The Hermes data folder to fill.
        work: The work folder to fill.

    Returns:
        What differs from the backup afterwards. An empty list means everything arrived.
    """
    manifest = verify(archive)
    run_remote(sandbox, IMPORT, home, work, data=archive)
    return differences(manifest["holds"], run_remote(sandbox, DESCRIBE, home, work))


def rehearse(archive: Path, sandbox: str) -> None:
    """Restore into a scratch folder in the sandbox, compare, and delete it.

    Args:
        archive: The backup file.
        sandbox: The sandbox's name. Its real data isn't touched.

    Raises:
        RuntimeError: When the restored copy differs from the backup.
    """
    scratch = f"/tmp/restore-rehearsal-{os.urandom(6).hex()}"
    try:
        wrong = send_and_import(archive, sandbox, f"{scratch}/hermes", f"{scratch}/work")
    finally:
        ssh, env = sync.sandbox_ssh(sandbox)
        subprocess.run([*ssh, f"rm -rf {scratch}"], env=env, timeout=120, check=False)
    if wrong:
        raise RuntimeError("the rehearsed restore differs:\n  " + "\n  ".join(wrong[:20]))
    print("Rehearsed: it restores completely into a scratch folder.")


# Hermes is started again whatever happens. If the import failed, the safety backup's name is printed.
def restore(archive: Path, sandbox: str, restart: bool = True) -> None:
    """Replace the sandbox's data with a backup.

    Args:
        archive: The backup file.
        sandbox: The sandbox's name.
        restart: False when the caller starts Hermes itself.

    Raises:
        RuntimeError: When a check fails.
    """
    manifest = verify(archive)
    safety = create(sandbox, label="before-restore") if run_remote(sandbox, DESCRIBE, "/sandbox/hermes-data", "/sandbox/work")["databases"].get("state.db") else None
    run_remote(sandbox, STOP)
    try:
        wrong = send_and_import(archive, sandbox, "/sandbox/hermes-data", "/sandbox/work")
    except RuntimeError as error:
        raise RuntimeError(f"{error}\nThe data from before is in {safety}") from error
    finally:
        if restart:
            ssh, env = sync.sandbox_ssh(sandbox)
            started = subprocess.run([*ssh, "/sandbox/hermes-data/start-webapp.sh"], env=env, timeout=120, capture_output=True).returncode == 0
            print("Hermes is running again." if started else "Hermes did NOT start. Run provision_agenthost_sandbox.py --configure-only", flush=True)
    if wrong:
        raise RuntimeError("the restored data differs from the backup:\n  " + "\n  ".join(wrong[:20]) + f"\nThe data from before is in {safety}")
    print(f"Restored {archive.name} into {sandbox}, and checked it. Files newer than the backup were kept.")
    names = [str(manifest["holds"]["jobs"][job]["name"]) for job in manifest["jobs_that_were_on"] if job in manifest["holds"]["jobs"]]
    if names:
        print("Scheduled jobs are PAUSED. These were on: " + ", ".join(names) + ". Resume them on the Routines page.")


def prune(keep: int = KEEP) -> None:
    """Delete the oldest automatic backups.

    Args:
        keep: How many to keep. Labelled backups and other files are never deleted.
    """
    for old in sorted(p for p in backup_dir().iterdir() if AUTOMATIC.fullmatch(p.name))[:-keep]:
        old.unlink()


# Restoring needs --yes, because it replaces live data.
def main(argv: Optional[list[str]] = None) -> int:
    """Read the command line and run one action.

    Args:
        argv: The arguments, for tests.

    Returns:
        0 when it worked, 1 when it failed.
    """
    parser = argparse.ArgumentParser(description="Back up Hermes, prove a backup works, and restore one.")
    parser.add_argument("--sandbox", default=sync.SANDBOX, help="the sandbox's name")
    actions = parser.add_subparsers(dest="action", required=True)
    make = actions.add_parser("create", help="make and check a backup")
    make.add_argument("--label", default="", help="a word for the name. Labelled backups are never deleted automatically")
    make.add_argument("--rehearse", action="store_true", help="also restore it into a scratch folder")
    for name in ("verify", "rehearse", "restore"):
        action = actions.add_parser(name)
        action.add_argument("file", type=Path)
        if name == "restore":
            action.add_argument("--yes", action="store_true", help="confirm that the live data may be replaced")
    args = parser.parse_args(argv)
    try:
        if args.action == "create":
            if args.label and not sync.SLUG.fullmatch(args.label):
                parser.error("the label may hold lower-case letters, digits and hyphens")
            create(args.sandbox, args.label, args.rehearse)
            prune()
        elif args.action == "verify":
            print(f"Good. Made {verify(args.file)['made']}.")
        elif args.action == "rehearse":
            rehearse(args.file, args.sandbox)
        elif not args.yes:
            parser.error("this replaces the live data. Add --yes to go on")
        else:
            restore(args.file, args.sandbox)
    except (RuntimeError, OSError, ValueError, KeyError, sqlite3.Error, tarfile.TarError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
