"""Manage persistent local knowledge from a terminal.

Purpose:
    Capture, import, review, search and protect one partition at a time.
Usage Examples:
    python3 scripts/knowledge.py capture
    python3 scripts/knowledge.py --research import-receipt
    python3 scripts/knowledge.py --research find --query "topic"
Key Input Dependencies:
    Python sqlite3, brain.py, intake.py, recovery.py, render.py, and shared scripts/knowledge_*.py.
Key Functions:
    page() - Write a linked snapshot.
    _run_command() - Dispatch one local command and return its result.
    action() - Execute one local command.
    edit() - Review or annotate a record.
    export_records() - Write a portable partition export.
    _parse_args() - Parse and validate CLI flags and partition rules.
    _format_error() - Format a safe terminal error without leaking private text.
    main() - Select one partition and handle errors.
"""
import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import brain
import intake
import knowledge_search
import knowledge_store
import knowledge_vectors
import recovery
import render

COMMANDS = ("capture", "import", "import-receipt", "find", "drafts", "show", "accept", "reject", "decide",
            "alias", "link", "dedupe", "reindex", "page", "backup", "restore", "export")
VECTOR_SYNC_COMMANDS = ("capture", "import", "import-receipt", "dedupe", "accept", "reject", "alias")


# HTML is generated from escaped text and internal ID links only via render.py.
def page(db: sqlite3.Connection, folder: Path) -> str:
    """Display one local snapshot for the current partition.

    Args:
        db: Open connection.
        folder: Private library directory.

    Returns:
        File URI of the generated view.html snapshot.
    """
    partition = knowledge_store.partition_of(db)
    path = folder / partition / "view.html"
    items = [knowledge_store.show(db, hit["id"]) for hit in knowledge_store.find(db, "")]
    html = render.build_page(partition, items, knowledge_store.now())
    with path.open("x", encoding="utf-8") as output:
        output.write(html)
    return path.as_uri()


# Dispatch one local command to its underlying brain, intake, recall, vector, or recovery helper.
def _run_command(db: sqlite3.Connection, root: Path, command: str,
                 file_path: Path | None = None, query: str | None = None,
                 mode: str = "hybrid") -> object:
    """Dispatch one validated local operation and return its result.

    Args:
        db: Selected partition.
        root: Library directory.
        command: Validated operation.
        file_path: Optional receipt file path for import-receipt.
        query: Optional search query for --research find.
        mode: Search mode for find ('keyword', 'phrase', 'semantic', or 'hybrid').
    """
    partition = knowledge_store.partition_of(db)
    vdb_path = brain.vector_db_path(root, partition)
    if command == "capture":
        return {"id": brain.capture(db, input("Text: "), input("Project (optional): "))}
    if command == "import":
        return intake.load(db, Path(input("Local export file: ")).expanduser())
    if command == "import-receipt":
        default = Path.home() / "Library" / "Application Support" / "secure-agent-host" / "latest-receipt.json"
        return intake.load_receipt(db, file_path.expanduser() if file_path is not None else default)
    if command == "find":
        hits = knowledge_search.search(
            db,
            query if query is not None else input("Search: "),
            vector_db_path=vdb_path,
            model_dir=brain.DEFAULT_MODEL_DIR,
            mode=mode,
            partial=True,
        )
        if hits and hits[0]["match_type"] == "partial":
            print("Partial matches only: no record contains all of your words.", file=sys.stderr)
        return hits
    if command == "drafts":
        return [item for item in knowledge_store.find(db, "") if item["status"] == "draft"]
    if command == "dedupe":
        return brain.dedupe(db)
    if command == "reindex":
        return knowledge_vectors.sync_vectors(db, vdb_path, model_dir=brain.DEFAULT_MODEL_DIR)
    if command == "page":
        return page(db, root)
    if command == "export":
        return export_records(db, Path(input("New JSON file: ")).expanduser())
    if command == "backup":
        return str(recovery.backup(db, Path(input("New backup file: ")).expanduser()))
    return edit(db, command, input("Record ID: ").strip())


# Sensitive values come from the terminal or standard input unless using Research-only flags.
def action(db: sqlite3.Connection, root: Path, command: str,
           file_path: Path | None = None, query: str | None = None,
           mode: str = "hybrid") -> object:
    """Run a local operation.

    Args:
        db: Selected partition.
        root: Library directory.
        command: Validated operation.
        file_path: Optional receipt file path for import-receipt.
        query: Optional search query for --research find.
        mode: Search mode for find ('keyword', 'phrase', 'semantic', or 'hybrid').
    """
    partition = knowledge_store.partition_of(db)
    view = root / partition / "view.html"
    if command not in ("show", "find", "drafts", "backup", "reindex"):
        view.unlink(missing_ok=True)
    result = _run_command(db, root, command, file_path=file_path, query=query, mode=mode)
    if command in VECTOR_SYNC_COMMANDS:
        emb = knowledge_vectors.sync_vectors_status(
            db, brain.vector_db_path(root, partition), model_dir=brain.DEFAULT_MODEL_DIR,
        )
        if emb["state"] != "ok":
            detail = f"{emb['state']}: {emb['error']}" if "error" in emb else emb["state"]
            print(f"Warning: note saved, but not embedded (state={detail}, missing={emb['missing']}).", file=sys.stderr)
    return result


