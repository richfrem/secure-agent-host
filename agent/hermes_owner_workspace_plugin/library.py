#!/usr/bin/env python3
"""Hermes's own searchable library: the ideas and research in /sandbox/work, in SQLite with embeddings.

Purpose:
    The text files in /sandbox/work are the record. This keeps an SQLite copy of them that can be searched by
    word and by meaning, using the same shared files as the owner's Mac. It catches up after every save and
    before every search, so older notes, overnight research and a failed embedding need no separate repair.
    It holds only what was saved through Hermes. The owner's library on the Mac can't be reached from here.

Usage Examples:
    /search penetration testing
    /search "exact words"
    /search --semantic protecting computers
    /show 1

Key Input Dependencies:
    - knowledge_store.py, knowledge_vectors.py and knowledge_search.py, in shared/ beside this file, or in the
      project's scripts/ when it runs from the project
    - The embedding model in /opt/hermes/embedding-model, and the fastembed package. Without them, search still
      works by word and says that meaning is off
    - HERMES_WORK_DIR, HERMES_LIBRARY_DIR and HERMES_EMBEDDING_MODEL in tests

Key Functions:
    work_dir() - Return the work folder.
    library_dir() - Return the folder that holds the two databases.
    model_dir() - Return the embedding model's folder.
    shared() - Load the three shared modules.
    opened() - Open the library for one caller at a time.
    read_sources() - Copy every idea and report from the text files into SQLite.
    show_only() - Hide records whose text file is gone, and show them again when it returns.
    catch_up() - Bring the library and its embeddings in line with the text files.
    after_save() - Catch up, and say whether one saved text can now be found.
    parse_query() - Read the search mode from what the owner typed.
    plain() - Take the Markdown marks out of web text, and shorten it.
    layout_report() - Lay out a saved report as plain text.
    describe() - Write one result for the chat.
    find() - Search, and give a heading, the results and a note.
    search() - Give the results as text only, for the model.
    search_and_open() - Answer /search: open the only result, or let the owner click one.
    chosen() - Find the record that a number or a reference means.
    show() - Answer /show.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import importlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Iterator

HERE = Path(__file__).resolve().parent
MAX_QUERY, MAX_HITS, MAX_SHOWN, MAX_OPENED = 256, 8, 300, 12_000
REPORT_START = "# Research: "
MODES = {"--keyword": "keyword", "--phrase": "phrase", "--semantic": "semantic"}
LABELS = {"phrase": "exact words", "keyword": "words", "semantic": "meaning", "partial": "some of your words"}


def work_dir() -> Path:
    """Return the work folder.

    Returns:
        /sandbox/work, or HERMES_WORK_DIR when a test sets it.
    """
    return Path(os.environ.get("HERMES_WORK_DIR", "/sandbox/work"))


# Outside the work folder, because the export to the Mac accepts plain documents only.
def library_dir() -> Path:
    """Return the folder that holds the two databases.

    Returns:
        /sandbox/hermes-data/library, or HERMES_LIBRARY_DIR when a test sets it.
    """
    return Path(os.environ.get("HERMES_LIBRARY_DIR", "/sandbox/hermes-data/library"))


def model_dir() -> Path:
    """Return the embedding model's folder.

    Returns:
        The read-only folder in the image, or HERMES_EMBEDDING_MODEL when a test sets it.
    """
    return Path(os.environ.get("HERMES_EMBEDDING_MODEL", "/opt/hermes/embedding-model"))


# Loaded when needed, so a missing file stops searching but never stops an idea from being saved.
def shared() -> tuple[ModuleType, ModuleType, ModuleType]:
    """Load the three shared modules.

    Returns:
        knowledge_store, knowledge_vectors and knowledge_search.
    """
    folder = next((f for f in (HERE / "shared", HERE.parents[1] / "scripts") if (f / "knowledge_store.py").is_file()), HERE / "shared")
    if str(folder) not in sys.path:
        sys.path.append(str(folder))
    store, vectors, search_module = (importlib.import_module(f"knowledge_{name}") for name in ("store", "vectors", "search"))
    return store, vectors, search_module


# The chat and the overnight job are separate processes, so the lock is a file.
@contextlib.contextmanager
def opened() -> Iterator[sqlite3.Connection]:
    """Open the library for one caller at a time.

    Yields:
        The open database.
    """
    store = shared()[0]
    store.private_folder(library_dir())
    with (library_dir() / "library.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with contextlib.closing(store.open_db_at(library_dir() / "brain.sqlite", "sandbox")) as db:
            yield db


# One bad line or file is skipped, so it can't stop the rest from being found.
def read_sources(db: sqlite3.Connection) -> set[str]:
    """Copy every idea and report from the text files into SQLite.

    Args:
        db: The open library.

    Returns:
        The source ID of every record the files hold. A line or file that fails its checks is left out.
    """
    store, present = shared()[0], set()
    ideas, research = work_dir() / "inbox" / "ideas.jsonl", work_dir() / "research"
    for line in ideas.read_bytes().split(b"\n") if ideas.is_file() else []:
        with contextlib.suppress(ValueError):
            row = store.parse_idea_row(line)
            store.import_idea_row(db, row, "workspace", origin="sandbox")
            present.add(row["id"])
    for path in sorted(research.glob("*.md")) if research.is_dir() else []:
        with contextlib.suppress(ValueError, OSError):
            if path.is_symlink() or path.stat().st_size > store.MAX_BYTES:
                continue
            data = path.read_bytes()
            if data.startswith(REPORT_START.encode()):
                store.import_report(db, path.name, data)
                present.add(store.report_source_id(path.name, data))
    return present


# The files decide what can be found, so an edited or deleted note doesn't linger in the results.
def show_only(db: sqlite3.Connection, present: set[str]) -> None:
    """Hide records whose text file is gone, and show them again when it returns.

    Args:
        db: The open library.
        present: The source IDs the files hold.
    """
    for item_id, source_id, status in db.execute("SELECT id, source_id, status FROM ideas").fetchall():
        wanted = "draft" if source_id in present else "rejected"
        if status != wanted:
            db.execute("UPDATE ideas SET status = ? WHERE id = ?", (wanted, item_id))


def catch_up(db: sqlite3.Connection) -> str:
    """Bring the library and its embeddings in line with the text files.

    Args:
        db: The open library.

    Returns:
        "ok", "unavailable" when the model or its package is missing, or "failed".
    """
    with db:
        db.execute("BEGIN IMMEDIATE")
        show_only(db, read_sources(db))
    return str(shared()[1].sync_vectors_status(db, library_dir() / "vectors.sqlite", model_dir=model_dir())["state"])


# The text file is already safe when this runs, so no problem here may look like a lost idea.
def after_save(text: str) -> str:
    """Catch up, and say whether one saved text can now be found.

    Args:
        text: The exact text of the idea or report that was just saved.

    Returns:
        A sentence for the chat.
    """
    try:
        with opened() as db:
            state = catch_up(db)
            digest = hashlib.sha256(text.encode()).hexdigest()
            found = db.execute("SELECT 1 FROM ideas WHERE sha256 = ? AND status != 'rejected'", (digest,)).fetchone()
    except Exception as problem:  # noqa: BLE001 - a search problem must never hide that the text was saved
        return f"/search can't find it yet ({type(problem).__name__}). It tries again at the next save or search."
    if not found:
        return "/search can't find it, because it holds characters the library refuses."
    return "/search can find it." if state == "ok" else "/search can find its words, but not its meaning yet."


def parse_query(text: str) -> tuple[str, str]:
    """Read the search mode from what the owner typed.

    Args:
        text: Words, words in double quotes, or a mode such as --semantic and then words.

    Returns:
        The mode and the words to look for.
    """
    first, _, rest = text.strip().partition(" ")
    if first in MODES:
        return MODES[first], " ".join(rest.split())
    words = " ".join(text.replace("\u201c", '"').replace("\u201d", '"').split())
    if len(words) > 2 and words[0] == words[-1] == '"':
        return "phrase", words[1:-1].strip()
    return "hybrid", words


# Snippets are cut at a fixed length, so a link can be missing its end.
def plain(text: str) -> str:
    """Take the Markdown marks out of web text, and shorten it.

    Args:
        text: A title or a summary from a web page.

    Returns:
        One line of plain words, at most MAX_SHOWN characters and "...".
    """
    text = re.sub(r"!?\[([^\[\]]*)\]\([^()\s]*(?:\)|$)", r"\1", text)
    text = re.sub(r"\*\*|`|\[(?=[^\]]*$)", "", text)
    text = re.sub(r"(?:^|(?<=\s))(?:#{1,6}|[*+])(?=\s)|^\s*>\s", " ", text)
    text = re.sub(r"\s+([,.;:)])", r"\1", re.sub(r"\(\s+", "(", " ".join(text.split())))
    return text if len(text) <= MAX_SHOWN else text[:MAX_SHOWN].rsplit(" ", 1)[0] + "..."


# Only the view is shortened. The saved file and the library keep every character.
def layout_report(text: str) -> str:
    """Lay out a saved report as plain text.

    Args:
        text: The report as it was saved.

    Returns:
        Its title and date, then a number, title, link and short summary for each source.
    """
    head, *sources = re.split(r"^## Source \d+$", text, flags=re.MULTILINE)
    saved = re.search(r"^\*\*Saved:\*\* ([\d-]+ [\d:]+)", head, re.MULTILINE)
    parts = [f"Research: {head.split(chr(10), 1)[0].removeprefix(REPORT_START)}\n"
             + (f"Saved {saved[1]}. " if saved else "") + "Web text, not checked."]
    for number, source in enumerate(sources, 1):
        lines = [line for line in source.split("\n") if line.strip() and not line.startswith("```")]
        link = next((n for n, line in enumerate(lines[:2]) if re.match(r"https?://\S+$", line)), None)
        shown = [" ".join(lines)] if link is None else [" ".join(lines[:link]), lines[link], " ".join(lines[link + 1:])]
        shown = [line if n == 1 else plain(line) for n, line in enumerate(shown)]
        parts.append(f"{number}. " + "\n".join(line for line in shown if line))
    return "\n\n".join(parts)


# A report's web text stays out until it is opened.
def describe(number: int, hit: dict[str, Any]) -> str:
    """Write one result for the chat.

    Args:
        number: Its place in the list.
        hit: One hit from knowledge_search.search().

    Returns:
        A list item.
    """
    why = LABELS.get(hit["match_type"], hit["match_type"])
    if "matched_words" in hit:
        why += ": " + ", ".join(hit["matched_words"])
    elif "score" in hit:
        why += f", score {hit['score']:.2f}"
    if hit["text"].startswith(REPORT_START):
        title = hit["text"].split("\n", 1)[0].removeprefix(REPORT_START)
        return f"{number}. Research: {title[:MAX_SHOWN]}\n   Matched by {why}"
    words = " ".join(hit["text"].split())
    shown = words[:MAX_SHOWN] + ("..." if len(words) > MAX_SHOWN else "")
    return f"{number}. Idea: {shown}\n   Matched by {why}. Reference {hit['source_id']}"


# Catches up first, so a note written by another tool or overnight is found too.
def find(text: str) -> tuple[str, list[str], str]:
    """Search, and give a heading, the results and a note.

    Args:
        text: What the owner typed after the command.

    Returns:
        How many were found or what went wrong, one item for each result, and a note that may be empty.
    """
    mode, query = parse_query(text)
    if not query or len(query) > MAX_QUERY:
        return f'Nothing searched. Type up to {MAX_QUERY} characters, for example: /search garden, or /search "exact words"', [], ""
    try:
        with opened() as db:
            state = catch_up(db)
            hits = shared()[2].search(db, query, vector_db_path=library_dir() / "vectors.sqlite", model_dir=model_dir(), mode=mode, partial=True)
            (library_dir() / "last-search.json").write_text(json.dumps([hit["id"] for hit in hits[:MAX_HITS]]), encoding="utf-8")
            total = db.execute("SELECT COUNT(*) FROM ideas WHERE status != 'rejected'").fetchone()[0]
    except Exception as problem:  # noqa: BLE001 - say what failed instead of showing an empty result
        return f"The search failed ({type(problem).__name__}). Your saved notes are not affected.", [], ""
    note = "" if state == "ok" or mode in ("keyword", "phrase") else "Search by meaning is off, so this used words only."
    if not hits:
        return f"Nothing found for: {query}. Searched {total} saved ideas and reports, not the web.", [], note
    more = f", showing the best {MAX_HITS}" if len(hits) > MAX_HITS else ""
    lines = [describe(number, hit) for number, hit in enumerate(hits[:MAX_HITS], 1)]
    return f"Found {len(hits)} of {total} saved ideas and reports{more}.", lines, note


def search(text: str) -> str:
    """Give the results as text only, for the model.

    Args:
        text: What to look for.

    Returns:
        The results, or what went wrong.
    """
    heading, lines, note = find(text)
    return "\n\n".join(part for part in (heading, *lines, note) if part)


# Hermes shows a command's answer as plain text, so its own question card is what makes results clickable.
def search_and_open(text: str, ask: Callable[[str, list[Any]], str | None]) -> str:
    """Answer /search: open the only result, or let the owner click one.

    Args:
        text: What the owner typed after the command.
        ask: Hermes's ask_choice. It gives None when the owner closes the question or nothing can ask.

    Returns:
        The opened result, or the whole list when nothing was clicked.
    """
    heading, lines, note = find(text)
    choices = [{"value": str(number), "label": line.split("\n")[0][:120]} for number, line in enumerate(lines, 1)]
    picked = "1" if len(lines) == 1 else ask(f"{heading} Click one to read it.", choices) if lines else None
    if picked:
        lines = [show(picked)]
    hint = f"To read {'another' if picked else 'one'}, type /show and its number, for example: /show 1" if len(choices) > 1 else ""
    return "\n\n".join(part for part in (heading, *lines, hint, note) if part)


# The column name is one of two fixed words, never what was typed.
def chosen(db: sqlite3.Connection, asked: str) -> sqlite3.Row | None:
    """Find the record that a number or a reference means.

    Args:
        db: The open library.
        asked: A number from the last search, or an idea's reference.

    Returns:
        The record, or None when there is no such record any more.
    """
    wanted = ("source_id", asked)
    if asked.isdecimal() and len(asked) < 3:
        path = library_dir() / "last-search.json"
        last = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
        if not 1 <= int(asked) <= len(last):
            return None
        wanted = ("id", last[int(asked) - 1])
    return db.execute(f"SELECT * FROM ideas WHERE {wanted[0]} = ? AND status != 'rejected'", (wanted[1],)).fetchone()


# The chat model doesn't see what /search found, so the last results are kept in a file for this.
def show(text: str) -> str:
    """Answer /show.

    Args:
        text: A number from the last search, an idea's reference, or nothing for the first result.

    Returns:
        An idea word for word, a report laid out as plain text, or what went wrong.
    """
    asked = text.strip().lstrip("#").lower() or "1"
    try:
        with opened() as db:
            catch_up(db)
            row = chosen(db, asked)
    except Exception as problem:  # noqa: BLE001 - say what failed instead of showing nothing
        return f"It couldn't be opened ({type(problem).__name__}). Your saved notes are not affected."
    if row is None:
        return "No such result. Type /search and some words first, then /show and a number from the list."
    body = layout_report(row["text"]) if row["text"].startswith(REPORT_START) else f"Idea {row['source_id']}, saved {row['source_time']}\n\n{row['text'].strip()}"
    cut = f"\n\n(Only the first {MAX_OPENED} characters are shown.)" if len(body) > MAX_OPENED else ""
    return body[:MAX_OPENED] + cut
