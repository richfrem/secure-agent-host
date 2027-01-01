"""Manage automatic macOS launchd ingestion for Research Digital Brain.

Purpose:
    Watch the host export receipt and automatically ingest staged Research
    ideas and reports into ~/DigitalBrain/research/brain.sqlite, then refresh
    research/view.html. Never touches Personal.

Usage Examples:
    python3 scripts/knowledge_schedule.py install
    python3 scripts/knowledge_schedule.py status
    python3 scripts/knowledge_schedule.py run
    python3 scripts/knowledge_schedule.py uninstall

Key Input Dependencies:
    Python standard library (fcntl, plistlib, sqlite3, subprocess), brain.py,
    intake.py, knowledge.py, knowledge_store.py, and knowledge_vectors.py.

Key Functions:
    plist_data() - Build the launchd LaunchAgent plist dictionary.
    _write_status() - Atomically write a safe status summary JSON file.
    _append_log() - Append a one-line status entry to ingest.log.
    _summarize_counts() - Extract integer counts and total imports from receipt summary.
    run_ingest() - Lock Research, ingest latest receipt, and refresh view.html.
    install() - Write and bootstrap the user LaunchAgent plist.
    uninstall() - Boot out and remove the LaunchAgent plist, keeping data.
    status() - Report launchd state and last ingest summary.
    main() - Parse CLI arguments and dispatch the schedule command.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import plistlib
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import brain
import intake
import knowledge
import knowledge_store
import knowledge_vectors

LABEL = "local.secure-agent-host.digital-brain-ingest"
DEFAULT_RECEIPT = Path.home() / "Library" / "Application Support" / "secure-agent-host" / "latest-receipt.json"
AGENTS = Path.home() / "Library" / "LaunchAgents"


# Build the launchd LaunchAgent definition watching latest-receipt.json.
def plist_data(script_path: Path, receipt_path: Path) -> dict:
    """Build a launchd LaunchAgent plist dictionary.

    Args:
        script_path: Absolute path to knowledge_schedule.py.
        receipt_path: Host export receipt path to watch.

    Returns:
        Dictionary suitable for plistlib.dumps().
    """
    python_exe = str(brain.VENV_PYTHON) if brain.VENV_PYTHON.is_file() else sys.executable
    return {
        "Label": LABEL,
        "ProgramArguments": [python_exe, str(script_path), "run", "--receipt", str(receipt_path)],
        "WatchPaths": [str(receipt_path)],
        "StartInterval": 900,
        "ProcessType": "Background",
        "Umask": 0o077,
        "RunAtLoad": True,
    }


# Replace ingest-status.json atomically with owner-only permissions and zero private text.
def _write_status(research_dir: Path, payload: dict) -> None:
    """Atomically write a safe status summary JSON file.

    Args:
        research_dir: Private Research directory.
        payload: Safe status dictionary without private record text.
    """
    tmp_path = research_dir / f"ingest-status.json.tmp.{os.getpid()}"
    target = research_dir / "ingest-status.json"
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    with os.fdopen(os.open(tmp_path, flags, 0o600), "w", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2)
        stream.write("\n")
    os.replace(tmp_path, target)


# Keep a compact, single-line audit trail of ingest runs without record text.
def _append_log(research_dir: Path, line: str) -> None:
    """Append a one-line status entry to ingest.log.

    Args:
        research_dir: Private Research directory.
        line: Single-line summary message.
    """
    log_path = research_dir / "ingest.log"
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
    with os.fdopen(os.open(log_path, flags, 0o600), "a", encoding="utf-8") as stream:
        stream.write(line.replace("\n", " ") + "\n")


# Summarize integer counts from intake.load_receipt() without keeping filenames or text.
def _summarize_counts(summary: dict) -> tuple[dict, int]:
    """Extract integer counts and total imports from receipt summary.

    Args:
        summary: Result dictionary from intake.load_receipt().

    Returns:
        (counts_dict, total_imported_count).
    """
    ideas = summary.get("ideas") or {}
    reports = summary.get("reports") or {}
    ideas_imported = int(ideas.get("imported", 0))
    reports_imported = sum(int(item.get("imported", 0)) for item in reports.values())
    counts = {
        "ideas_imported": ideas_imported,
        "ideas_unchanged": int(ideas.get("unchanged", 0)),
        "ideas_conflicted": int(ideas.get("conflicted", 0)),
        "ideas_refused": int(ideas.get("refused", 0)),
        "reports_imported": reports_imported,
        "reports_unchanged": sum(int(item.get("unchanged", 0)) for item in reports.values()),
        "mismatches": len(summary.get("mismatches") or []),
        "skipped_conflicts": len(summary.get("skipped_conflicts") or []),
        "skipped_refused": len(summary.get("skipped_refused") or []),
    }
    return counts, ideas_imported + reports_imported


# Serialize concurrent watch/timer triggers and never touch Personal.
def run_ingest(root: Path, receipt_path: Path) -> int:
    """Lock Research, ingest latest receipt, and refresh view.html.

    Args:
        root: DigitalBrain root directory.
        receipt_path: Host export receipt JSON path.

    Returns:
        0 on clean ingest or waiting, 1 on coverage warning, 2 on error.
    """
    brain.private_folder(root)
    research_dir = root / "research"
    brain.private_folder(research_dir)
    lock_path = research_dir / "ingest.lock"
    lock_flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
    with os.fdopen(os.open(lock_path, lock_flags, 0o600), "r+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        if not receipt_path.exists():
            now = brain.now()
            _write_status(research_dir, {"status": "waiting", "updated_at": now, "run_id": None,
                                         "complete": False, "coverage_warning": False, "counts": {}})
            _append_log(research_dir, f"{now} status=waiting")
            return 0
        try:
            with closing(brain.open_db(root, "research")) as db:
                summary = intake.load_receipt(db, receipt_path)
                counts, imported = _summarize_counts(summary)
                vdb_path = brain.vector_db_path(root, knowledge_store.partition_of(db))
                emb = knowledge_vectors.sync_vectors_status(db, vdb_path, model_dir=brain.DEFAULT_MODEL_DIR)
                counts["vectors_embedded"] = emb["embedded"]
                counts["missing_embeddings"] = emb["missing"]
                view = research_dir / "view.html"
                if imported > 0 or not view.exists():
                    view.unlink(missing_ok=True)
                    knowledge.page(db, root)
            clean = bool(summary["complete"]) and not bool(summary["coverage_warning"])
            state = "ok" if clean else "warning"
            now = brain.now()
            status_payload = {
                "status": state, "updated_at": now, "run_id": summary["run_id"],
                "complete": summary["complete"], "coverage_warning": summary["coverage_warning"],
                "embedding_state": emb["state"], "counts": counts,
            }
            if "error" in emb:
                status_payload["embedding_error"] = emb["error"]
            _write_status(research_dir, status_payload)
            _append_log(research_dir, f"{now} status={state} run_id={summary['run_id']} imported={imported} "
                                      f"embedding_state={emb['state']} missing_embeddings={emb['missing']}")
            return 0 if clean else 1
        except (OSError, ValueError, sqlite3.Error) as exc:
            now = brain.now()
            _write_status(research_dir, {"status": "error", "updated_at": now, "run_id": None,
                                         "complete": False, "coverage_warning": True, "counts": {},
                                         "error": type(exc).__name__})
            _append_log(research_dir, f"{now} status=error type={type(exc).__name__}")
            return 2


# Install the per-user LaunchAgent plist without root privileges.
def install(receipt_path: Path) -> int:
    """Write and bootstrap the user LaunchAgent plist.

    Args:
        receipt_path: Host export receipt path to watch.

    Returns:
        0 on success, 1 on refusal or launchctl failure.
    """
    if os.geteuid() == 0:
        print("Refusing sudo: install the LaunchAgent as the owner user.", file=sys.stderr)
        return 1
    AGENTS.mkdir(parents=True, exist_ok=True)
    plist_path = AGENTS / f"{LABEL}.plist"
    raw = plistlib.dumps(plist_data(Path(__file__).resolve(), receipt_path))
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    with os.fdopen(os.open(plist_path, flags, 0o600), "wb") as stream:
        stream.write(raw)
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True, text=True, check=False)
    boot = subprocess.run(["launchctl", "bootstrap", domain, str(plist_path)], capture_output=True, text=True, check=False)
    if boot.returncode != 0:
        print(f"Failed to load LaunchAgent: {boot.stderr.strip()}", file=sys.stderr)
        return 1
    print(f"Installed and loaded {LABEL} watching {receipt_path}")
    return 0


# Unload and remove the LaunchAgent plist while preserving Research data.
def uninstall() -> int:
    """Boot out and remove the LaunchAgent plist, keeping data.

    Returns:
        0 on completion.
    """
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True, text=True, check=False)
    (AGENTS / f"{LABEL}.plist").unlink(missing_ok=True)
    print(f"Uninstalled {LABEL}; Research data kept.")
    return 0


# Combine launchd registration state with the latest ingest-status.json summary.
def status(root: Path) -> int:
    """Report launchd state and last ingest summary.

    Args:
        root: DigitalBrain root directory.

    Returns:
        0 on completion.
    """
    domain = f"gui/{os.getuid()}"
    probe = subprocess.run(["launchctl", "print", f"{domain}/{LABEL}"], capture_output=True, text=True, check=False)
    active = probe.returncode == 0
    status_file = root / "research" / "ingest-status.json"
    summary: dict = {}
    if status_file.exists():
        summary = json.loads(status_file.read_text(encoding="utf-8"))
    report = {
        "label": LABEL,
        "active": active,
        "last_status": summary.get("status", "never"),
        "run_id": summary.get("run_id"),
        "updated_at": summary.get("updated_at"),
        "coverage_warning": summary.get("coverage_warning"),
        "embedding_state": summary.get("embedding_state"),
        "counts": summary.get("counts", {}),
    }
    if summary.get("embedding_error"):
        report["embedding_error"] = summary["embedding_error"]
    print(json.dumps(report, indent=2))
    return 0


# Dispatch schedule management or one ingest run from the terminal.
def main() -> int:
    """Parse CLI arguments and dispatch the schedule command.

    Returns:
        Process exit code.
    """
    brain.maybe_reexec_venv()
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Auto-ingest Research exports via macOS launchd.")
    parser.add_argument("command", choices=("install", "uninstall", "status", "run"))
    parser.add_argument("--receipt", type=Path, default=DEFAULT_RECEIPT, help="Host receipt JSON path")
    parser.add_argument("--root", type=Path, default=Path.home() / "DigitalBrain", help="DigitalBrain root")
    args = parser.parse_args()
    receipt = args.receipt.expanduser()
    root = args.root.expanduser()
    if args.command == "install":
        return install(receipt)
    if args.command == "uninstall":
        return uninstall()
    if args.command == "status":
        return status(root)
    return run_ingest(root, receipt)


if __name__ == "__main__":
    sys.exit(main())
