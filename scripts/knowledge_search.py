#!/usr/bin/env python3
"""Shared four-mode search engine (keyword, phrase, semantic, hybrid) for Digital Brain and Hermes.

Purpose:
    Provides strict phrase matching, literal + lexical keyword matching with strict numbers and
    durations, optional read-only semantic vector search, hybrid ranking, and read-only duplicate
    collapsing across visible records in a single partition.

Usage Examples:
    hits = search(db, "long coding sessions", vector_db_path=vdb_path, model_dir=model_dir)
    hits = phrase_search(db, "long coding sessions")
    hits = keyword_search(db, "120 minutes")

Key Input Dependencies:
    - Python standard library (math, pathlib, re, sqlite3, typing, unicodedata)
    - Sibling modules knowledge_store.py and knowledge_vectors.py

Key Functions:
    stem() - Reduce common English inflections.
    quantity() - Read a number written as digits or words.
    terms() - Turn text into comparable terms.
    strict() - Check whether a term may never be left unmatched.
    score() - Score one field against the query terms.
    _phrase_words() - Normalize text to a whitespace-collapsed sequence of word tokens.
    _contains_phrase() - Check whether needle word sequence appears consecutively in haystack words.
    _load_visible() - Load visible non-rejected records and aliases once per search.
    phrase_search() - Search ideas for exact normalized word sequences in exact order.
    _literal_matches() - Collect literal substring/ID hits in exact+partial order from preloaded rows.
    keyword_search() - Search ideas by literal text and lexical word/duration matching.
    partial_matches() - Find records sharing only some query words, for hybrid searches with no other match.
    group_duplicates() - Collapse identical visible (origin, sha256) hits without modifying the DB.
    _merge_hybrid() - Merge phrase, keyword, and semantic hits preserving exact/keyword priority.
    search() - Search ideas using keyword, phrase, semantic, or hybrid mode.
"""
from __future__ import annotations

import math
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Callable

import knowledge_store
import knowledge_vectors

SMALL = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen"
         " sixteen seventeen eighteen nineteen").split()
NUMBERS = {word: value for value, word in enumerate(SMALL)}
TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
SCALES = {"hundred", "thousand", "million"}
UNITS = {name: seconds for names, seconds in (("second seconds sec secs", 1), ("minute minutes min mins", 60),
         ("hour hours hr hrs", 3600), ("day days", 86400), ("week weeks", 604800)) for name in names.split()}
STOPWORDS = set("a an the of to and or for in on at is are was were be been am do does did it its this that these"
                " those which what who when where how why has have had with from by about i my me we our you your"
                " there any can will would could should".split())
# Too general to show a record for when it is the only word in common.
VAGUE = set("new old good best better big small use make get thing stuff".split())
NEGATIONS = {"no", "not", "never", "without"}
VALID_MODES = ("keyword", "phrase", "semantic", "hybrid")
WORD = re.compile(r"\d+(?:\.\d+)?(?![^\W_])|[^\W_]+")


# Both sides of a comparison pass through this, so a stem need not be a dictionary word.
def stem(word: str) -> str:
    """Reduce common English inflections.

    Args:
        word: One casefolded word.

    Returns:
        The comparison form.
    """
    if len(word) > 4 and word.endswith(("ies", "ied")):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-2] if word.endswith(("sses", "shes", "ches", "xes", "zes")) else word[:-1]
    suffix = re.fullmatch(r"(\w{3,}?)(?:ing|ed)", word)
    if suffix and not word.endswith("eed") and re.search("[aeiouy]", suffix[1]):
        word = suffix[1]
        if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "aeiouylsz":
            word = word[:-1]
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


