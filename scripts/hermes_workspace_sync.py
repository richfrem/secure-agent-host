#!/usr/bin/env python3
"""Owner-initiated workspace export, project-index sync, and backup/restore for Hermes.

  python3 scripts/hermes_workspace_sync.py init --workspace ~/Projects/hermes-workspace
  python3 scripts/hermes_workspace_sync.py push-index
  python3 scripts/hermes_workspace_sync.py export
  python3 scripts/hermes_workspace_sync.py backup
  python3 scripts/hermes_workspace_sync.py restore /path/to/hermes-snapshot.tar.gz

Purpose:
    Provides controlled, host-initiated synchronization between the isolated Hermes
    sandbox (hermes-dev) and a configurable owner-accessible workspace directory
    outside any Git repository. Preserves four-account isolation (ADR 0012): runs as
    the owner via OpenShell SSH rather than granting agenthost or the sandbox any
    bind mount or path to the owner's home or Projects directory. Scans all exported
    Markdown/text files for hidden Unicode/bidi control characters before writing.

Usage Examples:
    python3 scripts/hermes_workspace_sync.py init --workspace ~/Projects/hermes-workspace
    python3 scripts/hermes_workspace_sync.py push-index
    python3 scripts/hermes_workspace_sync.py export
    python3 scripts/hermes_workspace_sync.py backup
    python3 scripts/hermes_workspace_sync.py restore ~/Projects/hermes-workspace/backups/<file>.tar.gz

Key Input Dependencies:
    - ~/.config/secure-agent-host/workspace.json (configurable workspace destination)
    - temp/llama-server-trial/ssh-config-dev and temp/podman-sandbox-trial/xdg-*
    - Python standard library only

Output:
    Manages <workspace>/{projects-index.json,inbox,projects,briefings,handoffs,backups}.

Key Functions:
    resolve_workspace_dir() - Resolve configurable workspace directory from CLI, env, or config.
    save_workspace_config() - Persist workspace_dir in ~/.config/secure-agent-host/workspace.json (0600).
    init_workspace() - Create workspace folders and starter projects-index.json if absent.
    find_hidden_chars() - Detect hidden bidi or zero-width control characters in exported text.
    _ssh_cmd() - Build owner SSH command and XDG environment for hermes-dev.
    push_project_index() - Copy projects-index.json and deterministic capture_idea.py into hermes-dev.
    _safe_extract_export() - Safely extract exported sandbox files with path and Unicode checks.
    export_workspace() - Stream /sandbox/work outputs from hermes-dev with path and Unicode checks.
    backup_sandbox() - Create a consistent SQLite + workspace tar.gz snapshot in <workspace>/backups.
    restore_sandbox() - Restore a previously created snapshot archive into hermes-dev.
    main() - CLI entry point for init, push-index, export, backup, and restore.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "temp" / "podman-sandbox-trial"
SSH_CFG = ROOT / "temp" / "llama-server-trial" / "ssh-config-dev"
CONFIG_FILE = Path.home() / ".config" / "secure-agent-host" / "workspace.json"
SANDBOX_HOST = "openshell-hermes-dev.default"
EXPORT_SUBDIRS = ("inbox", "projects", "briefings", "handoffs")
WORKSPACE_SUBDIRS = (*EXPORT_SUBDIRS, "backups")
HIDDEN_CODEPOINTS = frozenset({
    0x200B, 0x200C, 0x200D, 0x200E, 0x200F,
    0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
    0x2066, 0x2067, 0x2068, 0x2069,
})

STARTER_PROJECT_INDEX = {
    "version": 1,
    "projects": [
        {
            "name": "Secure Agent Host",
            "slug": "secure-agent-host",
            "description": "Self-hosted hardened AI agent envelope, remote access, and local inference.",
            "aliases": ["hermes-host", "agent-host", "openshell"],
        },
    ],
}

CAPTURE_IDEA_PY = """#!/usr/bin/env python3
import argparse, datetime, json, pathlib, re, sys

WORK = pathlib.Path("/sandbox/work")
INDEX = WORK / "projects-index.json"


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "untitled"


def _match_project(query: str) -> str:
    if not query or not INDEX.is_file():
        return ""
    q = query.strip().lower()
    data = json.loads(INDEX.read_text(encoding="utf-8"))
    for p in data.get("projects", []):
        names = [p.get("name", ""), p.get("slug", ""), *(p.get("aliases") or [])]
        if any(q == n.lower() or q in n.lower() for n in names if n):
            return p.get("slug") or _slugify(p.get("name", ""))
    return _slugify(query)