# Links and decisions never change the source text.
def edit(db: sqlite3.Connection, command: str, key: str) -> object:
    """Review or annotate one record.

    Args:
        db: Selected partition.
        command: Operation name.
        key: Owner library ID.
    """
    if command in ("accept", "reject"):
        brain.review(db, key, command == "accept")
    elif command == "decide":
        brain.decide(db, key, input("Decision and reason: "))
    elif command == "alias":
        brain.alias(db, key, input("Search phrase: "))
    elif command == "link":
        brain.relate(db, key, input("Relation: "), input("Target ID: ").strip())
    elif command != "show":
        raise ValueError("unknown command")
    return brain.show(db, key)


# Include provenance and history. A portable export is a separate private copy.
def export_records(db: sqlite3.Connection, path: Path) -> str:
    """Create a private JSON file without replacing an existing one.

    Args:
        db: Open partition.
        path: New export file.
    """
    recovery.check_folder(path.parent)
    if path.suffix != ".json":
        raise ValueError("choose a new .json file")
    with db:
        db.execute("BEGIN")
        items = [brain.show(db, row["id"]) for row in brain.find(db, "")]
        payload = {"version": 1, "partition": brain.partition_of(db), "items": items}
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2)
    return str(path)


# Enforce partition and non-interactive Research flag rules before opening any store.
def _parse_args() -> argparse.Namespace:
    """Parse and validate CLI flags and partition rules.

    Returns:
        Validated argument namespace.
    """
    parser = argparse.ArgumentParser(description="Local Digital Brain. Personal is the default.")
    parser.add_argument("--research", action="store_true", help="select Research only")
    parser.add_argument("--file", type=Path, default=None, help="receipt JSON path for import-receipt")
    parser.add_argument("--query", type=str, default=None, help="search query for --research find only")
    parser.add_argument("--mode", choices=knowledge_search.VALID_MODES, default="hybrid",
                        help="search mode for find")
    parser.add_argument("command", choices=COMMANDS)
    args = parser.parse_args()
    if args.query is not None and not args.research:
        parser.error("--query is only allowed with --research")
    if args.query is not None and args.command != "find":
        parser.error("--query is only allowed with find")
    if args.file is not None and args.command != "import-receipt":
        parser.error("--file is only allowed with import-receipt")
    if args.command in ("import", "import-receipt") and not args.research:
        parser.error(f"{args.command} requires --research")
    return args


# Map exceptions to safe, short terminal messages without leaking private record text.
def _format_error(exc: Exception) -> str:
    """Format a safe terminal error message.

    Args:
        exc: Raised exception.

    Returns:
        Safe user-facing error message.
    """
    if isinstance(exc, FileNotFoundError):
        return "File not found. Check the path and try again."
    if isinstance(exc, PermissionError):
        return "Permission error. Check owner-only permissions."
    if isinstance(exc, ValueError):
        reason = exc.msg if isinstance(exc, json.JSONDecodeError) else str(exc)
        clean = " ".join(reason.split())[:120]
        return f"Request refused: {clean}" if clean else "Request refused."
    return "Request refused. Check input, partition, private permissions and destination."


# Restore must run before open_db, which would create a new database.
def main() -> int:
    """Run one command in a persistent owner directory."""
    brain.maybe_reexec_venv()
    os.umask(0o077)
    args = _parse_args()
    root = Path.home() / "DigitalBrain"
    partition = "research" if args.research else "personal"
    print(f"Partition: {partition}", file=sys.stderr)
    target = root / partition / "brain.sqlite"
    if not target.exists() and args.command not in ("capture", "import", "import-receipt", "restore"):
        print("No library here. Capture, import or restore first.", file=sys.stderr)
        return 1
    try:
        if args.command == "restore":
            source = Path(input("Trusted backup file: ")).expanduser()
            print(recovery.restore(root, partition, source))
        else:
            with closing(brain.open_db(root, partition)) as db:
                result = action(db, root, args.command, file_path=args.file, query=args.query, mode=args.mode)
                print(json.dumps(result, indent=2))
        return 0
    except (EOFError, KeyboardInterrupt, ValueError, OSError, sqlite3.Error) as exc:
        print(_format_error(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