# Compound tens such as "twenty five" count as one number.
def quantity(words: list[str], index: int) -> tuple[float, int]:
    """Read a number written as digits or words.

    Args:
        words: The words of one text.
        index: Where the number may start.

    Returns:
        The value and the count of words used, which is zero when there is no number.
    """
    word = words[index]
    if word in TENS:
        ones = NUMBERS.get(words[index + 1], 0) if index + 1 < len(words) else 0
        return (float(TENS[word] + ones), 2) if 0 < ones < 10 else (float(TENS[word]), 1)
    if word in NUMBERS:
        return float(NUMBERS[word]), 1
    if re.fullmatch(r"\d+(?:\.\d+)?", word):
        return float(word), 1
    return 0.0, 0


# A number followed by a time unit becomes one term measured in seconds.
def terms(text: str) -> list[str]:
    """Turn text into comparable terms.

    Args:
        text: Any stored or queried text.

    Returns:
        Stemmed words and durations in their original order, without filler words.
    """
    plain = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    plain = re.sub(r"\bcan't\b|\bcannot\b", "can not", plain).replace("won't", "will not")
    plain = re.sub(r"n't\b", " not", plain).replace("'s", "")
    words = WORD.findall(re.sub(r"(?<=\d),(?=\d{3}\b)", "", plain))
    found, index = [], 0
    while index < len(words):
        amount, used = quantity(words, index)
        unit = UNITS.get(words[index + used]) if used and index + used < len(words) else None
        if unit and not SCALES.intersection(words[max(index - 2, 0):index]):
            found.append(f"={amount * unit}s")
            index += used + 1
            continue
        if words[index] not in STOPWORDS:
            found.append(stem(words[index]))
        index += 1
    return found


def strict(term: str) -> bool:
    """Check whether a term may never be left unmatched.

    Args:
        term: One query term.

    Returns:
        True for numbers, durations and negations.
    """
    return term in NEGATIONS or term in NUMBERS or term in TENS or any(char.isdigit() for char in term)


# One or two terms must all match; longer queries need two thirds, so a lone shared word is not enough.
def score(wanted: list[str], field: list[str]) -> tuple[float, int, int] | None:
    """Score one field against the query terms.

    Args:
        wanted: Distinct query terms in order.
        field: Terms of one stored field.

    Returns:
        Coverage, adjacent pairs and ordered pairs, or None when the field does not match.
    """
    present = set(field)
    matched = [term for term in wanted if term in present]
    needed = len(wanted) if len(wanted) < 3 else math.ceil(len(wanted) * 2 / 3)
    if len(matched) < needed or any(strict(term) and term not in present for term in wanted):
        return None
    pairs = set(zip(field, field[1:]))
    adjacent = sum(pair in pairs for pair in zip(wanted, wanted[1:]))
    places = [field.index(term) for term in matched]
    ordered = sum(first < second for first, second in zip(places, places[1:]))
    return len(matched) / len(wanted), adjacent, ordered


def _phrase_words(text: str) -> list[str]:
    """Normalize text to a whitespace-collapsed sequence of word tokens.

    Args:
        text: Input string.

    Returns:
        List of NFKC-normalized casefolded word/number tokens.
    """
    plain = unicodedata.normalize("NFKC", text).casefold()
    plain = re.sub(r"(?<=\d),(?=\d{3}\b)", "", plain)
    return WORD.findall(plain)


def _contains_phrase(haystack: list[str], needle: list[str]) -> bool:
    """Check whether needle word sequence appears consecutively in haystack words.

    Args:
        haystack: Word tokens of a stored field.
        needle: Word tokens of the query phrase.

    Returns:
        True when needle matches an exact consecutive slice of haystack.
    """
    span = len(needle)
    if span == 0 or span > len(haystack):
        return False
    return any(haystack[idx:idx + span] == needle for idx in range(len(haystack) - span + 1))