def main() -> int:
    ap = argparse.ArgumentParser(description="Deterministic idea & project note capture.")
    ap.add_argument("--idea", required=True, help="Exact verbatim idea text")
    ap.add_argument("--summary", default="", help="Short categorized summary")
    ap.add_argument("--project", default="", help="Project name or alias")
    ap.add_argument("--kind", choices=("inbox", "project", "briefing", "handoff"), default="inbox")
    args = ap.parse_args()
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    day = ts[:10]
    slug = _match_project(args.project)
    if args.kind == "project" and slug:
        dst = WORK / "projects" / slug / "notes.md"
    elif args.kind == "briefing":
        dst = WORK / "briefings" / f"{day}-briefing.md"
    elif args.kind == "handoff":
        dst = WORK / "handoffs" / f"{day}-{slug or 'general'}-handoff.md"
    else:
        dst = WORK / "inbox" / f"{day}-ideas.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    entry = f"\\n## {ts}" + (f" [{slug}]" if slug else "") + "\\n"
    if args.summary:
        entry += f"**Summary:** {args.summary}\\n\\n"
    entry += f"**Original wording:**\\n> {args.idea}\\n"
    with dst.open("a", encoding="utf-8") as fh:
        fh.write(entry)
    print(f"SAVED:{dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""


# Resolves the owner's configurable workspace directory from CLI, env, or workspace.json.
def resolve_workspace_dir(
    explicit: Optional[Path] = None,
    config_file: Path = CONFIG_FILE,
) -> Path:
    """Resolve the owner-accessible workspace directory.

    Args:
        explicit: Optional --workspace CLI override.
        config_file: Path to the local workspace.json config file.

    Returns:
        Resolved Path to the owner's workspace directory.
    """
    if explicit is not None:
        return explicit.expanduser().resolve()
    env_dir = os.environ.get("HERMES_WORKSPACE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if config_file.is_file():
        data = json.loads(config_file.read_text(encoding="utf-8"))
        val = str(data.get("workspace_dir", "")).strip()
        if val:
            return Path(val).expanduser().resolve()
    return (Path.home() / "Projects" / "hermes-workspace").resolve()


# Persists the owner's workspace path in ~/.config/secure-agent-host/workspace.json (0600).
def save_workspace_config(workspace_dir: Path, config_file: Path = CONFIG_FILE) -> None:
    """Persist workspace_dir in the owner's local config file with 0600 permissions.

    Args:
        workspace_dir: Owner-accessible workspace directory to save.
        config_file: Target JSON configuration file path.
    """
    config_file.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"workspace_dir": str(workspace_dir)}, indent=2) + "\n"
    config_file.write_text(payload, encoding="utf-8")
    os.chmod(config_file, 0o600)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions


# Creates workspace subdirectories and a starter projects-index.json without touching Git.
def init_workspace(workspace_dir: Path, config_file: Path = CONFIG_FILE) -> Path:
    """Initialize the configurable workspace layout and starter projects-index.json.

    Args:
        workspace_dir: Target owner-accessible workspace directory.
        config_file: Local config file where workspace_dir is persisted.

    Returns:
        Path to the initialized workspace directory.
    """
    workspace_dir.mkdir(parents=True, exist_ok=True)
    for sub in WORKSPACE_SUBDIRS:
        (workspace_dir / sub).mkdir(parents=True, exist_ok=True)
    idx = workspace_dir / "projects-index.json"
    if not idx.is_file():
        idx.write_text(json.dumps(STARTER_PROJECT_INDEX, indent=2) + "\n", encoding="utf-8")
    save_workspace_config(workspace_dir, config_file)
    return workspace_dir


# Scans exported text for hidden Unicode bidi or zero-width control characters.
def find_hidden_chars(text: str) -> list[str]:
    """Return formatted hex codepoints for any hidden bidi or zero-width characters.

    Args:
        text: Decoded text content to inspect.

    Returns:
        List of 'U+XXXX' strings for disallowed hidden characters found.
    """
    found = sorted({f"U+{ord(ch):04X}" for ch in text if ord(ch) in HIDDEN_CODEPOINTS})
    return found


# Builds the owner SSH command and OpenShell XDG environment for hermes-dev.
def _ssh_cmd(ssh_cfg: Path = SSH_CFG) -> tuple[list[str], dict[str, str]]:
    """Return the SSH command prefix and XDG environment for hermes-dev.

    Args:
        ssh_cfg: Path to the OpenShell-generated ssh-config-dev file.

    Returns:
        Tuple of (ssh_argv, env_dict).
    """
    env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(TRIAL / "xdg-config"),
        "XDG_DATA_HOME": str(TRIAL / "xdg-data"),
        "XDG_STATE_HOME": str(TRIAL / "xdg-state"),
    }
    return ["ssh", "-F", str(ssh_cfg), SANDBOX_HOST], env


