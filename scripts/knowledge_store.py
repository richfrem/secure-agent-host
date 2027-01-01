#!/usr/bin/env python3
"""Shared SQLite knowledge store primitives for Digital Brain and Hermes.

Purpose:
    Provides validated, bounded SQLite storage for partitioned local knowledge stores
    ('personal', 'research', 'sandbox') with explicit origin, source_id, and status
    provenance rules. Contains no Mac-specific paths, no ~/DigitalBrain assumptions,
    and no model or network dependencies.

Usage Examples:
    db = open_db_at(Path("/tmp/test/research/brain.sqlite"), "research")
    item_id = save_record(db, "Briefing idea", origin="owner", source_id="abc", status="accepted")
    hits = find(db, "Briefing")
    db.close()

Key Input Dependencies:
    - Python standard library only (datetime, hashlib, json, os, pathlib, re, sqlite3, stat, unicodedata, uuid)
    - Explicit db_path and partition passed by the caller

Key Functions:
    safe_text() - Check that a value is bounded, printable text.
    private_folder() - Create or verify an owner-only folder.
    private_file() - Create or verify an owner-only database file.
    prepare() - Create the tables or confirm the partition identity.
    open_db_at() - Open one partition database at an explicit path.
    partition_of() - Read which partition a database belongs to.
    now() - Give the current time with its offset.
    unique_object() - Build a JSON object and reject repeated keys.
    _canonical_idea_record() - Serialize canonical idea JSON shared by direct saves and imports.
    _resolve_idea_time() - Validate and resolve source_time for sandbox or non-sandbox ideas.
    _validate_write_rules() - Enforce partition, origin, status, and source_id provenance rules.
    _lookup_existing() - Look up an existing row by (origin, source_id).
    _hold_conflict() - Record a conflicting payload in held without overwriting the original.
    _idea_matches() - Check whether a candidate idea matches an existing row identically.
    _run_in_tx() - Execute a callable inside a transaction unless one is already open.
    parse_idea_row() - Parse and validate one exported idea row.
    import_idea_row() - Import one validated idea, or hold it if it conflicts.
    parse_report_text() - Decode and validate one Markdown research report.
    report_source_id() - Compute the deterministic source_id for one research report.
    save_idea_record() - Validate and save or deduplicate/conflict-check one idea record.
    save_report_record() - Validate and save or deduplicate/conflict-check one report record.
    import_report() - Validate and import one Markdown research report idempotently.
    insert_idea() - Insert one idea.
    _check_save_text() - Enforce 2 MiB report limit and 100,000-char idea limit.
    save_record_with_outcome() - Validate and save one record, returning (item_id, outcome).
    save_record() - Validate and save one record with explicit provenance and status.
    find() - Search ideas by literal text.
    fetch() - Read one idea by its library ID.
    show() - Show one idea with its history.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TypeVar

SHARED_PARTITIONS = ("personal", "research", "sandbox")
ROW_FIELDS = {"id", "time", "project", "possible_projects", "sha256", "text"}
MAX_BYTES, MAX_ROWS, MAX_TEXT, MAX_LABEL = 2 * 1024 * 1024, 5000, 100_000, 128
BIDI_CONTROLS = set("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
SANDBOX_SOURCE_RE = re.compile(r"[0-9a-f]{12}")
_T = TypeVar("_T")
SCHEMA = (
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE ideas (id TEXT PRIMARY KEY, origin TEXT NOT NULL, source_id TEXT NOT NULL,"
    " text TEXT NOT NULL, project TEXT NOT NULL, status TEXT NOT NULL, source_time TEXT NOT NULL,"
    " imported_at TEXT NOT NULL, sha256 TEXT NOT NULL, record TEXT NOT NULL, UNIQUE (origin, source_id))",
    "CREATE TABLE held (origin TEXT NOT NULL, source_id TEXT NOT NULL, record TEXT NOT NULL,"
    " run_id TEXT NOT NULL, held_at TEXT NOT NULL, UNIQUE (origin, source_id, record))",
    "CREATE TABLE receipts (seq INTEGER PRIMARY KEY, run_id TEXT NOT NULL, sha256 TEXT NOT NULL,"
    " outcome TEXT NOT NULL, received_at TEXT NOT NULL)",
    "CREATE TABLE links (source TEXT, relation TEXT, target TEXT, PRIMARY KEY(source,relation,target))",
    "CREATE TABLE aliases (idea_id TEXT, alias TEXT, PRIMARY KEY(idea_id,alias))",
    "CREATE TABLE reviews (seq INTEGER PRIMARY KEY, idea_id TEXT NOT NULL, accepted INTEGER NOT NULL,"
    " reviewed_at TEXT NOT NULL)",
    "CREATE TABLE decisions (seq INTEGER PRIMARY KEY, idea_id TEXT NOT NULL, text TEXT NOT NULL,"
    " decided_at TEXT NOT NULL, supersedes INTEGER)",
)


# One gate for all stored text: control characters could rewrite what the owner sees in a terminal.
def safe_text(value: object, limit: int, single: bool = False, empty: bool = False) -> str:
    """Check that a value is bounded, printable text.

    Args:
        value: The value to check.
        limit: The most characters allowed.
        single: Whether line breaks and tabs are refused.
        empty: Whether blank text is allowed.

    Returns:
        The unchanged text.
    """
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise ValueError("text is missing, blank or too long")
    allowed = "" if single else "\n\t"
    for char in value:
        if char in BIDI_CONTROLS or (char not in allowed and unicodedata.category(char) in ("Cc", "Cs")):
            raise ValueError("text has unsafe characters")
    return value


# Links are refused so that the library cannot be redirected elsewhere.
def private_folder(path: Path) -> None:
    """Create or verify an owner-only folder.

    Args:
        path: The folder.
    """
    if path.is_symlink():
        raise ValueError("library folders must not be symlinks")
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    except (FileExistsError, NotADirectoryError) as error:
        raise ValueError("library path is not a folder") from error
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("expected a private directory")


# An existing database is never opened here, because closing it would drop SQLite's process locks.
def private_file(path: Path) -> None:
    """Create or verify an owner-only database file.

    Args:
        path: The database file.
    """
    if any(Path(f"{path}{suffix}").is_symlink() for suffix in ("-journal", "-wal", "-shm")):
        raise ValueError("database side files must not be symlinks")
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        pass
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("database must be a regular file with no links")
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("expected a private database")


# The stored identity stops a swapped or copied database from being used as the other partition.
def prepare(db: sqlite3.Connection, partition: str) -> None:
    """Create the tables or confirm the partition identity.

    Args:
        db: The open database.
        partition: The partition the caller asked for.
    """
    with db:
        db.execute("BEGIN IMMEDIATE")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not tables:
            for statement in SCHEMA:
                db.execute(statement)
            db.execute("INSERT INTO meta VALUES ('partition', ?)", (partition,))
        elif "meta" not in tables or partition_of(db) != partition:
            raise ValueError("database does not belong to this partition")


# Open an explicit partition database path, honoring strict read-only guarantees without touching disk.
def open_db_at(db_path: Path, partition: str, read_only: bool = False) -> sqlite3.Connection:
    """Open one partition database at an explicit path.

    Args:
        db_path: Path to the SQLite database file.
        partition: One of 'personal', 'research', or 'sandbox'.
        read_only: When True, open via ?mode=ro without creating or modifying files.

    Returns:
        A connection with sqlite3.Row rows. The caller closes it.
    """
    if not isinstance(db_path, Path) or partition not in SHARED_PARTITIONS:
        raise ValueError("invalid database path or partition")
    if read_only:
        if db_path.parent.is_symlink() or db_path.is_symlink():
            raise ValueError("library paths must not be symlinks")
        if not db_path.is_file():
            raise FileNotFoundError(f"database not found: {db_path}")
        db = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    else:
        private_folder(db_path.parent)
        private_file(db_path)
        db = sqlite3.connect(db_path)
    try:
        db.row_factory = sqlite3.Row
        if read_only:
            if partition_of(db) != partition:
                raise ValueError("database does not belong to this partition")
        else:
            db.execute("PRAGMA fullfsync = 1")
            prepare(db, partition)
    except sqlite3.DatabaseError as error:
        db.close()
        raise ValueError("cannot open the library database") from error
    except ValueError:
        db.close()
        raise
    return db


# Read from the database itself, not from its path.
def partition_of(db: sqlite3.Connection) -> str:
    """Read which partition a database belongs to.

    Args:
        db: The open database.

    Returns:
        The partition name.
    """
    row = db.execute("SELECT value FROM meta WHERE key = 'partition'").fetchone()
    if row is None:
        raise ValueError("database has no partition identity")
    return row[0]


# All library times use UTC.
def now() -> str:
    """Give the current time with its offset.

    Returns:
        An ISO 8601 time in UTC.
    """
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# A repeated key could make two readers see different records.
def unique_object(pairs: list[tuple[str, object]]) -> dict:
    """Build a JSON object and reject repeated keys.

    Args:
        pairs: The keys and values in file order.

    Returns:
        The object.
    """
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("repeated key")
    return found


# Build canonical idea metadata JSON shared across direct saves, imports, and conflict checks.
def _canonical_idea_record(
    source_id: str,
    source_time: str,
    project: str,
    possible_projects: list[str],
    sha256: str,
) -> str:
    """Build canonical sorted JSON for an idea record.

    Args:
        source_id: Source identifier (e.g. 12-char hex ID).
        source_time: ISO 8601 source timestamp.
        project: Primary project label or empty string.
        possible_projects: Candidate project labels.
        sha256: Hex SHA-256 digest of text.

    Returns:
        Canonical sorted-keys ASCII JSON string.
    """
    payload = {
        "id": source_id,
        "possible_projects": list(possible_projects),
        "project": project,
        "sha256": sha256,
        "time": source_time,
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=True)


# Sandbox ideas require an explicit timezone-aware timestamp so plain-text exports match SQLite.
def _resolve_idea_time(origin: str, source_time: str | None) -> tuple[str, bool]:
    """Validate and resolve the effective source_time and explicit flag for an idea.

    Args:
        origin: Record origin label.
        source_time: Caller-supplied ISO 8601 timestamp or None.

    Returns:
        Tuple of (effective_time, explicit_time).
    """
    if origin == "sandbox":
        if not source_time:
            raise ValueError("sandbox ideas require an explicit source_time")
        clean_time = safe_text(source_time, 64, single=True)
        if datetime.fromisoformat(clean_time).utcoffset() is None:
            raise ValueError("sandbox source_time must be timezone-aware ISO 8601")
        return clean_time, True
    if source_time is None:
        return now(), False
    return safe_text(source_time, MAX_LABEL, single=True), True


# Single centralized guard enforcing partition, origin, status, and sandbox source_id rules.
def _validate_write_rules(db: sqlite3.Connection, origin: str, status: str, source_id: str) -> None:
    """Enforce partition, origin, status, and source_id provenance invariants.

    Args:
        db: Open partition database connection.
        origin: Record origin label.
        status: Record status ('draft' or 'accepted').
        source_id: Record source identifier.
    """
    safe_text(origin, MAX_LABEL, single=True)
    safe_text(source_id, MAX_LABEL, single=True)
    if status not in ("draft", "accepted"):
        raise ValueError("status must be 'draft' or 'accepted'")
    if origin == "sandbox":
        if status != "draft":
            raise ValueError("sandbox records must have status 'draft'")
        if not SANDBOX_SOURCE_RE.fullmatch(source_id):
            raise ValueError("sandbox source_id must be a 12-char hex ID")
    partition = partition_of(db)
    if partition == "sandbox":
        if origin not in ("sandbox", "report"):
            raise ValueError("sandbox partition accepts only 'sandbox' or 'report' origins")
        if status != "draft":
            raise ValueError("sandbox partition accepts only 'draft' status")
    elif partition == "personal":
        if origin != "owner":
            raise ValueError("personal partition accepts only 'owner' origin")
    elif partition != "research":
        raise ValueError("invalid partition")


def _lookup_existing(db: sqlite3.Connection, origin: str, source_id: str) -> sqlite3.Row | None:
    """Look up an existing record by (origin, source_id).

    Args:
        db: Open partition database connection.
        origin: Record origin label.
        source_id: Record source identifier.

    Returns:
        Existing sqlite3.Row or None.
    """
    return db.execute(
        "SELECT id, sha256, record, text, project, source_time FROM ideas WHERE origin = ? AND source_id = ?",
        (origin, source_id),
    ).fetchone()


# Hold conflicting payloads under (origin, source_id) without overwriting the original record.
def _hold_conflict(db: sqlite3.Connection, origin: str, source_id: str, payload: str, run_id: str) -> str:
    """Record a conflicting payload in the held table and return 'conflicted'.

    Args:
        db: Open partition database connection inside a transaction.
        origin: Record origin label.
        source_id: Record source identifier.
        payload: Canonical JSON string of the conflicting payload.
        run_id: Run identifier (e.g. export run_id or 'direct').

    Returns:
        The string 'conflicted'.
    """
    db.execute(
        "INSERT OR IGNORE INTO held VALUES (?, ?, ?, ?, ?)",
        (origin, source_id, payload, run_id, now()),
    )
    return "conflicted"


# Compare candidate idea metadata against an existing row, tolerating default timestamps on retries.
def _idea_matches(
    old: sqlite3.Row,
    digest: str,
    record: str,
    text: str,
    project: str,
    possible_projects: list[str],
    effective_time: str,
    explicit_time: bool,
) -> bool:
    """Check whether a candidate idea has identical content and metadata to an existing row.

    Args:
        old: Existing sqlite3.Row from ideas.
        digest: Hex SHA-256 digest of the candidate text.
        record: Canonical JSON string of the candidate idea.
        text: Candidate idea text.
        project: Candidate project label.
        possible_projects: Candidate project label list.
        effective_time: Candidate effective source_time.
        explicit_time: Whether source_time was explicitly provided by the caller.

    Returns:
        True when content and relevant metadata match identically.
    """
    if old["sha256"] != digest or old["text"] != text:
        return False
    if old["record"] == record:
        return True
    old_meta = json.loads(old["record"]) if old["record"] else {}
    same_fields = (
        old_meta.get("project", old["project"]) == project
        and old_meta.get("possible_projects", []) == possible_projects
        and old_meta.get("sha256", old["sha256"]) == digest
    )
    return same_fields and (not explicit_time or old_meta.get("time", old["source_time"]) == effective_time)


def _run_in_tx(db: sqlite3.Connection, action: Callable[[], _T]) -> _T:
    """Run action inside an immediate transaction unless one is already open.

    Args:
        db: Open sqlite3.Connection.
        action: Zero-argument callable to execute atomically.

    Returns:
        Return value of action().
    """
    if db.in_transaction:
        return action()
    with db:
        db.execute("BEGIN IMMEDIATE")
        return action()


# Every field is checked before any of it reaches the database.
def parse_idea_row(line: bytes) -> dict:
    """Parse and validate one exported idea row.

    Args:
        line: One JSONL line of an idea export.

    Returns:
        The validated record dictionary.
    """
    row = json.loads(line.decode("utf-8"), object_pairs_hook=unique_object)
    if not isinstance(row, dict) or set(row) != ROW_FIELDS:
        raise ValueError("record has the wrong fields")
    if not isinstance(row["id"], str) or not re.fullmatch(r"[0-9a-f]{12}", row["id"]):
        raise ValueError("invalid source ID")
    if datetime.fromisoformat(safe_text(row["time"], 64, single=True)).utcoffset() is None:
        raise ValueError("invalid source time")
    projects = row["possible_projects"]
    if not isinstance(projects, list) or len(projects) > MAX_LABEL:
        raise ValueError("invalid possible projects")
    for label in projects:
        safe_text(label, MAX_LABEL, single=True)
    safe_text(row["project"], MAX_LABEL, single=True, empty=True)
    if row["sha256"] != hashlib.sha256(safe_text(row["text"], MAX_TEXT).encode()).hexdigest():
        raise ValueError("text digest does not match")
    return row


# Unified idea save path used by both direct saves and JSONL imports.
def save_idea_record(
    db: sqlite3.Connection,
    text: str,
    origin: str,
    source_id: str,
    status: str,
    project: str = "",
    source_time: str | None = None,
    possible_projects: list[str] | None = None,
    run_id: str = "direct",
    dedupe_text: bool = False,
) -> tuple[str, str]:
    """Validate and save one idea record idempotently, holding conflicts.

    Args:
        db: Open database connection.
        text: Idea text within MAX_TEXT.
        origin: Explicit origin label.
        source_id: Explicit source identifier.
        status: Either 'draft' or 'accepted'.
        project: Optional primary project label.
        source_time: Optional ISO 8601 source timestamp; defaults to now().
        possible_projects: Optional list of candidate project labels.
        run_id: Run identifier recorded on conflicts.
        dedupe_text: When True, suppress same-origin duplicate text under new source_ids.

    Returns:
        Tuple of (item_id, outcome) where outcome is 'imported', 'unchanged', or 'conflicted'.
    """
    safe_text(text, MAX_TEXT)
    safe_text(project, MAX_LABEL, single=True, empty=True)
    _validate_write_rules(db, origin, status, source_id)
    candidates = list(possible_projects or [])
    for label in candidates:
        safe_text(label, MAX_LABEL, single=True)
    effective_time, explicit_time = _resolve_idea_time(origin, source_time)
    digest = hashlib.sha256(text.encode()).hexdigest()
    record = _canonical_idea_record(source_id, effective_time, project, candidates, digest)

    # Insert, skip unchanged, or hold conflicting idea atomically inside a transaction.
    def _apply() -> tuple[str, str]:
        """Insert, skip unchanged, or hold conflicting idea inside a transaction."""
        old = _lookup_existing(db, origin, source_id)
        if old is not None:
            if _idea_matches(old, digest, record, text, project, candidates, effective_time, explicit_time):
                return old["id"], "unchanged"
            return old["id"], _hold_conflict(db, origin, source_id, record, run_id)
        if dedupe_text:
            dup = db.execute(
                "SELECT id FROM ideas WHERE origin = ? AND sha256 = ? AND status != 'rejected' LIMIT 1",
                (origin, digest),
            ).fetchone()
            if dup is not None:
                return dup["id"], "unchanged"
        item_id = uuid.uuid4().hex
        insert_idea(db, {
            "id": item_id, "origin": origin, "source_id": source_id, "text": text,
            "project": project, "status": status, "source_time": effective_time,
            "imported_at": now(), "sha256": digest, "record": record,
        })
        return item_id, "imported"

    return _run_in_tx(db, _apply)


# A changed record under a known ID is held, so owner history is never overwritten.
def import_idea_row(db: sqlite3.Connection, row: dict, run_id: str, origin: str = "manual") -> str:
    """Import one validated idea, or hold it if it conflicts.

    Args:
        db: The open database, inside or outside a caller's transaction.
        row: The validated record from parse_idea_row().
        run_id: The export run identifier.
        origin: The receipt or source origin label.

    Returns:
        "imported", "unchanged", or "conflicted".
    """
    _validate_write_rules(db, origin, "draft", row["id"])
    partition = partition_of(db)
    if partition == "personal":
        raise ValueError("personal partition does not accept imports")
    _, outcome = save_idea_record(
        db,
        row["text"],
        origin=origin,
        source_id=row["id"],
        status="draft",
        project=row["project"],
        source_time=row["time"],
        possible_projects=row["possible_projects"],
        run_id=run_id,
        dedupe_text=(partition != "sandbox"),
    )
    return outcome


# Reports must begin with a single '# Research: ' heading and stay within MAX_BYTES.
def parse_report_text(data: bytes | str) -> str:
    """Decode and validate one Markdown research report.

    Args:
        data: Raw UTF-8 report bytes or decoded string within MAX_BYTES.

    Returns:
        Validated report text.
    """
    if isinstance(data, bytes):
        if not data or len(data) > MAX_BYTES:
            raise ValueError("report must be bytes within the size limit")
        text = safe_text(data.decode("utf-8"), MAX_BYTES)
    elif isinstance(data, str):
        text = safe_text(data, MAX_BYTES)
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise ValueError("report exceeds the size limit")
    else:
        raise ValueError("report must be bytes or text")
    if not text.startswith("# Research: ") or text.count("\n# Research: "):
        raise ValueError("expected one Hermes research report")
    return text


def report_source_id(name: str, data: bytes) -> str:
    """Compute the deterministic source_id for one research report.

    Args:
        name: Report filename.
        data: Raw report bytes within MAX_BYTES.

    Returns:
        64-character SHA-256 hex digest of filename + NUL + data.
    """
    clean_name = safe_text(name, 255, single=True)
    if not isinstance(data, bytes) or len(data) > MAX_BYTES:
        raise ValueError("report must be bytes within the size limit")
    return hashlib.sha256(clean_name.encode() + b"\0" + data).hexdigest()


# Unified report save path used by both direct saves and Markdown file imports.
def save_report_record(
    db: sqlite3.Connection,
    name: str,
    data: bytes,
    origin: str = "report",
    status: str = "draft",
    source_id: str | None = None,
    source_time: str | None = None,
    run_id: str = "direct",
) -> tuple[str, str]:
    """Validate and save one report record idempotently, holding conflicts.

    Args:
        db: Open database connection.
        name: Report filename (stored in project; may be empty when source_id is explicit).
        data: Raw UTF-8 report bytes within MAX_BYTES.
        origin: Report origin label (defaults to 'report').
        status: Either 'draft' or 'accepted'.
        source_id: Optional explicit source_id; computed via report_source_id(name, data) when omitted.
        source_time: Optional source timestamp; defaults to 'See report'.
        run_id: Run identifier recorded on conflicts.

    Returns:
        Tuple of (item_id, outcome) where outcome is 'imported', 'unchanged', or 'conflicted'.
    """
    if not isinstance(data, bytes) or not data or len(data) > MAX_BYTES:
        raise ValueError("report must be bytes within the size limit")
    text = parse_report_text(data)
    clean_name = safe_text(name, 255, single=True, empty=bool(source_id))
    effective_source = report_source_id(clean_name, data) if not source_id else safe_text(source_id, MAX_LABEL, single=True)
    _validate_write_rules(db, origin, status, effective_source)
    digest = hashlib.sha256(data).hexdigest()
    effective_time = "See report" if source_time is None else safe_text(source_time, MAX_LABEL, single=True)

    # Insert, skip unchanged, or hold conflicting report atomically inside a transaction.
    def _apply() -> tuple[str, str]:
        """Insert, skip unchanged, or hold conflicting report inside a transaction."""
        old = _lookup_existing(db, origin, effective_source)
        if old is not None:
            if old["sha256"] == digest and old["text"] == text and old["project"] == clean_name:
                return old["id"], "unchanged"
            conflict = json.dumps(
                {"id": effective_source, "time": effective_time, "project": clean_name, "sha256": digest, "text": text},
                sort_keys=True, ensure_ascii=True,
            )
            return old["id"], _hold_conflict(db, origin, effective_source, conflict, run_id)
        item_id = uuid.uuid4().hex
        insert_idea(db, {
            "id": item_id, "origin": origin, "source_id": effective_source, "text": text,
            "project": clean_name, "status": status, "source_time": effective_time,
            "imported_at": now(), "sha256": digest, "record": "",
        })
        return item_id, "imported"

    return _run_in_tx(db, _apply)


# Preserves distinct report versions by digest and makes repeated imports harmless.
def import_report(db: sqlite3.Connection, name: str, data: bytes, origin: str = "report") -> str:
    """Validate and import one Markdown research report idempotently.

    Args:
        db: Open database connection.
        name: Report filename.
        data: Raw report bytes within MAX_BYTES.
        origin: Provenance origin (defaults to "report").

    Returns:
        "imported" when newly saved, or "unchanged" when already present.
    """
    if partition_of(db) == "personal":
        raise ValueError("personal partition does not accept imports")
    _, outcome = save_report_record(
        db, name, data, origin=origin, status="draft",
    )
    return outcome


# Shared by direct capture, sandbox saves, and import, inside the caller's transaction.
def insert_idea(db: sqlite3.Connection, values: dict) -> None:
    """Insert one idea.

    Args:
        db: The open database.
        values: A value for each column of the ideas table.
    """
    _validate_write_rules(db, values["origin"], values["status"], values["source_id"])
    db.execute("INSERT INTO ideas VALUES (:id, :origin, :source_id, :text, :project, :status,"
               " :source_time, :imported_at, :sha256, :record)", values)


# Reports use the 2 MiB limit everywhere while ideas remain capped at MAX_TEXT.
def _check_save_text(text: str, origin: str) -> None:
    """Enforce 2 MiB limit for reports and MAX_TEXT (100,000 chars) for ideas.

    Args:
        text: Candidate record text.
        origin: Record origin label.
    """
    is_report = origin == "report" or (isinstance(text, str) and text.startswith("# Research: "))
    safe_text(text, MAX_BYTES if is_report else MAX_TEXT)
    if is_report and len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("text is missing, blank or too long")


# Route direct saves through the shared idea or report path and report saved/unchanged/conflicted.
def save_record_with_outcome(
    db: sqlite3.Connection,
    text: str,
    origin: str,
    source_id: str,
    status: str,
    project: str = "",
    source_time: str | None = None,
    record: str = "",
    possible_projects: list[str] | None = None,
    run_id: str = "direct",
) -> tuple[str, str]:
    """Validate and save one record idempotently, returning (item_id, outcome).

    Args:
        db: The open database.
        text: The stored text, kept unchanged.
        origin: Explicit record origin (e.g. 'owner', 'sandbox', or 'report').
        source_id: Explicit source identifier (may be empty for reports with project filename).
        status: Either 'draft' or 'accepted'.
        project: An optional project or report filename label.
        source_time: Optional ISO 8601 source timestamp; defaults to now() or 'See report'.
        record: Optional serialized metadata JSON string.
        possible_projects: Optional list of candidate project labels for ideas.
        run_id: Run identifier recorded on conflicts.

    Returns:
        Tuple of (item_id, outcome) where outcome is 'saved', 'unchanged', or 'conflicted'.
    """
    _check_save_text(text, origin)
    safe_text(record, MAX_BYTES, empty=True)
    is_report = origin == "report" or text.startswith("# Research: ")
    if is_report:
        item_id, raw_outcome = save_report_record(
            db, project, text.encode("utf-8"), origin=origin, status=status,
            source_id=source_id or None, source_time=source_time, run_id=run_id,
        )
    else:
        candidates = possible_projects
        if candidates is None and record:
            parsed = json.loads(record)
            if isinstance(parsed, dict) and isinstance(parsed.get("possible_projects"), list):
                candidates = parsed["possible_projects"]
        item_id, raw_outcome = save_idea_record(
            db, text, origin=origin, source_id=source_id, status=status,
            project=project, source_time=source_time, possible_projects=candidates, run_id=run_id,
        )
    if raw_outcome == "imported" and fetch(db, item_id)["text"] != text:
        raise ValueError("saved text could not be read back")
    return item_id, ("saved" if raw_outcome == "imported" else raw_outcome)


# Enforce explicit provenance and sandbox draft/source_id boundaries before committing any record.
def save_record(
    db: sqlite3.Connection,
    text: str,
    origin: str,
    source_id: str,
    status: str,
    project: str = "",
    source_time: str | None = None,
    record: str = "",
    possible_projects: list[str] | None = None,
    run_id: str = "direct",
) -> str:
    """Validate and save one record with explicit provenance and status.

    Args:
        db: The open database.
        text: The stored text, kept unchanged.
        origin: Explicit record origin (e.g. 'owner' or 'sandbox').
        source_id: Explicit source identifier.
        status: Either 'draft' or 'accepted'.
        project: An optional project label.
        source_time: Optional ISO 8601 source timestamp; defaults to now().
        record: Optional serialized metadata string.
        possible_projects: Optional list of candidate project labels for ideas.
        run_id: Run identifier recorded on conflicts.

    Returns:
        The library ID (new or existing).
    """
    item_id, _ = save_record_with_outcome(
        db, text, origin=origin, source_id=source_id, status=status,
        project=project, source_time=source_time, record=record,
        possible_projects=possible_projects, run_id=run_id,
    )
    return item_id


# Matching happens in Python because SQLite folds the case of ASCII letters only.
def find(db: sqlite3.Connection, query: str) -> list[dict]:
    """Search ideas by literal text.

    Args:
        db: The open database.
        query: Part of the text or project, or a whole library or source ID. Empty lists everything.

    Returns:
        Matches that the owner has not rejected, with exact ID matches first.
    """
    if not isinstance(query, str):
        raise ValueError("query must be text")
    needle = query.casefold()
    exact, partial = [], []
    aliases = {r[0] for r in db.execute("SELECT idea_id, alias FROM aliases") if needle in r[1].casefold()}
    for row in db.execute("SELECT * FROM ideas WHERE status != 'rejected' ORDER BY rowid"):
        hit = {key: row[key] for key in ("id", "source_id", "text", "project", "status")}
        if needle in (row["id"], row["source_id"]):
            exact.append(hit)
        elif row["id"] in aliases or needle in row["text"].casefold() or needle in row["project"].casefold():
            partial.append(hit)
    return exact + partial


# Unknown IDs are an error everywhere.
def fetch(db: sqlite3.Connection, item_id: str) -> sqlite3.Row:
    """Read one idea by its library ID.

    Args:
        db: The open database.
        item_id: The library ID.

    Returns:
        The stored row.
    """
    if not isinstance(item_id, str) or not re.fullmatch(r"[0-9a-f]{32}", item_id):
        raise ValueError("invalid idea ID")
    row = db.execute("SELECT * FROM ideas WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise ValueError("unknown idea ID")
    return row


# Held versions are shown beside the original so that a conflict stays visible.
def show(db: sqlite3.Connection, item_id: str) -> dict:
    """Show one idea with its history.

    Args:
        db: The open database.
        item_id: The library ID.

    Returns:
        The idea, IDs with identical text under "same", held "conflicts" and "decisions" oldest first.
    """
    row = fetch(db, item_id)
    item = {key: row[key] for key in row.keys() if key != "record"}
    item["possible_projects"] = json.loads(row["record"])["possible_projects"] if row["record"] else []
    same = db.execute("SELECT id FROM ideas WHERE sha256 = ? AND id != ? ORDER BY rowid", (row["sha256"], item_id))
    item["same"] = [other["id"] for other in same]
    held = db.execute("SELECT record FROM held WHERE origin = ? AND source_id = ? ORDER BY rowid",
                      (row["origin"], row["source_id"]))
    item["conflicts"] = [json.loads(other["record"]) for other in held]
    decisions = db.execute("SELECT seq, text, decided_at, supersedes FROM decisions WHERE idea_id = ? ORDER BY seq",
                           (item_id,))
    item["decisions"] = [dict(decision) for decision in decisions]
    item["aliases"] = [r[0] for r in db.execute("SELECT alias FROM aliases WHERE idea_id=?", (item_id,))]
    item["links"] = [dict(r) for r in db.execute("SELECT * FROM links WHERE source=? OR target=?", (item_id, item_id))]
    return item
