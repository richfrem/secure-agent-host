"""Store and review local owner knowledge on the Mac host.

Purpose:
    Mac-only wrapper around shared scripts/knowledge_store.py. Enforces Personal and Research
    partition isolation under ~/DigitalBrain, captures owner-accepted records, imports verified
    Hermes idea exports into Research, and records owner reviews, links, aliases, decisions,
    and duplicate hiding.

Usage Examples:
    db = open_db(Path.home() / "DigitalBrain", "research")
    item_id = capture(db, "Try a five-minute audio briefing", "briefing")
    hits = knowledge_store.find(db, "audio")
    db.close()

Key Input Dependencies:
    - Shared module scripts/knowledge_store.py in the secure-agent-host project, above this file or named by SECURE_AGENT_HOST
    - A library root chosen by the owner, outside the repository and the export folder
    - Export bytes in Hermes ideas.jsonl form, with a local import receipt

Key Functions:
    project_scripts() - Find the project's shared scripts folder.
    _reexec_argv() - Return the validated process argument vector for venv re-execution.
    maybe_reexec_venv() - Re-exec into the local brain-venv Python when fastembed is absent.
    open_db() - Open Personal or Research partition of the owner library.
    vector_db_path() - Return the per-partition vectors.sqlite path under root.
    capture() - Save an accepted owner idea via knowledge_store.save_record().
    check_receipt() - Check that a receipt matches the exact export bytes.
    ingest() - Import one export into Research.
    review() - Record whether the owner accepts an idea.
    decide() - Append an owner decision.
    relate() - Record an owner link.
    alias() - Add a search phrase.
    _dedupe_rank() - Rank duplicate ideas for deterministic retention.
    dedupe() - Hide duplicate non-rejected ideas sharing origin and digest.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path


# APM installs copies of this skill at another depth, so this looks upwards. It never uses the current folder.
def project_scripts(here: Path = Path(__file__).resolve()) -> Path:
    """Find the project's shared scripts folder.

    Args:
        here: This file.

    Returns:
        The folder that holds knowledge_store.py.

    Raises:
        SystemExit: With code 3, when the project isn't there.
    """
    named = os.environ.get("SECURE_AGENT_HOST", "")
    places = [*here.parents, *([Path(named).expanduser().resolve()] if named else [])]
    found = next((p for p in places if (p / "architecture/baseline.json").is_file() and (p / "scripts/knowledge_store.py").is_file()), None)
    if not found:
        print("Nothing was done: this needs the secure-agent-host project. Set SECURE_AGENT_HOST to its folder.", file=sys.stderr)
        raise SystemExit(3)
    return found / "scripts"


REPO_SCRIPTS = project_scripts()
if str(REPO_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(REPO_SCRIPTS))

import knowledge_store  # noqa: E402
from knowledge_store import (  # noqa: E402, F401
    MAX_BYTES,
    MAX_LABEL,
    MAX_ROWS,
    MAX_TEXT,
    ROW_FIELDS,
    SCHEMA,
    fetch,
    find,
    import_idea_row,
    insert_idea,
    now,
    parse_idea_row,
    partition_of,
    private_file,
    private_folder,
    safe_text,
    show,
    unique_object,
)

PARTITIONS = ("personal", "research")
RECEIPT_FIELDS = {"origin", "run_id", "sha256", "complete"}
VENV_PYTHON = Path.home() / "Library" / "Application Support" / "secure-agent-host" / "brain-venv" / "bin" / "python"
DEFAULT_MODEL_DIR = Path.home() / "Library" / "Application Support" / "secure-agent-host" / "fastembed-models"
parse_row = parse_idea_row
store_row = import_idea_row


# Collect validated process arguments outside maybe_reexec_venv for venv re-execution.
def _reexec_argv() -> list[str]:
    """Return the validated process argument vector for venv re-execution.

    Returns:
        List of argument strings checked by safe_text().
    """
    return [safe_text(arg, MAX_BYTES, empty=True) for arg in sys.argv]


# Transparently re-exec into the local brain-venv interpreter when fastembed is missing.
def maybe_reexec_venv() -> None:
    """Re-exec the current process into VENV_PYTHON when fastembed is unavailable.

    Guards against loops via DIGITAL_BRAIN_REEXEC=1 and opt-out via DIGITAL_BRAIN_NO_REEXEC=1.
    """
    if (
        importlib.util.find_spec("fastembed") is None
        and os.environ.get("DIGITAL_BRAIN_NO_REEXEC") != "1"
        and os.environ.get("DIGITAL_BRAIN_REEXEC") != "1"
        and VENV_PYTHON.is_file()
        and Path(sys.prefix).resolve() != VENV_PYTHON.parents[1].resolve()
    ):
        os.environ["DIGITAL_BRAIN_REEXEC"] = "1"
        completed = subprocess.run([str(VENV_PYTHON), *_reexec_argv()], check=False)
        raise SystemExit(completed.returncode)


# The Mac-only entry point: refuses anything except 'personal' and 'research'.
def open_db(root: Path, partition: str) -> sqlite3.Connection:
    """Open one partition of the owner library.

    Args:
        root: The library folder.
        partition: Either "personal" or "research".

    Returns:
        A connection with sqlite3.Row rows. The caller closes it.
    """
    if not isinstance(root, Path) or partition not in PARTITIONS:
        raise ValueError("invalid library root or partition")
    private_folder(root)
    return knowledge_store.open_db_at(root / partition / "brain.sqlite", partition, read_only=False)


def vector_db_path(root: Path, partition: str) -> Path:
    """Return the per-partition vectors.sqlite path under root.

    Args:
        root: The library folder.
        partition: Either "personal" or "research".

    Returns:
        Path to root/<partition>/recall/vectors.sqlite.
    """
    if not isinstance(root, Path) or partition not in PARTITIONS:
        raise ValueError("invalid library root or partition")
    return root / partition / "recall" / "vectors.sqlite"


# Owner captures always record origin='owner' and status='accepted' through shared save_record().
def capture(db: sqlite3.Connection, text: str, project: str = "") -> str:
    """Save an idea typed by the owner.

    Args:
        db: The open database.
        text: The owner's words, kept unchanged.
        project: An optional project label.

    Returns:
        The new library ID.
    """
    return knowledge_store.save_record(
        db, text, origin="owner", source_id=uuid.uuid4().hex, status="accepted", project=project,
    )


# The receipt is local to the import, so it shows matching bytes and not who sent them.
def check_receipt(payload: bytes, receipt: dict, allow_host_origin: bool = False) -> None:
    """Check that a receipt matches the exact export bytes.

    Args:
        payload: The export bytes.
        receipt: The fields origin, run_id, sha256 and complete.
        allow_host_origin: Whether a non-manual host receipt origin is allowed.
    """
    if not isinstance(payload, bytes) or len(payload) > MAX_BYTES:
        raise ValueError("export must be bytes within the size limit")
    if not isinstance(receipt, dict) or set(receipt) != RECEIPT_FIELDS:
        raise ValueError("receipt has the wrong fields")
    if not isinstance(receipt["complete"], bool):
        raise ValueError("receipt origin or completion state is invalid")
    if allow_host_origin:
        if safe_text(receipt["origin"], MAX_LABEL, single=True) == "manual":
            raise ValueError("receipt origin or completion state is invalid")
    elif receipt["origin"] != "manual":
        raise ValueError("receipt origin or completion state is invalid")
    safe_text(receipt["run_id"], MAX_LABEL, single=True)
    if receipt["sha256"] != hashlib.sha256(payload).hexdigest():
        raise ValueError("receipt digest does not match the export")


# Ideas, held conflicts and the receipt outcome commit together or not at all.
def ingest(db: sqlite3.Connection, payload: bytes, receipt: dict, allow_host_origin: bool = False) -> dict:
    """Import one export into Research.

    Args:
        db: An open Research database.
        payload: The export bytes in JSONL form.
        receipt: The synthetic or host receipt for those bytes.
        allow_host_origin: Whether a non-manual host receipt origin is allowed.

    Returns:
        Counts of imported, unchanged, conflicted and refused rows, and whether coverage is complete.
    """
    if knowledge_store.partition_of(db) != "research":
        raise ValueError("imports are allowed only into Research")
    check_receipt(payload, receipt, allow_host_origin=allow_host_origin)
    lines = payload.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    if not lines or len(lines) > MAX_ROWS:
        raise ValueError("invalid export row count")
    result = {"imported": 0, "unchanged": 0, "conflicted": 0, "refused": 0}
    with db:
        db.execute("BEGIN IMMEDIATE")
        for line in lines:
            try:
                row = knowledge_store.parse_idea_row(line)
            except (ValueError, RecursionError):
                result["refused"] += 1
                continue
            result[knowledge_store.import_idea_row(db, row, receipt["run_id"], receipt["origin"])] += 1
        result["complete"] = receipt["complete"] and not (result["refused"] or result["conflicted"])
        db.execute("INSERT INTO receipts (run_id, sha256, outcome, received_at) VALUES (?, ?, ?, ?)",
                   (receipt["run_id"], receipt["sha256"], json.dumps(result), now()))
    return result


# The current status changes, and every review is also kept.
def review(db: sqlite3.Connection, item_id: str, accept: bool) -> None:
    """Record whether the owner accepts an idea.

    Args:
        db: The open database.
        item_id: The library ID.
        accept: True to accept, False to reject.
    """
    if not isinstance(accept, bool):
        raise ValueError("accept must be True or False")
    fetch(db, item_id)
    with db:
        db.execute("UPDATE ideas SET status = ? WHERE id = ?", ("accepted" if accept else "rejected", item_id))
        db.execute("INSERT INTO reviews (idea_id, accepted, reviewed_at) VALUES (?, ?, ?)", (item_id, accept, now()))


# Decisions are only appended, and each one points to the decision it replaces.
def decide(db: sqlite3.Connection, item_id: str, text: str) -> None:
    """Append an owner decision.

    Args:
        db: The open database.
        item_id: The library ID.
        text: The owner's decision and reason.
    """
    safe_text(text, MAX_TEXT)
    fetch(db, item_id)
    with db:
        db.execute("BEGIN IMMEDIATE")
        last = db.execute("SELECT MAX(seq) FROM decisions WHERE idea_id = ?", (item_id,)).fetchone()[0]
        db.execute("INSERT INTO decisions (idea_id, text, decided_at, supersedes) VALUES (?, ?, ?, ?)",
                   (item_id, text, now(), last))


# Only the owner command can create a relationship within one database.
def relate(db: sqlite3.Connection, source: str, relation: str, target: str) -> None:
    """Link two stored records.

    Args:
        db: Open partition.
        source: Local source ID.
        relation: Relationship label.
        target: Local target ID.
    """
    if source == target or relation not in ("supports", "contradicts", "supersedes", "related"):
        raise ValueError("invalid link")
    fetch(db, source)
    fetch(db, target)
    with db:
        db.execute("INSERT OR IGNORE INTO links VALUES (?,?,?)", (source, relation, target))


def alias(db: sqlite3.Connection, item_id: str, phrase: str) -> None:
    """Give an item another search phrase.

    Args:
        db: Open partition.
        item_id: Local record ID.
        phrase: Owner wording.
    """
    fetch(db, item_id)
    with db:
        db.execute("INSERT OR IGNORE INTO aliases VALUES (?,?)", (item_id, safe_text(phrase, MAX_LABEL, True)))


# Rank duplicate ideas so accepted, annotated and earliest records win deterministically.
def _dedupe_rank(db: sqlite3.Connection, row: sqlite3.Row) -> tuple[int, int, str, str]:
    """Compute a sort key where the smallest tuple is the record to keep.

    Args:
        db: The open database.
        row: A candidate row from ideas.

    Returns:
        Tuple (status_rank, annotation_rank, imported_at, id).
    """
    item_id = row["id"]
    status_rank = 0 if row["status"] == "accepted" else 1
    has_meta = (
        db.execute("SELECT 1 FROM decisions WHERE idea_id = ? LIMIT 1", (item_id,)).fetchone() is not None
        or db.execute("SELECT 1 FROM links WHERE source = ? OR target = ? LIMIT 1", (item_id, item_id)).fetchone() is not None
        or db.execute("SELECT 1 FROM aliases WHERE idea_id = ? LIMIT 1", (item_id,)).fetchone() is not None
    )
    return (status_rank, 0 if has_meta else 1, row["imported_at"], item_id)


# Duplicates are hidden via review(..., False) so the audit trail and originals remain intact.
def dedupe(db: sqlite3.Connection) -> dict:
    """Hide duplicate non-rejected ideas that share the same origin and digest.

    Args:
        db: The open database.

    Returns:
        Summary with group count, hidden count, kept_ids and hidden_ids.
    """
    groups = db.execute(
        "SELECT origin, sha256 FROM ideas WHERE status != 'rejected' "
        "GROUP BY origin, sha256 HAVING COUNT(*) > 1 ORDER BY origin, sha256"
    ).fetchall()
    kept_ids, hidden_ids = [], []
    for group in groups:
        rows = db.execute(
            "SELECT * FROM ideas WHERE origin = ? AND sha256 = ? AND status != 'rejected'",
            (group["origin"], group["sha256"]),
        ).fetchall()
        ordered = sorted(rows, key=lambda row: _dedupe_rank(db, row))
        kept_ids.append(ordered[0]["id"])
        for dup in ordered[1:]:
            review(db, dup["id"], False)
            hidden_ids.append(dup["id"])
    return {"groups": len(groups), "hidden": len(hidden_ids), "kept_ids": kept_ids, "hidden_ids": hidden_ids}