# Copies projects-index.json and deterministic capture_idea.py into /sandbox/work.
def push_project_index(workspace_dir: Path, ssh_cfg: Path = SSH_CFG) -> int:
    """Push approved projects-index.json and capture_idea.py into hermes-dev.

    Args:
        workspace_dir: Owner's workspace directory containing projects-index.json.
        ssh_cfg: Path to ssh-config-dev.

    Returns:
        0 on success, 1 on validation or transfer error.
    """
    idx = workspace_dir / "projects-index.json"
    if not idx.is_file():
        print(f"ERROR: missing {idx}; run `init` first.", file=sys.stderr)
        return 1
    data = json.loads(idx.read_text(encoding="utf-8"))
    if not isinstance(data.get("projects"), list):
        print("ERROR: projects-index.json must contain a 'projects' list.", file=sys.stderr)
        return 1
    ssh, env = _ssh_cmd(ssh_cfg)
    dirs = " ".join(f"/sandbox/work/{s}" for s in (*EXPORT_SUBDIRS, "bin"))
    subprocess.run([*ssh, f"mkdir -p {dirs}"], env=env, check=True)
    subprocess.run(
        [*ssh, "cat > /sandbox/work/projects-index.json && chmod 644 /sandbox/work/projects-index.json"],
        input=idx.read_text(encoding="utf-8"), text=True, env=env, check=True,
    )
    subprocess.run(
        [*ssh, "cat > /sandbox/work/bin/capture_idea.py && chmod 755 /sandbox/work/bin/capture_idea.py"],
        input=CAPTURE_IDEA_PY, text=True, env=env, check=True,
    )
    print(f"Synced projects-index.json ({len(data['projects'])} projects) and capture_idea.py to hermes-dev.")
    return 0


# Extracts a tar stream safely into workspace_dir while rejecting traversal, symlinks, and hidden chars.
def _safe_extract_export(tar_bytes: bytes, workspace_dir: Path) -> tuple[int, list[str]]:
    """Safely extract exported sandbox files into workspace_dir with Unicode scanning.

    Args:
        tar_bytes: Raw tar archive bytes streamed from /sandbox/work.
        workspace_dir: Destination owner workspace directory.

    Returns:
        Tuple of (exported_file_count, list_of_rejected_reasons).
    """
    count = 0
    rejected: list[str] = []
    base = workspace_dir.resolve()
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:*") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel = Path(member.name)
            if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] not in EXPORT_SUBDIRS:
                rejected.append(f"disallowed_path:{member.name}")
                continue
            dst = (base / rel).resolve()
            if not str(dst).startswith(str(base) + os.sep):
                rejected.append(f"path_escape:{member.name}")
                continue
            fh = tf.extractfile(member)
            if fh is None:
                continue
            raw = fh.read()
            if dst.suffix.lower() in (".md", ".txt", ".json", ".yaml", ".yml", ".csv"):
                hidden = find_hidden_chars(raw.decode("utf-8", errors="replace"))
                if hidden:
                    rejected.append(f"hidden_chars:{member.name}:{','.join(hidden)}")
                    continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(raw)
            count += 1
    return count, rejected


# Streams /sandbox/work/{inbox,projects,briefings,handoffs} out of hermes-dev into workspace_dir.
def export_workspace(workspace_dir: Path, ssh_cfg: Path = SSH_CFG) -> int:
    """Export Hermes-generated work from hermes-dev into the owner's workspace.

    Args:
        workspace_dir: Destination owner workspace directory.
        ssh_cfg: Path to ssh-config-dev.

    Returns:
        0 on clean export, 1 if any file was rejected for hidden chars or bad paths.
    """
    ssh, env = _ssh_cmd(ssh_cfg)
    remote = "cd /sandbox/work && tar -cf - " + " ".join(
        f"$(test -d {s} && echo {s})" for s in EXPORT_SUBDIRS
    ) + " 2>/dev/null || true"
    proc = subprocess.run([*ssh, remote], capture_output=True, env=env, check=True)
    if not proc.stdout:
        print("No files found in /sandbox/work/{inbox,projects,briefings,handoffs}.")
        return 0
    count, rejected = _safe_extract_export(proc.stdout, workspace_dir)
    print(f"Exported {count} file(s) to {workspace_dir}.")
    for item in rejected:
        print(f"BLOCKED: {item}", file=sys.stderr)
    return 1 if rejected else 0


