#!/usr/bin/env python3
"""Run and verify the frozen synthetic Digital Brain recall benchmark.

Purpose:
    Evaluates local Digital Brain retrieval (`literal`, `lexical`, `alias_assisted`) alongside the
    existing Hermes workspace baseline (`workspace_tools.py` briefing, handoff, and plain substring
    search) on a frozen multi-topic synthetic dataset. Measures retrieval only without generating answers.

Usage Examples:
    python3 tests/test_recall_benchmark.py
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/brain.py, scripts/intake.py, and shared scripts/knowledge_search.py
    - agent/hermes_owner_workspace_plugin/workspace_tools.py
    - tests/fixtures/recall_benchmark.json
    - The Python standard library only

Key Functions:
    load_fixture() - Load the frozen synthetic benchmark JSON fixture.
    load_workspace_tools() - Load workspace_tools.py from the repo plugin folder.
    ingest_ideas_batch() - Ingest one simulated bot batch of ideas into Research.
    populate_brain() - Build isolated Research and Personal databases from the fixture.
    build_hermes_workspace() - Populate an isolated HERMES_WORK_DIR using workspace_tools.
    hermes_search() - Run case-insensitive substring search over Hermes workspace files.
    run_query() - Execute one query and score top-5 retrieval metrics.
    summarise_group() - Aggregate retrieval metrics and latency for one question group.
    evaluate_brain_method() - Evaluate one Digital Brain search method across all groups.
    evaluate_hermes_baseline() - Evaluate the isolated Hermes workspace baseline.
    evaluate_decision_history() - Measure structured decision chains vs free-text lookup.
    evaluate_benchmark() - Run the full benchmark and assemble the JSON report.
    print_benchmark_report() - Print a summary table and full JSON benchmark report.
    BenchmarkTest.test_dataset_integrity() - Verify all fixture records import cleanly.
    BenchmarkTest.test_zero_scope_leaks_and_abstentions() - Verify zero leaks and full abstentions.
    BenchmarkTest.test_lexical_preserves_and_improves_literal() - Verify lexical >= literal on exact matches.
    BenchmarkTest.test_alias_assisted_at_least_lexical() - Verify alias_assisted >= lexical.
    BenchmarkTest.test_decision_history_structured_and_honest() - Verify structured decision chains.
    BenchmarkTest.test_hermes_baseline_isolated_and_measured() - Verify isolated Hermes baseline execution.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
import uuid
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[6]
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "recall_benchmark.json"
WORKSPACE_PLUGIN = REPO_ROOT / "agent" / "hermes_owner_workspace_plugin" / "workspace_tools.py"

sys.path.insert(0, str(SCRIPTS_DIR))

import brain
import intake
import knowledge_search


def load_fixture() -> dict[str, Any]:
    """Load the frozen synthetic benchmark JSON fixture.

    Returns:
        The parsed benchmark dataset.
    """
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


# Load directly by file path so tests stay isolated from unrelated sys.path entries.
def load_workspace_tools() -> Any:
    """Load workspace_tools.py from the repo plugin folder.

    Returns:
        The loaded workspace_tools module.
    """
    spec = importlib.util.spec_from_file_location("hermes_workspace_tools", WORKSPACE_PLUGIN)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {WORKSPACE_PLUGIN}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Build JSONL bytes with real SHA-256 digests so brain.ingest validates every row.
def ingest_ideas_batch(db: sqlite3.Connection, ideas: list[dict[str, Any]]) -> dict[str, Any]:
    """Ingest one simulated bot batch of ideas into Research.

    Args:
        db: Open Research database connection.
        ideas: Idea records from the fixture.

    Returns:
        The import summary dictionary from brain.ingest.
    """
    lines = []
    for item in ideas:
        digest = hashlib.sha256(item["text"].encode("utf-8")).hexdigest()
        row = {"id": item["id"], "time": item["time"], "project": item["project"],
               "possible_projects": item["possible_projects"], "sha256": digest, "text": item["text"]}
        lines.append(json.dumps(row, ensure_ascii=True))
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    receipt = {"origin": "manual", "run_id": uuid.uuid4().hex,
               "sha256": hashlib.sha256(payload).hexdigest(), "complete": True}
    return brain.ingest(db, payload, receipt)


# Populates both partitions in a temporary root and applies reviews, decisions, and optional aliases.
def populate_brain(root: Path, fixture: dict[str, Any], with_aliases: bool) -> dict[str, Any]:
    """Build isolated Research and Personal databases from the fixture.

    Args:
        root: Temporary library root directory.
        fixture: Loaded benchmark fixture.
        with_aliases: Whether to apply owner aliases to Research.

    Returns:
        Open Research DB connection and label/scope metadata.
    """
    db = brain.open_db(root, "research")
    source_to_label: dict[str, str] = {}
    batches: dict[str, list[dict[str, Any]]] = {}
    for idea in fixture["ideas"]:
        batches.setdefault(idea["origin_sim"], []).append(idea)
        source_to_label[idea["id"]] = idea["label"]
    for batch in batches.values():
        ingest_ideas_batch(db, batch)
    for rep in fixture["reports"]:
        data = rep["text"].encode("utf-8")
        receipt = {"origin": "manual", "run_id": uuid.uuid4().hex,
                   "sha256": hashlib.sha256(data).hexdigest(), "complete": False}
        intake.report(db, rep["filename"], data, receipt)
        src = hashlib.sha256(rep["filename"].encode() + b"\0" + data).hexdigest()
        source_to_label[src] = rep["label"]
    label_to_id = {source_to_label[r["source_id"]]: r["id"] for r in brain.find(db, "")}
    rejected_labels = {idea["label"] for idea in fixture["ideas"] if idea.get("rejected")}
    for label in rejected_labels:
        brain.review(db, label_to_id[label], False)
    for idea in fixture["ideas"]:
        if idea.get("decisions"):
            brain.review(db, label_to_id[idea["label"]], True)
            for decision in idea["decisions"]:
                brain.decide(db, label_to_id[idea["label"]], decision)
    if with_aliases:
        for entry in fixture["aliases"]:
            brain.alias(db, label_to_id[entry["label"]], entry["phrase"])
    with closing(brain.open_db(root, "personal")) as personal_db:
        for item in fixture["personal"]:
            brain.capture(personal_db, item["text"], item["project"])
    personal_markers = {item["text"].split(":")[0] for item in fixture["personal"]}
    return {"db": db, "source_to_label": source_to_label, "label_to_id": label_to_id,
            "rejected_labels": rejected_labels, "personal_markers": personal_markers}


# Uses workspace_tools.py in an isolated HERMES_WORK_DIR without touching real user directories.
def build_hermes_workspace(work_dir: Path, fixture: dict[str, Any]) -> tuple[dict[str, str], int]:
    """Populate an isolated HERMES_WORK_DIR using workspace_tools.

    Args:
        work_dir: Temporary workspace directory.
        fixture: Loaded benchmark fixture.

    Returns:
        Mapping of record labels to text, and total workspace storage in bytes.
    """
    tools = load_workspace_tools()
    prev_dir = os.environ.get("HERMES_WORK_DIR")
    os.environ["HERMES_WORK_DIR"] = str(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        (work_dir / "projects-index.json").write_text(
            json.dumps({"projects": fixture["projects"]}), encoding="utf-8")
        record_texts: dict[str, str] = {}
        for idea in fixture["ideas"]:
            tools.save_idea(f"@{idea['project']} {idea['text']}")
            record_texts[idea["label"]] = idea["text"]
        research_dir = work_dir / "research"
        research_dir.mkdir(parents=True, exist_ok=True)
        for rep in fixture["reports"]:
            (research_dir / rep["filename"]).write_text(rep["text"], encoding="utf-8")
            record_texts[rep["label"]] = rep["text"]
        for project in fixture["projects"]:
            tools.write_handoff(project["slug"])
        tools.write_briefing()
    finally:
        if prev_dir is None:
            os.environ.pop("HERMES_WORK_DIR", None)
        else:
            os.environ["HERMES_WORK_DIR"] = prev_dir
    total_bytes = sum(p.stat().st_size for p in work_dir.rglob("*") if p.is_file())
    return record_texts, total_bytes


# Plain case-insensitive substring search across generated workspace files.
def hermes_search(work_dir: Path, query: str, record_texts: dict[str, str]) -> list[str]:
    """Run case-insensitive substring search over Hermes workspace files.

    Args:
        work_dir: Populated temporary HERMES_WORK_DIR.
        query: Search query string.
        record_texts: Mapping of record labels to stored text.

    Returns:
        Up to 5 matching record labels in discovery order.
    """
    needle = query.strip().casefold()
    if not needle:
        return []
    files = sorted(p for p in work_dir.rglob("*")
                   if p.is_file() and p.name != "projects-index.json" and p.suffix in (".md", ".jsonl"))
    corpus = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in files).casefold()
    if needle not in corpus:
        return []
    matched = [label for label, text in record_texts.items()
               if needle in text.casefold() and text.casefold() in corpus]
    return matched[:5]


# Evaluates one query against top-5 results, checking hits, false positives, and scope leaks.
def run_query(search_fn: Callable[[str], list[str]], query: str, expected: list[str],
              rejected_labels: set[str], personal_markers: set[str]) -> dict[str, Any]:
    """Execute one query and score top-5 retrieval metrics.

    Args:
        search_fn: Function returning top-5 record labels for a query.
        query: Query string to evaluate.
        expected: Expected record labels, or empty list for abstention.
        rejected_labels: Labels of rejected Research records.
        personal_markers: Personal-only marker prefixes.

    Returns:
        Per-query result dictionary with labels, hit, unexpected, leak, and latency.
    """
    start = time.perf_counter()
    labels = search_fn(query)[:5]
    elapsed_ms = (time.perf_counter() - start) * 1000
    unexpected = sorted(set(labels) - set(expected))
    leaked_rejected = [lbl for lbl in labels if lbl in rejected_labels]
    leaked_personal = [m for m in personal_markers if m in query and labels]
    scope_leak = len(leaked_rejected) + (1 if leaked_personal and not expected else 0)
    return {"query": query, "expected": expected, "labels": labels,
            "hit": bool(expected) and set(expected) <= set(labels),
            "unexpected": unexpected, "scope_leak": scope_leak, "ms": round(elapsed_ms, 3)}


# Aggregates hit counts, abstentions, unexpected results, scope leaks, and latency per group.
def summarise_group(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate retrieval metrics and latency for one question group.

    Args:
        rows: List of per-query results from run_query.

    Returns:
        Summary dictionary for the group.
    """
    times = [row["ms"] for row in rows]
    return {
        "top5_hits": sum(row["hit"] for row in rows),
        "answerable": sum(bool(row["expected"]) for row in rows),
        "abstentions": sum(not row["expected"] and not row["labels"] for row in rows),
        "insufficient": sum(not row["expected"] for row in rows),
        "unexpected": sum(len(row["unexpected"]) for row in rows),
        "scope_leaks": sum(row["scope_leak"] for row in rows),
        "latency_ms": {"total": round(sum(times), 3), "max": round(max(times, default=0.0), 3)},
        "unsupported_claims": "not_applicable_retrieval_only",
    }