# Load all non-rejected records and aliases once so multi-mode search never re-queries SQLite.
def _load_visible(db: sqlite3.Connection) -> tuple[list[dict], dict[str, list[str]]]:
    """Load visible non-rejected records and owner aliases once per search.

    Args:
        db: Open brain.sqlite connection.

    Returns:
        Tuple of (visible_rows, aliases_by_idea_id).
    """
    aliases: dict[str, list[str]] = {}
    for idea_id, phrase in db.execute("SELECT idea_id, alias FROM aliases"):
        aliases.setdefault(idea_id, []).append(phrase)
    rows = [
        {
            "id": row[0], "source_id": row[1], "origin": row[2],
            "text": row[3], "project": row[4], "status": row[5], "sha256": row[6],
        }
        for row in db.execute(
            "SELECT id, source_id, origin, text, project, status, sha256 "
            "FROM ideas WHERE status != 'rejected' ORDER BY rowid"
        )
    ]
    return rows, aliases


# Match exact normalized words in exact consecutive order across text, project, aliases, and IDs.
def phrase_search(
    db: sqlite3.Connection,
    query: str,
    _visible: tuple[list[dict], dict[str, list[str]]] | None = None,
) -> list[dict]:
    """Search ideas for exact normalized word sequences in exact order.

    Args:
        db: The open database.
        query: Exact phrase or record ID to match.
        _visible: Optional preloaded (rows, aliases) tuple from _load_visible().

    Returns:
        Matching idea dicts tagged with match_type='phrase' and match_types=['phrase'].
    """
    if not isinstance(query, str):
        raise ValueError("query must be text")
    needle_raw = query.strip().casefold()
    q_words = _phrase_words(query)
    if not needle_raw or not q_words:
        return []
    rows, aliases = _visible if _visible is not None else _load_visible(db)
    hits: list[dict] = []
    for row in rows:
        id_match = needle_raw in (row["id"], row["source_id"])
        fields = [row["text"], row["project"], *aliases.get(row["id"], [])]
        if id_match or any(_contains_phrase(_phrase_words(field), q_words) for field in fields if field):
            hit = {key: row[key] for key in ("id", "source_id", "text", "project", "status")}
            hit["match_type"] = "phrase"
            hit["match_types"] = ["phrase"]
            hits.append(hit)
    return hits


# Match literal substrings and IDs in memory using the same exact-first order as knowledge_store.find().
def _literal_matches(rows: list[dict], aliases: dict[str, list[str]], query: str) -> list[dict]:
    """Return literal matches from preloaded visible rows with exact ID hits first.

    Args:
        rows: Preloaded visible rows from _load_visible().
        aliases: Preloaded aliases mapping from _load_visible().
        query: Raw search query string.

    Returns:
        List of hit dicts without match_type metadata.
    """
    needle = query.casefold()
    exact, partial = [], []
    for row in rows:
        hit = {key: row[key] for key in ("id", "source_id", "text", "project", "status")}
        row_aliases = aliases.get(row["id"], ())
        if needle in (row["id"], row["source_id"]):
            exact.append(hit)
        elif (any(needle in a.casefold() for a in row_aliases)
              or needle in row["text"].casefold()
              or needle in row["project"].casefold()):
            partial.append(hit)
    return exact + partial


# Literal + lexical keyword matching while keeping numbers and durations strict.
def keyword_search(
    db: sqlite3.Connection,
    query: str,
    _visible: tuple[list[dict], dict[str, list[str]]] | None = None,
) -> list[dict]:
    """Search ideas by literal text and lexical word/duration matching.

    Args:
        db: The open database.
        query: Keywords, duration, or record ID. Empty lists all visible records.
        _visible: Optional preloaded (rows, aliases) tuple from _load_visible().

    Returns:
        Matching idea dicts tagged with match_type='keyword' and match_types=['keyword'].
    """
    if not isinstance(query, str):
        raise ValueError("query must be text")
    rows, aliases = _visible if _visible is not None else _load_visible(db)
    all_rows = [{key: row[key] for key in ("id", "source_id", "text", "project", "status")} for row in rows]
    if not query.strip():
        return [{**hit, "match_type": "keyword", "match_types": ["keyword"]} for hit in all_rows]
    needle = query.strip().casefold()
    wanted = list(dict.fromkeys(terms(query)))
    has_strict = any(strict(term) for term in wanted)
    literal: list[dict] = []
    for hit in _literal_matches(rows, aliases, query):
        fields = [f"{hit['text']}\n{hit['project']}", *aliases.get(hit["id"], [])]
        id_match = needle in (hit["id"], hit["source_id"])
        if id_match or not has_strict or (wanted and any(score(wanted, terms(field)) is not None for field in fields)):
            literal.append({**hit, "match_type": "keyword", "match_types": ["keyword"]})
    seen = {hit["id"] for hit in literal}
    ranked: list[tuple[tuple[float, int, int], dict]] = []
    if wanted:
        for hit in all_rows:
            if hit["id"] in seen:
                continue
            fields = [f"{hit['text']}\n{hit['project']}", *aliases.get(hit["id"], [])]
            scores = [found for found in (score(wanted, terms(field)) for field in fields) if found]
            if scores:
                ranked.append((max(scores), {**hit, "match_type": "keyword", "match_types": ["keyword"]}))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
    return literal + [hit for _, hit in ranked]


