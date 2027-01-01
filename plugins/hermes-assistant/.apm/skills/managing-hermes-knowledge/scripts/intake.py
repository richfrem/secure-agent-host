"""Read selected local exports into Research.

Purpose:
    Accept a bounded regular file chosen at the terminal. No automatic transfer.
Usage Examples:
    intake.load(db, path)
Key Input Dependencies:
    Hermes ideas.jsonl or a single Markdown research note and brain.py.
Key Functions:
    read_bytes() - Read a bounded file without following a final link.
    load() - Route an owner-selected document.
    report() - Keep an untrusted report intact.
    validate_receipt() - Parse and validate a host export receipt JSON payload.
    safe_workspace_file() - Resolve a receipt item path safely inside workspace_dir.
    import_receipt_item() - Verify and import one staged item from a host receipt.
    _safe_import_item() - Import one staged item, turning malformed-item ValueErrors into refused warnings.
    load_receipt() - Verify a host export receipt and import staged ideas and reports.
"""
import hashlib
import json
import os
import sqlite3
import stat
import sys
import uuid
from pathlib import Path

import brain
import knowledge_store


# Read a bounded regular file without following a final symlink.
def read_bytes(path: Path, private: bool = False) -> bytes:
    """Read one verified file descriptor.

    Args:
        path: File selected by the owner.
        private: Whether to enforce owner-only permissions (0o077 mask).
    """
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("expected a regular file")
        if private and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ValueError("expected a private file")
        data = stream.read(brain.MAX_BYTES + 1)
    if not data or len(data) > brain.MAX_BYTES:
        raise ValueError("empty or oversized file")
    return data


# The local digest identifies bytes read here. It cannot establish upstream completeness.
def load(db: sqlite3.Connection, path: Path) -> dict:
    """Record only owner-selected, local drafts.

    Args:
        db: Research connection.
        path: Owner-selected export.
    """
    if knowledge_store.partition_of(db) != "research":
        raise ValueError("select research first")
    data = read_bytes(path)
    receipt = dict(origin="manual", run_id=uuid.uuid4().hex,
                   sha256=hashlib.sha256(data).hexdigest(), complete=False)
    if path.name == "ideas.jsonl":
        return brain.ingest(db, data, receipt)
    if path.suffix.lower() == ".md":
        return report(db, path.name, data, receipt)
    raise ValueError("select ideas.jsonl or one research note")


# Preserve distinct versions by digest and identify a repeat by filename and digest.
def report(db: sqlite3.Connection, name: str, data: bytes, receipt: dict, allow_host_origin: bool = False) -> dict:
    """Keep the whole Markdown note as inert evidence.

    Args:
        db: Research connection.
        name: Source filename.
        data: Bounded source bytes.
        receipt: Local or host receipt.
        allow_host_origin: Whether a non-manual host receipt origin is allowed.
    """
    if knowledge_store.partition_of(db) != "research":
        raise ValueError("select research first")
    brain.check_receipt(data, receipt, allow_host_origin=allow_host_origin)
    with db:
        db.execute("BEGIN IMMEDIATE")
        outcome = knowledge_store.import_report(db, name, data, origin="report")
        result = dict(imported=int(outcome == "imported"), unchanged=int(outcome == "unchanged"),
                      complete=receipt["complete"])
        db.execute("INSERT INTO receipts(run_id,sha256,outcome,received_at) VALUES(?,?,?,?)",
                   (receipt["run_id"], receipt["sha256"], json.dumps(result), knowledge_store.now()))
    return result


# Validate the host receipt structure before touching any staged workspace files.
def validate_receipt(raw: bytes) -> dict:
    """Parse and validate a host export receipt JSON payload.

    Args:
        raw: Raw receipt bytes.

    Returns:
        Validated receipt dictionary.
    """
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=brain.unique_object)
    required = {"version", "run_id", "origin", "workspace_dir", "complete", "items", "refused"}
    if not isinstance(data, dict) or not required.issubset(data):
        raise ValueError("malformed receipt")
    if type(data["version"]) is not int or data["version"] != 1:
        raise ValueError("unsupported receipt version")
    brain.safe_text(data["run_id"], brain.MAX_LABEL, single=True)
    if brain.safe_text(data["origin"], brain.MAX_LABEL, single=True) == "manual":
        raise ValueError("host receipt cannot have manual origin")
    ws_path = Path(brain.safe_text(data["workspace_dir"], 4096, single=True))
    if ws_path.is_symlink() or not ws_path.is_dir():
        raise ValueError("invalid receipt workspace directory")
    if not isinstance(data["complete"], bool) or not isinstance(data["items"], dict) or not isinstance(data["refused"], list):
        raise ValueError("malformed receipt fields")
    if not all(isinstance(entry, str) for entry in data["refused"]):
        raise ValueError("malformed refused list")
    return data


