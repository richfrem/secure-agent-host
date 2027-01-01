"""Back up and restore one partition of the owner library.

Purpose:
    Copies a partition to a new private file with SQLite's backup API, and restores such a file into a library
    that has no database for that partition. Every copy is staged beside its destination, checked for
    integrity, schema and partition identity, then published with a hard link, which never overwrites.
    A failed copy is left as a ".partial" file for the owner to inspect. The only name removed here is the
    staging name of a copy that was published. The destination filesystem must support hard links and
    owner-only permissions. A crash between publishing and removing the staging name leaves two links,
    which is refused until the owner removes the ".partial" name. Symlinks are refused for the file and its
    folder, not for folders higher up.

Usage Examples:
    saved = backup(db, Path("/Users/owner/backups/research-2027-01-01.sqlite"))
    live = restore(Path("/Users/owner/new-library"), "research", saved)

Key Input Dependencies:
    - The sibling brain module, for the schema, partition names and folder checks
    - An existing owner-only folder for backups
    - A backup that the owner made and trusts. The checks here do not show who wrote it

Key Functions:
    refuse_sidecars() - Refuse a database path that has SQLite side files.
    check_folder() - Verify an existing owner-only folder.
    check_file() - Verify an owner-only database file.
    read_only() - Open a database file without changing it.
    schema_of() - List the schema objects of a database.
    verify() - Check integrity, schema and partition identity.
    publish() - Copy a database to a new verified file.
    backup() - Back up an open partition to a new file.
    restore() - Restore a backup into a library without that database.
"""
from __future__ import annotations

import os
import sqlite3
import stat
import uuid
from contextlib import closing
from pathlib import Path

import brain
import knowledge_store


# A leftover journal or WAL file could be applied to a database that it does not belong to.
def refuse_sidecars(path: Path) -> None:
    """Refuse a database path that has SQLite side files.

    Args:
        path: The database file.
    """
    if any(os.path.lexists(f"{path}{suffix}") for suffix in ("-journal", "-wal", "-shm")):
        raise ValueError("database has side files")


# brain.private_folder creates missing folders, so existence is checked first.
def check_folder(folder: Path) -> None:
    """Verify an existing owner-only folder.

    Args:
        folder: The folder.
    """
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("folder must exist and must not be a symlink")
    brain.private_folder(folder)


# brain.private_file is not used here because it creates a missing file.
def check_file(path: Path) -> None:
    """Verify an owner-only database file.

    Args:
        path: The database file.
    """
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("database must be a regular file with no links")
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("expected a private database")
    refuse_sidecars(path)


# Immutable mode stops SQLite from creating side files. Callers refuse existing side files first.
def read_only(path: Path) -> sqlite3.Connection:
    """Open a database file without changing it.

    Args:
        path: The database file.

    Returns:
        A read-only connection. The caller closes it.
    """
    return sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro&immutable=1", uri=True)


# The stored SQL text is compared, so added triggers, views or indexes are refused.
def schema_of(db: sqlite3.Connection) -> set[tuple]:
    """List the schema objects of a database.

    Args:
        db: The open database.

    Returns:
        The type, name, table and SQL of each object.
    """
    return {tuple(row) for row in db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master")}


# The expected schema is built from brain.SCHEMA, so there is no second copy to keep current.
def verify(db: sqlite3.Connection, partition: str) -> None:
    """Check integrity, schema and partition identity.

    Args:
        db: The open database.
        partition: The partition the database must belong to.
    """
    if [row[0] for row in db.execute("PRAGMA integrity_check")] != ["ok"]:
        raise ValueError("database failed the integrity check")
    with closing(sqlite3.connect(":memory:")) as expected:
        for statement in knowledge_store.SCHEMA:
            expected.execute(statement)
        if schema_of(db) != schema_of(expected):
            raise ValueError("database schema does not match the library")
    if knowledge_store.partition_of(db) != partition:
        raise ValueError("database does not belong to this partition")


# The final name appears only after verification, and os.link fails if that name already exists.
def publish(db: sqlite3.Connection, destination: Path, partition: str) -> None:
    """Copy a database to a new verified file.

    Args:
        db: The open source database.
        destination: The new file, in an existing owner-only folder.
        partition: The partition the copy must belong to.
    """
    staging = destination.parent / f".{uuid.uuid4().hex}.partial"
    try:
        os.close(os.open(staging, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(staging)) as target:
            target.execute("PRAGMA fullfsync = 1")
            db.backup(target)
        check_file(staging)
        with closing(read_only(staging)) as copy:
            verify(copy, partition)
        refuse_sidecars(destination)
        os.link(staging, destination)
    except (sqlite3.Error, OSError, ValueError) as error:
        raise ValueError(f"copy was not published: {error}. Any partial file is at {staging}") from error
    os.unlink(staging)
    folder = os.open(destination.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


# An open transaction is refused because the copy would include uncommitted changes.
def backup(db: sqlite3.Connection, destination: Path) -> Path:
    """Back up an open partition to a new file.

    Args:
        db: An open library database with no transaction in progress.
        destination: A new absolute file path in an existing owner-only folder.

    Returns:
        The destination.
    """
    if not isinstance(destination, Path) or not destination.is_absolute() or ".." in destination.parts:
        raise ValueError("destination must be an absolute path without '..'")
    if os.path.lexists(destination):
        raise ValueError("destination already exists")
    check_folder(destination.parent)
    if db.in_transaction:
        raise ValueError("finish the open transaction before a backup")
    try:
        partition = knowledge_store.partition_of(db)
    except sqlite3.Error as error:
        raise ValueError("cannot read the library database") from error
    if partition not in brain.PARTITIONS:
        raise ValueError("invalid partition")
    publish(db, destination, partition)
    return destination


# The source is fully checked before any library folder or file is created.
def restore(root: Path, partition: str, source: Path) -> Path:
    """Restore a backup into a library without that database.

    Args:
        root: The library folder.
        partition: Either "personal" or "research".
        source: A trusted owner-only backup in an owner-only folder.

    Returns:
        The path of the restored database.
    """
    if not isinstance(root, Path) or not isinstance(source, Path) or partition not in brain.PARTITIONS:
        raise ValueError("invalid library root, partition or source")
    target = root / partition / "brain.sqlite"
    if os.path.lexists(target):
        raise ValueError("target database already exists")
    refuse_sidecars(target)
    try:
        check_folder(source.parent)
        check_file(source)
        with closing(read_only(source)) as db:
            verify(db, partition)
            brain.private_folder(root)
            brain.private_folder(target.parent)
            publish(db, target, partition)
    except (sqlite3.Error, OSError) as error:
        raise ValueError(f"cannot restore the backup: {error}") from error
    return target