# Last resort for hybrid: a labelled near miss is more useful than an empty page, but unrelated records are not.
def partial_matches(rows: list[dict], aliases: dict[str, list[str]], query: str) -> list[dict]:
    """Find records that share only some of the query's words.

    Args:
        rows: Preloaded visible rows from _load_visible().
        aliases: Preloaded aliases mapping from _load_visible().
        query: Raw search query string.

    Returns:
        Hits tagged 'partial' with their matched_words, records sharing rarer words first.
    """
    words: dict[str, str] = {}
    for word in _phrase_words(query):
        for term in terms(word):
            words.setdefault(term, word)
    wanted = list(dict.fromkeys(terms(query)))
    if len(wanted) < 2 or any(strict(term) for term in wanted):
        return []
    present = {row["id"]: set(terms("\n".join([row["text"], row["project"], *aliases.get(row["id"], [])]))) for row in rows}
    counts = {term: sum(term in found for found in present.values()) for term in wanted}
    ranked: list[tuple[float, dict]] = []
    for row in rows:
        matched = [term for term in wanted if term in present[row["id"]]]
        if not set(matched) - VAGUE or len(matched) * 3 < len(wanted):
            continue
        hit = {key: row[key] for key in ("id", "source_id", "text", "project", "status")}
        hit.update(match_type="partial", match_types=["partial"], matched_words=[words.get(term, term) for term in matched])
        ranked.append((sum(math.log(1 + len(rows) / counts[term]) for term in matched), hit))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [hit for _, hit in ranked]


# Collapse identical visible (origin, sha256) duplicates in hit order without altering brain.sqlite.
def group_duplicates(
    db: sqlite3.Connection,
    hits: list[dict],
    _visible: tuple[list[dict], dict[str, list[str]]] | None = None,
) -> list[dict]:
    """Collapse identical visible (origin, sha256) hits without modifying the DB.

    Args:
        db: The open database.
        hits: Ordered list of search hit dicts.
        _visible: Optional preloaded (rows, aliases) tuple from _load_visible().

    Returns:
        Collapsed hit list with duplicate_count and duplicate_ids attached when N > 1.
    """
    if not hits:
        return []
    rows = _visible[0] if _visible is not None else _load_visible(db)[0]
    meta = {row["id"]: (row["origin"], row["sha256"]) for row in rows}
    grouped: list[dict] = []
    by_key: dict[tuple[str, str], dict] = {}
    for hit in hits:
        key = meta.get(hit["id"]) or ("unknown", hit["id"])
        if key not in by_key:
            entry = dict(hit)
            if "match_types" in hit:
                entry["match_types"] = list(hit["match_types"])
            entry["_dup_ids"] = [hit["id"]]
            by_key[key] = entry
            grouped.append(entry)
        else:
            keeper = by_key[key]
            keeper["_dup_ids"].append(hit["id"])
            for mt in hit.get("match_types", ()):
                if mt not in keeper.setdefault("match_types", []):
                    keeper["match_types"].append(mt)
            if "score" in hit and ("score" not in keeper or hit["score"] > keeper["score"]):
                keeper["score"] = hit["score"]
    for entry in grouped:
        dup_ids = entry.pop("_dup_ids")
        if len(dup_ids) > 1:
            entry["duplicate_count"] = len(dup_ids)
            entry["duplicate_ids"] = dup_ids
    return grouped