# Reject any path traversal or symlink inside the staged workspace.
def safe_workspace_file(workspace_dir: Path, rel_path: str) -> Path:
    """Resolve a receipt item path safely inside workspace_dir.

    Args:
        workspace_dir: Resolved workspace root.
        rel_path: Relative path from the receipt.

    Returns:
        Validated path inside workspace_dir.
    """
    if not isinstance(rel_path, str) or not rel_path or rel_path.startswith("/") or "\\" in rel_path or "\0" in rel_path:
        raise ValueError("unsafe path in receipt")
    parts = Path(rel_path).parts
    if ".." in parts or "." in parts:
        raise ValueError("unsafe path traversal in receipt")
    candidate = workspace_dir / rel_path
    if candidate.is_symlink() or candidate.parent.is_symlink() or not candidate.resolve().is_relative_to(workspace_dir):
        raise ValueError("unsafe link or escape in receipt")
    return candidate


# Verify one staged receipt item against disk and import it into Research.
def import_receipt_item(db: sqlite3.Connection, workspace_dir: Path, receipt: dict,
                        rel_path: str, item: dict) -> tuple[str, dict]:
    """Verify and import one staged item from a host receipt.

    Args:
        db: Research connection.
        workspace_dir: Resolved workspace root.
        receipt: Validated host receipt dictionary.
        rel_path: Relative path from the receipt.
        item: Receipt item metadata dictionary.

    Returns:
        (kind, result) where kind is "skip", "conflict", "refused", "mismatch", "ideas", or "report".
    """
    candidate = safe_workspace_file(workspace_dir, rel_path)
    parts = rel_path.split("/")
    is_ideas = rel_path == "inbox/ideas.jsonl"
    is_report = len(parts) == 2 and parts[0] == "research" and parts[1].endswith(".md") and not parts[1].startswith(".")
    if not (is_ideas or is_report):
        return "skip", {}
    if not isinstance(item, dict) or not isinstance(item.get("sha256"), str):
        raise ValueError("malformed receipt item")
    outcome = item.get("outcome")
    if outcome in ("conflict", "refused"):
        return outcome, {}
    if outcome not in ("new", "updated", "same"):
        return "skip", {}
    try:
        data = read_bytes(candidate)
    except (OSError, ValueError):
        return "mismatch", {}
    actual_sha = hashlib.sha256(data).hexdigest()
    if actual_sha != item["sha256"]:
        return "mismatch", {}
    item_receipt = {"origin": receipt["origin"], "run_id": receipt["run_id"],
                    "sha256": actual_sha, "complete": receipt["complete"]}
    if is_ideas:
        return "ideas", brain.ingest(db, data, item_receipt, allow_host_origin=True)
    return "report", report(db, Path(rel_path).name, data, item_receipt, allow_host_origin=True)


# Isolate per-item validation failures so one malformed report never aborts the rest of the receipt.
def _safe_import_item(db: sqlite3.Connection, workspace_dir: Path, receipt: dict,
                      rel_path: str, item: dict) -> tuple[str, dict]:
    """Import one receipt item, returning ('refused', {}) with a stderr warning on ValueError.

    Args:
        db: Research connection.
        workspace_dir: Resolved workspace root.
        receipt: Validated host receipt dictionary.
        rel_path: Relative path from the receipt.
        item: Receipt item metadata dictionary.

    Returns:
        Tuple of (kind, result) from import_receipt_item(), or ('refused', {}) on refusal.
    """
    try:
        return import_receipt_item(db, workspace_dir, receipt, rel_path, item)
    except ValueError as exc:
        safe_rel = " ".join(str(rel_path).split())[:120]
        reason = " ".join(str(exc).split())[:120]
        print(f"Warning: refused {safe_rel}: {reason}", file=sys.stderr)
        return "refused", {}


# Verify every staged file's SHA-256 against the protected host receipt before importing.
def load_receipt(db: sqlite3.Connection, receipt_path: Path) -> dict:
    """Verify a host export receipt and import staged ideas and reports.

    Args:
        db: Research connection.
        receipt_path: Path to the owner-only host receipt JSON file.

    Returns:
        Summary of imported ideas, reports, mismatches and skipped items.
    """
    if knowledge_store.partition_of(db) != "research":
        raise ValueError("select research first")
    receipt = validate_receipt(read_bytes(receipt_path, private=True))
    workspace_dir = Path(receipt["workspace_dir"]).resolve()
    mismatches, skipped_conflicts, skipped_refused = [], [], []
    ideas: dict = {}
    reports: dict[str, dict] = {}
    for rel_path, item in receipt["items"].items():
        kind, result = _safe_import_item(db, workspace_dir, receipt, rel_path, item)
        if kind == "conflict":
            skipped_conflicts.append(rel_path)
        elif kind == "refused":
            skipped_refused.append(rel_path)
        elif kind == "mismatch":
            mismatches.append(rel_path)
        elif kind == "ideas":
            ideas = result
        elif kind == "report":
            reports[rel_path] = result
    coverage_warning = (not receipt["complete"] or bool(mismatches or skipped_conflicts or skipped_refused or receipt["refused"])
                        or (bool(ideas) and not ideas.get("complete", True)))
    return {"run_id": receipt["run_id"], "origin": receipt["origin"], "complete": receipt["complete"],
            "coverage_warning": coverage_warning, "ideas": ideas, "reports": reports,
            "mismatches": mismatches, "skipped_conflicts": skipped_conflicts, "skipped_refused": skipped_refused}
