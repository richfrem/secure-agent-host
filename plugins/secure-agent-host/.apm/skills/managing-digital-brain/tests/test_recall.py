"""Test lexical recall and measure it against the fictional baseline.

Purpose:
    Checks recall.search on real temporary stores, and measures literal and lexical lookup on the bundled
    fixtures. It measures retrieval only: it generates no answers, and an empty result is not a judged answer.
    The fixtures have no owner aliases, so alias recall is tested but not part of the measurement.

Usage Examples:
    python3 tests/test_recall.py    (print the measurement, then run the tests)
    python3 -m unittest discover -s tests

Key Input Dependencies:
    - scripts/brain.py and shared scripts/knowledge_search.py
    - tests/fixtures/ideas.jsonl and receipt.json
    - The Python standard library only

Key Functions:
    lookup() - Time one query with one method.
    summarise() - Total the results of one group.
    history() - Collect decision evidence and free-text results.
    evaluate() - Measure both methods on the fixtures.
    print_report() - Print the measurement.
    RecallTest.setUp() - Open an empty temporary library.
    RecallTest.add() - Capture one idea.
    RecallTest.ids() - Search and return library IDs.
    RecallTest.test_inflections() - Check word forms.
    RecallTest.test_durations() - Check equivalent time units.
    RecallTest.test_ranking() - Check phrase ranking.
    RecallTest.test_negatives() - Check that weak matches are left out.
    RecallTest.test_strict_terms() - Check numbers and negations.
    RecallTest.test_literal_results_are_preserved() - Check the drop-in behaviour.
    RecallTest.test_rejected_ideas() - Check rejected exclusion.
    RecallTest.test_aliases() - Check owner aliases.
    RecallTest.test_partitions() - Check partition separation.
    RecallTest.test_history() - Check that decisions stay structured evidence.
    RecallTest.test_fixture_evaluation() - Check the measurement.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import brain
import knowledge_search

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LABELS = {"000000000001": "A", "000000000002": "B"}
METHODS = {"literal": brain.find, "lexical": knowledge_search.keyword_search}
QUESTIONS = {
    "exact": (("breakfast", "A"), ("offline playback", "B"), ("overnight reading", "A"),
              ("five-minute sample", "B")),
    "reworded": (("morning listening", "A"), ("disconnected audio", "B"), ("previous night’s articles", "A"),
                 ("300 seconds", "B")),
    "across": (("Which idea and trial concern audio?", "AB"), ("Did two independent bots verify the trial?", ""),
               ("Which record mentions a meal?", "A"), ("Does the trial prove the idea works on a walk?", "")),
    "missing": (("Battery cost?", ""), ("Who approved publishing?", ""), ("Did ten minutes work?", ""),
                ("Is there conflicting trial evidence?", "")),
}
HISTORY = ("Decision before review?", "First decision?", "Current decision?", "What did it replace?")


# The expected labels are used only for marking, never passed to a search.
def lookup(db: sqlite3.Connection, method: str, query: str, expected: str) -> dict:
    """Time one query with one method.

    Args:
        db: The fixture database.
        method: A key of METHODS.
        query: The question exactly as written.
        expected: Labels of the expected records, or empty.

    Returns:
        The top five IDs, marking and elapsed milliseconds.
    """
    start = time.perf_counter()
    hits = METHODS[method](db, query)[:5]
    elapsed = (time.perf_counter() - start) * 1000
    labels = [LABELS[hit["source_id"]] for hit in hits]
    return {"query": query, "expected": expected, "labels": labels, "ids": [hit["id"] for hit in hits],
            "unexpected": sorted(set(labels) - set(expected)),
            "hit": bool(expected) and set(expected) <= set(labels), "ms": elapsed}


def summarise(rows: list[dict]) -> dict:
    """Total the results of one group.

    Args:
        rows: Results from lookup.

    Returns:
        Hit, abstention, unexpected ID and time totals.
    """
    return {"top5_hits": sum(row["hit"] for row in rows),
            "answerable": sum(bool(row["expected"]) for row in rows),
            "abstentions": sum(not row["expected"] and not row["labels"] for row in rows),
            "insufficient": sum(not row["expected"] for row in rows),
            "unexpected": sum(len(row["unexpected"]) for row in rows),
            "ms": round(sum(row["ms"] for row in rows), 3)}


# History answers come from show(); free-text lookup is recorded beside it and not credited with them.
def history(db: sqlite3.Connection) -> dict:
    """Collect decision evidence and free-text results.

    Args:
        db: The fixture database.

    Returns:
        Structured decision evidence and search results before and after the decisions.
    """
    key = next(hit["id"] for hit in brain.find(db, "") if hit["source_id"] == "000000000002")
    before = brain.show(db, key)["decisions"]
    free = {"before": {name: [lookup(db, name, query, "") for query in HISTORY] for name in METHODS}}
    brain.review(db, key, True)
    brain.decide(db, key, "Try ten minutes")
    brain.decide(db, key, "Pause until Friday")
    after = brain.show(db, key)["decisions"]
    replaced = [item["text"] for item in after if item["seq"] == after[-1]["supersedes"]]
    free["after"] = {name: [lookup(db, name, query, "B") for query in HISTORY] for name in METHODS}
    return {"structured": {"before_review": before, "first": after[0]["text"], "current": after[-1]["text"],
                           "replaced": replaced}, "free_text": free}


# A fresh store per run keeps the measurement repeatable.
def evaluate() -> dict:
    """Measure both methods on the fixtures.

    Returns:
        Per-method results for each group, and the history evidence.
    """
    with tempfile.TemporaryDirectory() as folder:
        with closing(brain.open_db(Path(folder) / "library", "research")) as db:
            receipt = json.loads((FIXTURES / "receipt.json").read_text(encoding="utf-8"))
            if brain.ingest(db, (FIXTURES / "ideas.jsonl").read_bytes(), receipt)["imported"] != len(LABELS):
                raise ValueError("fixtures did not import completely")
            results = {}
            for method in METHODS:
                results[method] = {}
                for group, questions in QUESTIONS.items():
                    rows = [lookup(db, method, query, expected) for query, expected in questions]
                    results[method][group] = {"summary": summarise(rows), "questions": rows}
            return {"retrieval": results, "history": history(db), "owner_aliases": "not measured"}


def print_report(report: dict) -> None:
    """Print the measurement.

    Args:
        report: The result of evaluate.
    """
    for method, groups in report["retrieval"].items():
        for group, result in groups.items():
            print(method, group, json.dumps(result["summary"]))
    print(json.dumps(report, indent=2))


# Every test uses a real SQLite store holding text unrelated to the fixtures.
class RecallTest(unittest.TestCase):
    """Behaviour of recall.search."""

    def setUp(self) -> None:
        """Open an empty temporary library."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "library"
        self.db = brain.open_db(self.root, "research")
        self.addCleanup(self.db.close)

    def add(self, text: str) -> str:
        """Capture one idea.

        Args:
            text: The idea.

        Returns:
            Its library ID.
        """
        return brain.capture(self.db, text)

    def ids(self, query: str) -> list[str]:
        """Search and return library IDs.

        Args:
            query: The search text.

        Returns:
            IDs in result order.
        """
        return [hit["id"] for hit in knowledge_search.search(self.db, query)]

    def test_inflections(self) -> None:
        """Check word forms."""
        key = self.add("Water the seedlings before pruning roses")
        for query in ("pruned rose", "watering seedling", "roses, watered"):
            self.assertEqual(self.ids(query), [key], query)

    def test_durations(self) -> None:
        """Check equivalent time units."""
        tea = self.add("Steep the cold brew for two hours")
        walk = self.add("Stretch for twenty-five minutes")
        self.assertEqual(self.ids("120 minutes"), [tea])
        self.assertEqual(self.ids("7,200 seconds"), [tea])
        self.assertEqual(self.ids("1500 seconds"), [walk])
        self.assertEqual(self.ids("120 seconds"), [])

    def test_ranking(self) -> None:
        """Check phrase ranking."""
        loose = self.add("The shed beside the garden needs paint")
        close = self.add("Paint garden shed doors")
        self.assertEqual(self.ids("painting garden sheds"), [close, loose])

    def test_negatives(self) -> None:
        """Check that weak matches are left out."""
        self.add("Repair the bicycle chain on Sunday")
        for query in ("bicycle insurance", "repair kayak paddle", "submarine", "the of and"):
            self.assertEqual(self.ids(query), [], query)

    def test_strict_terms(self) -> None:
        """Check numbers and negations."""
        key = self.add("Boil the eggs for six minutes")
        self.assertEqual(self.ids("boiled egg 360 seconds"), [key])
        self.assertEqual(self.ids("boiled egg ten minutes"), [])
        self.assertEqual(self.ids("never boil eggs"), [])

    # Literal results must remain the unchanged start of every result list.
    def test_literal_results_are_preserved(self) -> None:
        """Check the drop-in behaviour."""
        first = self.add("Catalogue the stamp albums")
        second = self.add(f"Note about record {first}")
        for query in ("", "  ", "stamp", "alb", first, "cataloguing albums"):
            literal = brain.find(self.db, query)
            hits = knowledge_search.search(self.db, query)
            self.assertEqual([h["id"] for h in hits[:len(literal)]], [h["id"] for h in literal], query)
        self.assertEqual(self.ids(first), [first, second])
        self.assertEqual(self.ids(""), [first, second])
        with self.assertRaises(ValueError):
            knowledge_search.search(self.db, None)

    def test_rejected_ideas(self) -> None:
        """Check rejected exclusion."""
        key = self.add("Collect autumn leaves")
        brain.review(self.db, key, False)
        for query in ("", key, "collecting leaves"):
            self.assertEqual(self.ids(query), [], query)

    def test_aliases(self) -> None:
        """Check owner aliases."""
        key = self.add("Check the spreadsheet totals")
        brain.alias(self.db, key, "quarterly budget reviews")
        hits = knowledge_search.search(self.db, "reviewing budgets")
        self.assertEqual([hit["id"] for hit in hits], [key])
        self.assertEqual(set(hits[0]), {"id", "source_id", "text", "project", "status", "match_type", "match_types"})

    def test_partitions(self) -> None:
        """Check partition separation."""
        self.add("Sketch lighthouse designs")
        with closing(brain.open_db(self.root, "personal")) as personal:
            self.assertEqual(knowledge_search.search(personal, "sketching lighthouses"), [])

    def test_history(self) -> None:
        """Check that decisions stay structured evidence."""
        key = self.add("Trial a window herb box")
        brain.decide(self.db, key, "Begin with basil")
        brain.decide(self.db, key, "Switch to parsley")
        decisions = brain.show(self.db, key)["decisions"]
        self.assertEqual([item["text"] for item in decisions], ["Begin with basil", "Switch to parsley"])
        self.assertEqual(decisions[1]["supersedes"], decisions[0]["seq"])
        self.assertEqual(self.ids("parsley"), [])
        self.assertEqual(self.ids("herb boxes"), [key])

    # Only guarantees are asserted; reworded recall is reported as measured.
    def test_fixture_evaluation(self) -> None:
        """Check the measurement."""
        report = evaluate()
        literal, lexical = report["retrieval"]["literal"], report["retrieval"]["lexical"]
        self.assertEqual(lexical["exact"]["summary"]["top5_hits"], 4)
        for group in QUESTIONS:
            self.assertGreaterEqual(lexical[group]["summary"]["top5_hits"], literal[group]["summary"]["top5_hits"])
        self.assertEqual(lexical["missing"]["summary"]["abstentions"], 4)
        self.assertEqual(report["history"]["structured"], {
            "before_review": [], "first": "Try ten minutes", "current": "Pause until Friday",
            "replaced": ["Try ten minutes"]})


if __name__ == "__main__":
    print_report(evaluate())
    unittest.main()