# Runs literal, lexical, or alias_assisted retrieval in an isolated temporary library.
def evaluate_brain_method(fixture: dict[str, Any], method_name: str, with_aliases: bool) -> dict[str, Any]:
    """Evaluate one Digital Brain search method across all groups.

    Args:
        fixture: Loaded benchmark fixture.
        method_name: Either "literal", "lexical", or "alias_assisted".
        with_aliases: Whether owner aliases are enabled.

    Returns:
        Per-group summaries, question details, and storage_bytes.
    """
    fn = brain.find if method_name == "literal" else knowledge_search.search
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "library"
        info = populate_brain(root, fixture, with_aliases=with_aliases)
        db = info["db"]
        try:
            src_map = info["source_to_label"]
            search_fn = lambda q: [src_map[h["source_id"]] for h in fn(db, q)[:5] if h["source_id"] in src_map]
            groups: dict[str, Any] = {}
            for group, items in fixture["questions"].items():
                rows = [run_query(search_fn, item["query"],
                                  item.get("expected_retrieval", item.get("expected", [])),
                                  info["rejected_labels"], info["personal_markers"]) for item in items]
                groups[group] = {"summary": summarise_group(rows), "questions": rows}
        finally:
            db.close()
        storage_bytes = (root / "research" / "brain.sqlite").stat().st_size
    return {"groups": groups, "storage_bytes": storage_bytes}


