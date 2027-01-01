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
    literal() - Make text show exactly as it is in a Markdown reply.
    source_card() - Lay out one source of a report.
    layout_report() - Lay out a saved report for the chat.
    describe() - Write one result for the chat.
    find() - Search, and give a heading, the results and a note.
    search() - Give the results as text only, for the model.
    search_and_open() - Answer /search: open the only result, or list them all.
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
import urllib.parse
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator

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


# Entities, not backslashes, because Hermes reads \( and \[ as maths. Without this, a web page could add pictures,
# links or Hermes's own MEDIA: and ::name{} tags to the chat.
def literal(text: str) -> str:
    """Make text show exactly as it is in a Markdown reply.

    Args:
        text: The owner's words, or text from the web.

    Returns:
        The text, with every character that Markdown or Hermes acts on written as an entity.
    """
    return re.sub(r"[&<>\[\]*`~$|\\]|(?<!\w)_|_(?!\w)|:(?=:)|(?<=:):|(?<=MEDIA):|^#", lambda mark: f"&#{ord(mark[0])};", text, flags=re.MULTILINE)


# The site's name is shown because a page chooses its own title, so a title alone could mislead.
def source_card(number: int, source: str) -> str:
    """Lay out one source of a report.

    Args:
        number: Its place in the report.
        source: The title, link and summary as they were saved, with or without a fence.

    Returns:
        A bold title that links to the page, its site and a short summary.
    """
    lines = [line for line in source.split("\n") if line.strip() and not line.startswith("```")]
    at = next((n for n, line in enumerate(lines[:2]) if re.match(r"https?://\S+$", line)), None)
    if at is None:
        return f"**{number}.** {literal(plain(' '.join(lines)))}"
    link, title, summary = lines[at], literal(plain(" ".join(lines[:at]))), literal(plain(" ".join(lines[at + 1:])))
    site = link.split("/")[2].rpartition("@")[2]
    address = urllib.parse.quote(link, safe="%/:?#@!$&'+,;=~")
    return f"**{number}. [{title or literal(site)}]({address})** · {literal(site)}" + (f"\n\n{summary}" if summary else "")


# Only the view is shortened. The saved file and the library keep every character.
def layout_report(text: str) -> str:
    """Lay out a saved report for the chat.

    Args:
        text: The report as it was saved.

    Returns:
        Markdown: its title and date, then a card for each source.
    """
    head, *sources = re.split(r"^## Source \d+$", text, flags=re.MULTILINE)
    saved = re.search(r"^\*\*Saved:\*\* ([\d-]+ [\d:]+)", head, re.MULTILINE)
    title = literal(head.split("\n", 1)[0].removeprefix(REPORT_START))
    top = f"### {title}\n\n" + (f"Saved {saved[1]} · " if saved else "") + "*Web text, not checked*"
    return "\n\n---\n\n".join([top, *(source_card(number, source) for number, source in enumerate(sources, 1))])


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
        return f"{number}. **Research:** {literal(title[:MAX_SHOWN])}\n   Matched by {literal(why)}"
    words = " ".join(hit["text"].split())
    shown = words[:MAX_SHOWN] + ("..." if len(words) > MAX_SHOWN else "")
    return f"{number}. **Idea:** {literal(shown)}\n   Matched by {literal(why)}"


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
    note = "" if state == "ok" or mode in ("keyword", "phrase") else "*Search by meaning is off, so this used words only.*"
    if not hits:
        return f"Nothing found for: {literal(query)}. Searched {total} saved ideas and reports, not the web.", [], note
    more = f", showing the best {MAX_HITS}" if len(hits) > MAX_HITS else ""
    lines = [describe(number, hit) for number, hit in enumerate(hits[:MAX_HITS], 1)]
    return f"**Found {len(hits)}** of {total} saved ideas and reports{more}.", lines, note


def search(text: str) -> str:
    """Give the results as text only, for the model.

    Args:
        text: What to look for.

    Returns:
        The results, or what went wrong.
    """
    heading, lines, note = find(text)
    return "\n\n".join(part for part in (heading, *lines, note) if part)


# A single result is opened, because the owner wants to read it without another step.
def search_and_open(text: str) -> str:
    """Answer /search: open the only result, or list them all.

    Args:
        text: What the owner typed after the command.

    Returns:
        Markdown for the chat.
    """
    heading, lines, note = find(text)
    hint = "To open one, type `/show` and its number, for example `/show 1`." if len(lines) > 1 else ""
    shown = [show("1")] if len(lines) == 1 else lines
    return "\n\n".join(part for part in (heading, *shown, hint, note) if part)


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


# The last results are kept in a file, so a number still works in another chat or after a restart.
def show(text: str) -> str:
    """Answer /show.

    Args:
        text: A number from the last search, an idea's reference, or nothing for the first result.

    Returns:
        Markdown: an idea word for word, a report as cards, or what went wrong.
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
    body = layout_report(row["text"]) if row["text"].startswith(REPORT_START) else f"### Idea\n\nSaved {row['source_time'][:16].replace('T', ' ')} UTC · reference {row['source_id']}\n\n{literal(row['text'].strip())}"
    cut = f"\n\n(Only the first {MAX_OPENED} characters are shown.)" if len(body) > MAX_OPENED else ""
    return body[:MAX_OPENED] + cut