# Creates a consistent SQLite + workspace tar.gz snapshot inside <workspace>/backups.
def backup_sandbox(workspace_dir: Path, ssh_cfg: Path = SSH_CFG) -> Path:
    """Snapshot Hermes databases, memories, cron, skills, and /sandbox/work to host backups.

    Args:
        workspace_dir: Owner workspace directory holding backups/.
        ssh_cfg: Path to ssh-config-dev.

    Returns:
        Path to the newly written 0600 tar.gz snapshot file.
    """
    ssh, env = _ssh_cmd(ssh_cfg)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bdir = workspace_dir / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    out_file = bdir / f"hermes-snapshot-{ts}.tar.gz"
    remote_script = (
        "set -eu; TD=$(mktemp -d /tmp/hbkp.XXXXXX); trap 'rm -rf \"$TD\"' EXIT; "
        "python3 -c 'import pathlib,sqlite3,sys; d=pathlib.Path(sys.argv[1]); "
        "[((s:=sqlite3.connect(p)), (t:=sqlite3.connect(d/p.name)), s.backup(t), t.close(), s.close()) "
        "for p in [pathlib.Path(\"/sandbox/hermes-data/state.db\"), pathlib.Path(\"/sandbox/hermes-data/projects.db\"), "
        "pathlib.Path(\"/sandbox/hermes-data/cron/executions.db\")] if p.is_file()]' \"$TD\"; "
        "cp -a /sandbox/work \"$TD/work\"; "
        "for p in memories cron skills; do test -d \"/sandbox/hermes-data/$p\" && cp -a \"/sandbox/hermes-data/$p\" \"$TD/$p\"; done; "
        "tar -czf - -C \"$TD\" ."
    )
    proc = subprocess.run([*ssh, remote_script], capture_output=True, env=env, check=True)
    out_file.write_bytes(proc.stdout)
    os.chmod(out_file, 0o600)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
    print(f"Backup saved: {out_file} ({out_file.stat().st_size} bytes)")
    return out_file


# Restores a previously created snapshot archive into hermes-dev.
def restore_sandbox(archive: Path, ssh_cfg: Path = SSH_CFG) -> int:
    """Restore a tar.gz backup snapshot into hermes-dev.

    Args:
        archive: Path to a hermes-snapshot-*.tar.gz archive created by backup_sandbox().
        ssh_cfg: Path to ssh-config-dev.

    Returns:
        0 on success, 1 if archive is missing.
    """
    if not archive.is_file():
        print(f"ERROR: backup archive not found: {archive}", file=sys.stderr)
        return 1
    ssh, env = _ssh_cmd(ssh_cfg)
    remote = (
        "set -eu; TD=$(mktemp -d /tmp/hrest.XXXXXX); trap 'rm -rf \"$TD\"' EXIT; "
        "tar -xzf - -C \"$TD\"; "
        "for f in state.db projects.db; do test -f \"$TD/$f\" && cp \"$TD/$f\" \"/sandbox/hermes-data/$f\"; done; "
        "test -f \"$TD/executions.db\" && mkdir -p /sandbox/hermes-data/cron && cp \"$TD/executions.db\" /sandbox/hermes-data/cron/executions.db; "
        "for d in memories cron skills; do test -d \"$TD/$d\" && cp -a \"$TD/$d\" /sandbox/hermes-data/; done; "
        "test -d \"$TD/work\" && cp -a \"$TD/work/.\" /sandbox/work/"
    )
    subprocess.run([*ssh, remote], input=archive.read_bytes(), env=env, check=True)
    print(f"Restored snapshot {archive.name} into hermes-dev.")
    return 0


# CLI entry point for owner-initiated workspace init, index sync, export, backup, and restore.
def main(argv: Optional[list[str]] = None) -> int:
    """Parse CLI arguments and run workspace sync, backup, or restore actions.

    Args:
        argv: Optional CLI argument list for testing.

    Returns:
        Exit code 0 on success, 1 on error.
    """
    parser = argparse.ArgumentParser(description="Owner-initiated Hermes workspace sync, backup, and restore.")
    parser.add_argument("--workspace", type=Path, default=None, help="Override configurable workspace directory")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ip = sub.add_parser("init", help="Create workspace layout, starter projects-index.json, and save config")
    ip.add_argument("--workspace", type=Path, default=None, dest="init_workspace", help="Configurable workspace directory")
    sub.add_parser("push-index", help="Sync projects-index.json and capture_idea.py into hermes-dev")
    sub.add_parser("export", help="Export /sandbox/work outputs to owner workspace with Unicode scan")
    sub.add_parser("backup", help="Create consistent SQLite + workspace snapshot in <workspace>/backups")
    rp = sub.add_parser("restore", help="Restore a snapshot archive into hermes-dev")
    rp.add_argument("archive", type=Path, help="Path to hermes-snapshot-*.tar.gz")
    args = parser.parse_args(argv)
    wdir = resolve_workspace_dir(getattr(args, "init_workspace", None) or args.workspace)
    if args.cmd == "init":
        init_workspace(wdir)
        print(f"Initialized workspace: {wdir} (saved in {CONFIG_FILE})")
        return 0
    if args.cmd == "push-index":
        return push_project_index(wdir)
    if args.cmd == "export":
        return export_workspace(wdir)
    if args.cmd == "backup":
        backup_sandbox(wdir)
        return 0
    return restore_sandbox(args.archive)


if __name__ == "__main__":
    sys.exit(main())