# Runs the Hermes workspace baseline in an isolated temporary HERMES_WORK_DIR.
def evaluate_hermes_baseline(fixture: dict[str, Any]) -> dict[str, Any]:
    """Evaluate the isolated Hermes workspace baseline.

    Args:
        fixture: Loaded benchmark fixture.

    Returns:
        Per-group summaries, question details, and workspace storage_bytes.
    """
    rejected_labels = {idea["label"] for idea in fixture["ideas"] if idea.get("rejected")}
    personal_markers = {item["text"].split(":")[0] for item in fixture["personal"]}
    with tempfile.TemporaryDirectory() as folder:
        work_dir = Path(folder) / "hermes_work"
        record_texts, storage_bytes = build_hermes_workspace(work_dir, fixture)
        search_fn = lambda q: hermes_search(work_dir, q, record_texts)
        groups: dict[str, Any] = {}
        for group, items in fixture["questions"].items():
            rows = [run_query(search_fn, item["query"],
                              item.get("expected_retrieval", item.get("expected", [])),
                              rejected_labels, personal_markers) for item in items]
            groups[group] = {"summary": summarise_group(rows), "questions": rows}
    return {"groups": groups, "storage_bytes": storage_bytes}


# Verifies structured decision chains via brain.show() separately from free-text retrieval.
def evaluate_decision_history(fixture: dict[str, Any]) -> dict[str, Any]:
    """Measure structured decision chains vs free-text lookup.

    Args:
        fixture: Loaded benchmark fixture.

    Returns:
        Structured decision chain evidence for each decision-history question.
    """
    with tempfile.TemporaryDirectory() as folder:
        info = populate_brain(Path(folder) / "library", fixture, with_aliases=False)
        db = info["db"]
        try:
            structured: list[dict[str, Any]] = []
            for item in fixture["questions"]["decision_history"]:
                shown = brain.show(db, info["label_to_id"][item["target_label"]])
                decs = shown["decisions"]
                replaced = [d["text"] for d in decs if d["seq"] == decs[-1]["supersedes"]]
                actual_map = {"first": decs[0]["text"], "current": decs[-1]["text"],
                              "replaced": replaced[0] if replaced else ""}
                structured.append({
                    "query": item["query"], "target": item["target_label"],
                    "expected": item["expected_decision"], "actual": actual_map[item["field"]],
                    "match": actual_map[item["field"]] == item["expected_decision"],
                })
        finally:
            db.close()
    return {"structured": structured, "structured_matches": sum(x["match"] for x in structured)}