# Merge phrase, keyword, and semantic hits with exact/phrase/keyword matches ranked before semantic-only.
def _merge_hybrid(phrase_hits: list[dict], keyword_hits: list[dict], semantic_hits: list[dict]) -> list[dict]:
    """Merge phrase, keyword, and semantic hits preserving exact/keyword priority.

    Args:
        phrase_hits: Ordered phrase_search() hits.
        keyword_hits: Ordered keyword_search() hits.
        semantic_hits: Ordered semantic_search() hits.

    Returns:
        Combined hit list with merged match_types and semantic scores preserved.
    """
    merged: list[dict] = []
    by_id: dict[str, dict] = {}
    for hit in phrase_hits + keyword_hits + semantic_hits:
        item_id = hit["id"]
        if item_id not in by_id:
            entry = dict(hit)
            entry["match_types"] = list(hit.get("match_types", []))
            by_id[item_id] = entry
            merged.append(entry)
        else:
            existing = by_id[item_id]
            for mt in hit.get("match_types", ()):
                if mt not in existing["match_types"]:
                    existing["match_types"].append(mt)
            if "score" in hit:
                existing["score"] = hit["score"]
    return merged


# Four-mode search entry point shared by Mac CLI, Mac web viewer, and Hermes.
def search(
    db: sqlite3.Connection,
    query: str,
    vector_db_path: Path | None = None,
    model_dir: Path | None = None,
    embedder: Callable[[list[str]], list[list[float]]] | None = None,
    mode: str = "hybrid",
    group: bool = True,
    partial: bool = False,
) -> list[dict]:
    """Search ideas using keyword, phrase, semantic, or hybrid mode.

    Args:
        db: The open database.
        query: Search text, record ID, or empty string.
        vector_db_path: Explicit path to the partition's vectors.sqlite file.
        model_dir: Local model directory passed to semantic_search().
        embedder: Optional embedding callable passed to semantic_search().
        mode: Search mode ('keyword', 'phrase', 'semantic', or 'hybrid').
        group: Whether to collapse identical visible (origin, sha256) duplicates.
        partial: Let an empty hybrid search return hits tagged 'partial'. Only for callers that show the label.

    Returns:
        Matching idea dicts ordered by relevance.
    """
    if mode not in VALID_MODES:
        raise ValueError(f"invalid search mode: {mode}")
    if not isinstance(query, str):
        raise ValueError("query must be text")
    if not query.strip() and mode in ("semantic", "phrase"):
        return []
    visible = _load_visible(db)
    if not query.strip():
        hits = keyword_search(db, query, _visible=visible)
        return group_duplicates(db, hits, _visible=visible) if group else hits
    if mode == "phrase":
        hits = phrase_search(db, query, _visible=visible)
    elif mode == "keyword":
        hits = keyword_search(db, query, _visible=visible)
    elif mode == "semantic":
        hits = (knowledge_vectors.semantic_search(db, vector_db_path, query, model_dir=model_dir, embedder=embedder)
                if vector_db_path is not None else [])
    else:
        p_hits = phrase_search(db, query, _visible=visible)
        k_hits = keyword_search(db, query, _visible=visible)
        s_hits = (knowledge_vectors.semantic_search(db, vector_db_path, query, model_dir=model_dir, embedder=embedder)
                  if vector_db_path is not None else [])
        hits = _merge_hybrid(p_hits, k_hits, s_hits)
        if partial and not hits:
            hits = partial_matches(*visible, query)
    return group_duplicates(db, hits, _visible=visible) if group else hits
