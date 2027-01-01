#!/usr/bin/env python3
"""Shared local SQLite vector store and offline FastEmbed embedding helpers.

Purpose:
    Store and query local float32 embeddings in explicit per-partition SQLite files
    using FastEmbed BAAI/bge-small-en-v1.5 strictly from a caller-supplied local
    model directory (local_files_only=True, never downloads). Supports composite-key
    (idea_id, chunk_id) storage and drops/rebuilds legacy 4-column tables on write open.

Usage Examples:
    summary = sync_vectors(db, vector_db_path, model_dir=model_dir)
    result = save_and_embed(db, vector_db_path, "note", origin="owner", source_id="a"*32, status="accepted")
    hits = semantic_search(db, vector_db_path, "secure model", model_dir=model_dir)

Key Input Dependencies:
    - Python standard library (contextlib, hashlib, importlib.util, json, math, os, pathlib, re, sqlite3, struct, threading, typing)
    - Sibling module knowledge_store.py and an open brain.sqlite connection
    - Optional runtime package fastembed (lazy-imported only in default_embedder())

Key Functions:
    is_available() - Check whether fastembed can be imported.
    default_embedder() - Return a cached offline FastEmbed BAAI/bge-small-en-v1.5 callable or None.
    pack_vector() - Pack a float list into little-endian float32 bytes.
    unpack_vector() - Unpack little-endian float32 bytes into a float list.
    cosine() - Compute exact cosine similarity between two vectors.
    _init_vector_db() - Verify partition, drop legacy 4-col tables, and initialize schema/metadata.
    open_vector_db() - Open or initialize a partition's explicit vectors.sqlite store.
    _plain() - Strip links, addresses and formatting marks from report text before embedding.
    _pieces() - Split text at word boundaries so no piece exceeds the model's input limit.
    record_chunks() - Turn one record into the texts to embed: a note whole, a report by title and section.
    _visible_docs() - Collect the chunks and digest of every non-rejected record in brain.sqlite.
    _has_chunk_id() - Check whether the embeddings table uses the 6-column composite-key schema.
    count_missing_embeddings() - Count visible records lacking a current embedding in vectors.sqlite.
    _purge_and_plan() - Delete stale vector rows and return pending (idea_id, chunks, digest) items.
    _write_vectors() - Store newly computed embeddings in vectors.sqlite inside a transaction.
    sync_vectors() - Incrementally embed new/changed ideas and purge removed/rejected ones.
    sync_vectors_status() - Sync vectors safely and report state, embedded count, and missing count.
    save_and_embed() - Durably save a record in SQLite first, then best-effort sync vectors.
    _score_vectors() - Score all stored vectors against a query vector above threshold.
    semantic_search() - Query vectors.sqlite read-only and re-verify hits against brain.sqlite.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import sqlite3
import struct
import threading
from contextlib import closing
from pathlib import Path
from typing import Callable

import knowledge_store

MODEL_NAME = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384
# Measured with section embeddings and QUERY_PREFIX: unrelated queries stay below it. Measure again if either changes.
DEFAULT_THRESHOLD = 0.57
# The model was trained with this in front of short queries; stored text never gets it.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
# Part of every digest: raise it when record_chunks() changes, and the next sync rebuilds all embeddings.
CHUNK_VERSION = "2"
# The model ignores input beyond 512 tokens; this leaves room for names and numbers, which use more tokens than prose.
CHUNK_CHARS = 1200
Chunk = tuple[str, str, str]
Embedder = Callable[[list[str]], list[list[float]]]
_EMBEDDER_CACHE: dict[Path, Embedder] = {}
_EMBEDDER_LOCK = threading.Lock()

VECTOR_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS embeddings ("
    "idea_id TEXT NOT NULL, chunk_id TEXT NOT NULL, kind TEXT NOT NULL, "
    "sha256 TEXT NOT NULL, vector BLOB NOT NULL, updated_at TEXT NOT NULL, "
    "PRIMARY KEY (idea_id, chunk_id))",
)


# Probe package availability without importing heavy ONNX runtime dependencies.
def is_available() -> bool:
    """Check whether the optional fastembed package is installed.

    Returns:
        True when fastembed can be imported, False otherwise.
    """
    return importlib.util.find_spec("fastembed") is not None


# Lazy-load a strictly offline local FastEmbed model; never download at runtime.
def default_embedder(model_dir: Path | None) -> Embedder | None:
    """Return a cached offline FastEmbed BAAI/bge-small-en-v1.5 embedding callable.

    Args:
        model_dir: Local directory containing pre-staged ONNX model files, or None.

    Returns:
        Callable mapping a list of texts to float vectors, or None if unavailable.
    """
    if model_dir is None or not isinstance(model_dir, Path) or not model_dir.is_dir():
        return None
    if not any(model_dir.rglob("*.onnx")):
        return None
    resolved = model_dir.resolve()
    with _EMBEDDER_LOCK:
        if resolved in _EMBEDDER_CACHE:
            return _EMBEDDER_CACHE[resolved]
        try:
            from fastembed import TextEmbedding
        except ImportError:
            return None
        if (resolved / "tokenizer.json").is_file() and any(resolved.glob("*.onnx")):
            model = TextEmbedding(MODEL_NAME, specific_model_path=str(resolved), local_files_only=True)
        else:
            model = TextEmbedding(MODEL_NAME, cache_dir=str(resolved), local_files_only=True)

        def _embed(texts: list[str]) -> list[list[float]]:
            """Embed a batch of texts into float lists.

            Args:
                texts: Input strings to embed.

            Returns:
                List of float vectors.
            """
            return [[float(val) for val in vec] for vec in model.embed(texts)]

        _EMBEDDER_CACHE[resolved] = _embed
        return _embed


def pack_vector(vec: list[float]) -> bytes:
    """Pack a sequence of floats into little-endian IEEE 754 float32 bytes.

    Args:
        vec: Embedding vector components.

    Returns:
        Packed float32 byte string.
    """
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vector(blob: bytes) -> list[float]:
    """Unpack little-endian IEEE 754 float32 bytes into a list of floats.

    Args:
        blob: Raw packed vector bytes.

    Returns:
        List of float components.
    """
    if len(blob) % 4 != 0:
        raise ValueError("corrupt vector blob length")
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob))


# Exact cosine similarity in pure stdlib so search works without numpy at query time.
def cosine(a: list[float], b: list[float]) -> float:
    """Compute exact cosine similarity between two equal-length vectors.

    Args:
        a: First vector.
        b: Second vector.

    Returns:
        Cosine similarity in [-1.0, 1.0], or 0.0 for empty or zero-norm vectors.
    """
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


# Verify existing partition identity, drop legacy 4-col tables for rebuild, and write metadata.
def _init_vector_db(vdb: sqlite3.Connection, partition: str) -> None:
    """Verify partition, drop legacy 4-col tables if needed, and initialize metadata.

    Args:
        vdb: Open writable vectors.sqlite connection.
        partition: Requested partition name.
    """
    tables = {row[0] for row in vdb.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "meta" in tables and knowledge_store.partition_of(vdb) != partition:
        raise ValueError("vector database does not belong to this partition")
    cols = {row[1] for row in vdb.execute("PRAGMA table_info(embeddings)")}
    with vdb:
        if cols and not {"chunk_id", "kind"}.issubset(cols):
            vdb.execute("DROP TABLE embeddings")
        for stmt in VECTOR_SCHEMA:
            vdb.execute(stmt)
        vdb.execute("INSERT OR IGNORE INTO meta VALUES ('partition', ?)", (partition,))
        vdb.execute("INSERT OR REPLACE INTO meta VALUES ('model', ?)", (MODEL_NAME,))
        vdb.execute("INSERT OR REPLACE INTO meta VALUES ('dimensions', ?)", (str(DIMENSIONS),))


# Enforce partition isolation and owner-only permissions on every explicit vector store open.
def open_vector_db(vector_db_path: Path, partition: str, read_only: bool = False) -> sqlite3.Connection:
    """Open or initialize a partition's isolated vectors.sqlite database.

    Args:
        vector_db_path: Explicit path to the partition's vectors.sqlite file.
        partition: One of 'personal', 'research', or 'sandbox'.
        read_only: When True, open via SQLite ?mode=ro URI without creating or modifying files.

    Returns:
        Open sqlite3.Connection verified to belong to the requested partition.
    """
    if not isinstance(vector_db_path, Path) or partition not in knowledge_store.SHARED_PARTITIONS:
        raise ValueError("invalid vector database path or partition")
    if read_only:
        if vector_db_path.parent.is_symlink() or vector_db_path.is_symlink():
            raise ValueError("vector store paths must not be symlinks")
        if not vector_db_path.is_file():
            raise FileNotFoundError(f"vector database not found: {vector_db_path}")
        vdb = sqlite3.connect(f"file:{vector_db_path.resolve()}?mode=ro", uri=True)
    else:
        knowledge_store.private_folder(vector_db_path.parent)
        knowledge_store.private_file(vector_db_path)
        vdb = sqlite3.connect(vector_db_path)
    try:
        if not read_only:
            _init_vector_db(vdb, partition)
        if knowledge_store.partition_of(vdb) != partition:
            raise ValueError("vector database does not belong to this partition")
    except (sqlite3.DatabaseError, ValueError):
        vdb.close()
        raise
    return vdb


# Addresses and file links carry no meaning but dominate the embedding of a saved web result.
def _plain(text: str) -> str:
    """Strip links, addresses and formatting marks from report text.

    Args:
        text: Markdown text of one report section.

    Returns:
        The readable words on one line.
    """
    text = re.sub(r"(?m)^(?:\*\*Saved:|> UNTRUSTED ).*$", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)?", r"\1", text)
    text = re.sub(r"https?://\S+|```\w*|[*`#]+", " ", text)
    return " ".join(text.split())


def _pieces(text: str) -> list[str]:
    """Split text at word boundaries into pieces of at most CHUNK_CHARS characters.

    Args:
        text: Text to embed.

    Returns:
        The text unchanged when it is short enough, otherwise its pieces in order.
    """
    pieces = []
    while len(text) > CHUNK_CHARS:
        cut = max(text.rfind(" ", 1, CHUNK_CHARS + 1), text.rfind("\n", 1, CHUNK_CHARS + 1))
        cut = cut if cut > 0 else CHUNK_CHARS
        pieces.append(text[:cut])
        text = text[cut:].lstrip()
    return [*pieces, text] if text else pieces


# One embedding for a whole report blurs its subject, so each section gets its own.
def record_chunks(text: str, project: str = "", aliases: list[str] | None = None) -> list[Chunk]:
    """Turn one record into the texts to embed.

    Args:
        text: Stored record text.
        project: Project label of a note, or the file name of a report.
        aliases: Owner aliases of the record.

    Returns:
        List of (chunk_id, kind, text). The first is always 'full': a note's text, or a report's title.
    """
    aliases = aliases or []
    if not text.startswith("# Research: "):
        pieces = _pieces("\n".join(part for part in (text, project, *aliases) if part)) or [text]
        return [("full", "full", pieces[0]), *((f"part-{n}", "part", piece) for n, piece in enumerate(pieces[1:], 2))]
    title, _, body = text.partition("\n")
    chunks = [("full", "title", "\n".join([title.removeprefix("# Research: ").strip(), *aliases])[:CHUNK_CHARS])]
    sections = re.split(r"(?m)^## (?:Source \d+\s*$)?", body)
    pieces = [piece for section in sections for piece in _pieces(_plain(section))]
    return chunks + [(f"section-{n}", "section", piece) for n, piece in enumerate(pieces, 1)]


# The digest covers the chunk texts and the version, so unchanged records are never re-embedded.
def _visible_docs(db: sqlite3.Connection) -> dict[str, tuple[list[Chunk], str]]:
    """Collect the chunks and digest of every visible (non-rejected) record.

    Args:
        db: Open brain.sqlite connection.

    Returns:
        Mapping of idea_id -> (chunks, sha256_hex).
    """
    aliases: dict[str, list[str]] = {}
    for idea_id, phrase in db.execute("SELECT idea_id, alias FROM aliases ORDER BY rowid"):
        aliases.setdefault(idea_id, []).append(phrase)
    docs: dict[str, tuple[list[Chunk], str]] = {}
    for row in db.execute("SELECT id, text, project FROM ideas WHERE status != 'rejected' ORDER BY rowid"):
        chunks = record_chunks(row["text"], row["project"], aliases.get(row["id"]))
        digest = hashlib.sha256(json.dumps([CHUNK_VERSION, chunks]).encode("utf-8")).hexdigest()
        docs[row["id"]] = (chunks, digest)
    return docs


def _has_chunk_id(vdb: sqlite3.Connection) -> bool:
    """Check whether the embeddings table uses the 6-column composite-key schema.

    Args:
        vdb: Open vectors.sqlite connection.

    Returns:
        True if chunk_id column exists, False for legacy 4-column tables.
    """
    return "chunk_id" in {row[1] for row in vdb.execute("PRAGMA table_info(embeddings)")}


# All chunks of a record are written together, so a current 'full' row means the record is complete.
def count_missing_embeddings(db: sqlite3.Connection, vector_db_path: Path) -> int:
    """Count visible records lacking a current embedding in vectors.sqlite.

    Args:
        db: Open brain.sqlite connection for one partition.
        vector_db_path: Explicit path to the partition's vectors.sqlite file.

    Returns:
        Number of visible non-rejected records with no current embedding.
    """
    partition = knowledge_store.partition_of(db)
    docs = _visible_docs(db)
    if not docs:
        return 0
    try:
        with closing(open_vector_db(vector_db_path, partition, read_only=True)) as vdb:
            sql = ("SELECT idea_id, sha256 FROM embeddings WHERE chunk_id = 'full'"
                   if _has_chunk_id(vdb) else "SELECT idea_id, sha256 FROM embeddings")
            existing = dict(vdb.execute(sql).fetchall())
    except (FileNotFoundError, OSError, ValueError, sqlite3.Error):
        return len(docs)
    return sum(1 for idea_id, (_, digest) in docs.items() if existing.get(idea_id) != digest)


# Remove stale vectors before model loading so rejected/deleted items purge even offline.
def _purge_and_plan(
    vdb: sqlite3.Connection, docs: dict[str, tuple[list[Chunk], str]]
) -> tuple[int, list[tuple[str, list[Chunk], str]]]:
    """Delete stale vector rows and return pending (idea_id, chunks, digest) items.

    Args:
        vdb: Open writable vectors.sqlite connection.
        docs: Chunks and digests from _visible_docs().

    Returns:
        Tuple of (removed_count, todo_list).
    """
    existing = dict(vdb.execute("SELECT idea_id, sha256 FROM embeddings WHERE chunk_id = 'full'").fetchall())
    all_ids = {row[0] for row in vdb.execute("SELECT DISTINCT idea_id FROM embeddings").fetchall()}
    stale = [idea_id for idea_id in all_ids if idea_id not in docs]
    if stale:
        with vdb:
            vdb.execute("BEGIN IMMEDIATE")
            for idea_id in stale:
                vdb.execute("DELETE FROM embeddings WHERE idea_id = ?", (idea_id,))
    todo = [(idea_id, chunks, digest) for idea_id, (chunks, digest) in docs.items() if existing.get(idea_id) != digest]
    return len(stale), todo


# Persist computed embeddings into vectors.sqlite in a single atomic transaction.
def _write_vectors(
    vdb: sqlite3.Connection, todo: list[tuple[str, list[Chunk], str]], vectors: list[list[float]]
) -> None:
    """Replace all embeddings of the given records inside one transaction.

    Args:
        vdb: Open writable vectors.sqlite connection.
        todo: List of (idea_id, chunks, digest) tuples.
        vectors: One embedding vector per chunk, in the same order.
    """
    if len(vectors) != sum(len(chunks) for _, chunks, _ in todo):
        raise ValueError("embedding count does not match chunk count")
    timestamp = knowledge_store.now()
    remaining = iter(vectors)
    with vdb:
        vdb.execute("BEGIN IMMEDIATE")
        for idea_id, chunks, digest in todo:
            vdb.execute("DELETE FROM embeddings WHERE idea_id = ?", (idea_id,))
            for chunk_id, kind, _ in chunks:
                vdb.execute(
                    "INSERT INTO embeddings (idea_id, chunk_id, kind, sha256, vector, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (idea_id, chunk_id, kind, digest, pack_vector(next(remaining)), timestamp),
                )


# Incrementally embed new/modified records and purge rejected or deleted records without unnecessary model loads.
def sync_vectors(
    db: sqlite3.Connection,
    vector_db_path: Path,
    model_dir: Path | None = None,
    embedder: Embedder | None = None,
) -> dict:
    """Synchronize vectors.sqlite incrementally with visible ideas in brain.sqlite.

    Args:
        db: Open brain.sqlite connection for one partition.
        vector_db_path: Explicit path to the partition's vectors.sqlite file.
        model_dir: Local model directory passed to default_embedder() when embedder is None.
        embedder: Optional embedding callable.

    Returns:
        Summary dictionary with embedded, removed, unchanged counts and available flag.
    """
    partition = knowledge_store.partition_of(db)
    docs = _visible_docs(db)
    vdb: sqlite3.Connection | None = None
    try:
        if os.path.lexists(vector_db_path):
            vdb = open_vector_db(vector_db_path, partition, read_only=False)
            removed, todo = _purge_and_plan(vdb, docs)
        else:
            removed = 0
            todo = [(idea_id, chunks, digest) for idea_id, (chunks, digest) in docs.items()]
        if not todo:
            return {"embedded": 0, "removed": removed, "unchanged": len(docs), "available": True}
        fn = embedder if embedder is not None else default_embedder(model_dir)
        if fn is None:
            return {"embedded": 0, "removed": removed, "unchanged": len(docs) - len(todo), "available": False}
        vectors = fn([text for _, chunks, _ in todo for _, _, text in chunks])
        if vdb is None:
            vdb = open_vector_db(vector_db_path, partition, read_only=False)
        _write_vectors(vdb, todo, vectors)
        return {"embedded": len(todo), "removed": removed, "unchanged": len(docs) - len(todo), "available": True}
    finally:
        if vdb is not None:
            vdb.close()


# Report embedding state explicitly (ok, unavailable, or failed) without ever blocking SQLite writes.
def sync_vectors_status(
    db: sqlite3.Connection,
    vector_db_path: Path,
    model_dir: Path | None = None,
    embedder: Embedder | None = None,
) -> dict:
    """Sync partition vectors and report state, embedded count, and missing count.

    Args:
        db: Open brain.sqlite connection for one partition.
        vector_db_path: Explicit path to the partition's vectors.sqlite file.
        model_dir: Local model directory passed to sync_vectors().
        embedder: Optional embedding callable passed to sync_vectors().

    Returns:
        Dict with keys 'state' ('ok'|'unavailable'|'failed'), 'embedded', 'missing', and optional 'error'.
    """
    error: str | None = None
    try:
        result = sync_vectors(db, vector_db_path, model_dir=model_dir, embedder=embedder)
        if result.get("available"):
            state, embedded = "ok", int(result.get("embedded", 0))
        else:
            state, embedded = "unavailable", 0
    except Exception as exc:  # noqa: BLE001 - ONNX Runtime errors derive from Exception, not RuntimeError
        state, embedded, error = "failed", 0, type(exc).__name__
    missing = count_missing_embeddings(db, vector_db_path)
    payload: dict = {"state": state, "embedded": embedded, "missing": missing}
    if error is not None:
        payload["error"] = error
    return payload


# Durably commit the record to SQLite first so embedding failures can never lose the note.
def save_and_embed(
    db: sqlite3.Connection,
    vector_db_path: Path,
    text: str,
    origin: str,
    source_id: str,
    status: str,
    project: str = "",
    source_time: str | None = None,
    record: str = "",
    possible_projects: list[str] | None = None,
    run_id: str = "direct",
    model_dir: Path | None = None,
    embedder: Embedder | None = None,
) -> dict:
    """Save a record durably to SQLite first, then run best-effort vector embedding.

    Args:
        db: Open brain.sqlite connection for one partition.
        vector_db_path: Explicit path to the partition's vectors.sqlite file.
        text: Record text to store.
        origin: Explicit record origin.
        source_id: Explicit source identifier (may be empty for reports with project filename).
        status: Either 'draft' or 'accepted'.
        project: Optional project or report filename label.
        source_time: Optional ISO 8601 timestamp.
        record: Optional serialized metadata string.
        possible_projects: Optional list of candidate project labels for ideas.
        run_id: Run identifier recorded on conflicts.
        model_dir: Local model directory passed to sync_vectors_status().
        embedder: Optional embedding callable passed to sync_vectors_status().

    Returns:
        Dict with 'id', 'outcome', 'embedding_state', 'missing_embeddings', 'embedded', and optional 'embedding_error'.
    """
    item_id, outcome = knowledge_store.save_record_with_outcome(
        db, text, origin=origin, source_id=source_id, status=status,
        project=project, source_time=source_time, record=record,
        possible_projects=possible_projects, run_id=run_id,
    )
    emb = sync_vectors_status(db, vector_db_path, model_dir=model_dir, embedder=embedder)
    out: dict = {
        "id": item_id,
        "outcome": outcome,
        "embedding_state": emb["state"],
        "missing_embeddings": emb["missing"],
        "embedded": emb["embedded"],
    }
    if "error" in emb:
        out["embedding_error"] = emb["error"]
    return out


def _score_vectors(vdb: sqlite3.Connection, query_vec: list[float], threshold: float) -> list[tuple[float, str]]:
    """Score all stored vectors against a query vector and filter by threshold.

    Args:
        vdb: Open read-only vectors.sqlite connection.
        query_vec: Embedded query vector.
        threshold: Minimum cosine similarity score to keep.

    Returns:
        List of (score, idea_id) sorted by descending similarity.
    """
    best: dict[str, float] = {}
    for idea_id, blob in vdb.execute("SELECT idea_id, vector FROM embeddings"):
        similarity = cosine(query_vec, unpack_vector(blob))
        if similarity >= threshold and similarity > best.get(idea_id, -2.0):
            best[idea_id] = similarity
    return sorted(((sim, idea_id) for idea_id, sim in best.items()), key=lambda pair: pair[0], reverse=True)


# Re-verify every semantic hit against brain.sqlite so rejected items are never returned.
def semantic_search(
    db: sqlite3.Connection,
    vector_db_path: Path,
    query: str,
    limit: int = 10,
    threshold: float = DEFAULT_THRESHOLD,
    model_dir: Path | None = None,
    embedder: Embedder | None = None,
) -> list[dict]:
    """Search a partition's vectors.sqlite read-only and return verified visible ideas.

    Args:
        db: Open brain.sqlite connection for one partition.
        vector_db_path: Explicit path to the partition's vectors.sqlite file.
        query: Natural-language search query.
        limit: Maximum number of semantic hits to return.
        threshold: Minimum cosine similarity score in [0.0, 1.0].
        model_dir: Local model directory passed to default_embedder() when embedder is None.
        embedder: Optional embedding callable.

    Returns:
        List of matching idea dicts carrying match_type, match_types, and rounded similarity score.
    """
    partition = knowledge_store.partition_of(db)
    if not query.strip():
        return []
    fn = embedder if embedder is not None else default_embedder(model_dir)
    if fn is None:
        return []
    try:
        with closing(open_vector_db(vector_db_path, partition, read_only=True)) as vdb:
            q_vecs = fn([QUERY_PREFIX + query])
            if not q_vecs:
                return []
            candidates = _score_vectors(vdb, q_vecs[0], threshold)
    except FileNotFoundError:
        return []
    visible = {
        row["id"]: {key: row[key] for key in ("id", "source_id", "text", "project", "status")}
        for row in db.execute("SELECT id, source_id, text, project, status FROM ideas WHERE status != 'rejected'")
    }
    hits: list[dict] = []
    for sim, idea_id in candidates:
        if idea_id in visible:
            hit = dict(visible[idea_id])
            hit["match_type"] = "semantic"
            hit["match_types"] = ["semantic"]
            hit["score"] = round(sim, 4)
            hits.append(hit)
            if len(hits) >= limit:
                break
    return hits