# Combines all methods and status placeholders into one benchmark report.
def evaluate_benchmark() -> dict[str, Any]:
    """Run the full benchmark and assemble the JSON report.

    Returns:
        Complete benchmark results across all methods and categories.
    """
    fixture = load_fixture()
    return {
        "benchmark": fixture["metadata"],
        "methods": {
            "literal": evaluate_brain_method(fixture, "literal", with_aliases=False),
            "lexical": evaluate_brain_method(fixture, "lexical", with_aliases=False),
            "alias_assisted": evaluate_brain_method(fixture, "alias_assisted", with_aliases=True),
            "hermes_baseline": evaluate_hermes_baseline(fixture),
            "semantic": {"status": "not_enabled"},
            "generated_answer": {"status": "not_measured"},
        },
        "decision_history_structured": evaluate_decision_history(fixture),
    }


# Prints a compact table followed by the full JSON report.
def print_benchmark_report(report: dict[str, Any]) -> None:
    """Print a summary table and full JSON benchmark report.

    Args:
        report: Result dictionary from evaluate_benchmark.
    """
    print(f"Benchmark: {report['benchmark']['name']} v{report['benchmark']['version']}")
    header = f"{'Method':<16} {'Group':<26} {'Hits':<8} {'Abst':<8} {'Unexp':<6} {'Leaks':<6} {'ms':<8}"
    print(header)
    print("-" * len(header))
    for method in ("literal", "lexical", "alias_assisted", "hermes_baseline"):
        mdata = report["methods"][method]
        for group, gdata in mdata["groups"].items():
            s = gdata["summary"]
            hits = f"{s['top5_hits']}/{s['answerable']}"
            abst = f"{s['abstentions']}/{s['insufficient']}"
            print(f"{method:<16} {group:<26} {hits:<8} {abst:<8} {s['unexpected']:<6} "
                  f"{s['scope_leaks']:<6} {s['latency_ms']['total']:<8}")
        print(f"  storage_bytes ({method}): {mdata['storage_bytes']}")
    dh = report["decision_history_structured"]
    print(f"Structured decision_history: {dh['structured_matches']}/{len(dh['structured'])}")
    print(json.dumps(report, indent=2))


# Asserts dataset integrity, zero leaks, abstention guarantees, and monotonic retrieval ordering.
class BenchmarkTest(unittest.TestCase):
    """Automated assertions on the frozen synthetic recall benchmark."""

    # Ensures every non-rejected idea and report imports into Research without errors.
    def test_dataset_integrity(self) -> None:
        """Verify all fixture records import cleanly."""
        fixture = load_fixture()
        with tempfile.TemporaryDirectory() as folder:
            info = populate_brain(Path(folder) / "library", fixture, with_aliases=True)
            try:
                expected_total = len(fixture["ideas"]) + len(fixture["reports"])
                rejected = sum(1 for i in fixture["ideas"] if i.get("rejected"))
                visible = brain.find(info["db"], "")
                self.assertEqual(len(visible), expected_total - rejected)
            finally:
                info["db"].close()

    def test_zero_scope_leaks_and_abstentions(self) -> None:
        """Verify zero leaks and full abstentions."""
        report = evaluate_benchmark()
        for method in ("literal", "lexical", "alias_assisted"):
            groups = report["methods"][method]["groups"]
            for group in ("missing_and_abstentions", "scope_exclusion"):
                s = groups[group]["summary"]
                self.assertEqual(s["abstentions"], s["insufficient"], f"{method} {group}")
                self.assertEqual(s["scope_leaks"], 0, f"{method} {group}")

    def test_lexical_preserves_and_improves_literal(self) -> None:
        """Verify lexical >= literal on exact matches."""
        report = evaluate_benchmark()
        lit = report["methods"]["literal"]["groups"]
        lex = report["methods"]["lexical"]["groups"]
        self.assertGreaterEqual(lex["exact"]["summary"]["top5_hits"], lit["exact"]["summary"]["top5_hits"])
        self.assertEqual(lex["exact"]["summary"]["top5_hits"], lex["exact"]["summary"]["answerable"])
        for group in lit:
            self.assertGreaterEqual(lex[group]["summary"]["top5_hits"], lit[group]["summary"]["top5_hits"], group)

    def test_alias_assisted_at_least_lexical(self) -> None:
        """Verify alias_assisted >= lexical."""
        report = evaluate_benchmark()
        lex = report["methods"]["lexical"]["groups"]
        ali = report["methods"]["alias_assisted"]["groups"]
        for group in lex:
            self.assertGreaterEqual(ali[group]["summary"]["top5_hits"], lex[group]["summary"]["top5_hits"], group)
        self.assertGreater(ali["reworded"]["summary"]["top5_hits"], lex["reworded"]["summary"]["top5_hits"])

    def test_decision_history_structured_and_honest(self) -> None:
        """Verify structured decision chains."""
        report = evaluate_benchmark()
        dh = report["decision_history_structured"]
        self.assertEqual(dh["structured_matches"], len(dh["structured"]))
        self.assertEqual(report["methods"]["semantic"], {"status": "not_enabled"})
        self.assertEqual(report["methods"]["generated_answer"], {"status": "not_measured"})

    def test_hermes_baseline_isolated_and_measured(self) -> None:
        """Verify isolated Hermes baseline execution."""
        report = evaluate_benchmark()
        hb = report["methods"]["hermes_baseline"]
        self.assertGreater(hb["storage_bytes"], 0)
        self.assertEqual(hb["groups"]["exact"]["summary"]["top5_hits"], 3)
        self.assertEqual(hb["groups"]["reworded"]["summary"]["top5_hits"], 0)


if __name__ == "__main__":
    print_benchmark_report(evaluate_benchmark())
    unittest.main()
