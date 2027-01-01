"""Exercise the fictional knowledge pilot.

Purpose:
    Check local capture, separation, replay and owner decisions.
Usage Examples:
    python3 -m unittest discover -s tests
Key Input Dependencies:
    Python sqlite3 and the two public fixtures.
Key Functions:
    Pilot.setUp() - Open disposable databases.
    Pilot.test_capture() - Check persistence and lookup.
    Pilot.test_import() - Check isolation and replay.
    Pilot.test_mismatch() - Reject changed bytes and false origin.
    Pilot.test_conflict() - Preserve original words.
    Pilot.test_review() - Check owner decisions and rejection.
    Pilot.test_rollback() - Interrupt an import and retry.
    Pilot.test_swapped() - Reject a swapped database.
    Pilot.test_bad_row() - Reject an unsafe row.
    Pilot.test_page() - Verify safe local display.
    Pilot.test_path() - Reject path tricks.
    Pilot.test_max_text_boundary() - Verify 10,001 and 100,000 char ideas pass and 100,001 fails.
    Pilot.test_receipt_end_to_end_and_idempotency() - Exercise workspace_tools to load_receipt idempotently.
    Pilot.test_receipt_catches_tampered_file_and_skips_conflicts() - Catch tampered files and skip conflicts.
    Pilot.test_same_origin_duplicate_suppressed() - Suppress same-origin duplicate text under a new source ID.
    Pilot.test_different_origin_duplicates_preserved() - Preserve identical text across distinct origins.
    Pilot.test_dedupe_keeps_canonical_and_hides_duplicates() - Keep accepted or annotated copy and hide duplicates.
    Pilot.test_installed_copy_finds_the_project() - Find the project from any depth, and stop without it.
"""
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1]
REPO = SKILL.parents[4]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(REPO / "agent/hermes_owner_workspace_plugin"))
sys.path.insert(0, str(SKILL.parent / "exporting-and-backing-up-hermes/scripts"))
import brain
import hermes_workspace_sync as sync
import intake
import knowledge
import knowledge_store
import workspace_tools


# Each test owns both partitions, created in an empty temporary directory.
class Pilot(unittest.TestCase):
    """Use only fictional records and fresh stores."""

    def setUp(self) -> None:
        """Share fixtures but no state across tests."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.personal = brain.open_db(self.root, "personal")
        self.research = brain.open_db(self.root, "research")
        self.addCleanup(self.personal.close)
        self.addCleanup(self.research.close)
        self.payload = (SKILL / "tests/fixtures/ideas.jsonl").read_bytes()
        self.receipt = json.loads((SKILL / "tests/fixtures/receipt.json").read_text())

    def test_installed_copy_finds_the_project(self) -> None:
        """Find the project from the source and from an APM copy, and stop when there is none."""
        with mock.patch.dict(os.environ, {"SECURE_AGENT_HOST": ""}):
            for folder in (SKILL, REPO / ".claude/skills/managing-digital-brain"):
                self.assertEqual(brain.project_scripts(folder / "scripts/brain.py"), REPO / "scripts")
            with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as stop:
                brain.project_scripts(self.root.resolve() / "brain.py")
        self.assertEqual(stop.exception.code, 3)

    def test_capture(self) -> None:
        """Persist exact words and handle literal characters."""
        key = brain.capture(self.personal, "Blue café 100%")
        self.personal.close()
        db = brain.open_db(self.root, "personal")
        self.addCleanup(db.close)
        self.assertEqual(brain.show(db, key)["text"], "Blue café 100%")
        self.assertEqual(brain.find(db, "CAFÉ")[0]["id"], key)
        self.assertEqual(brain.find(db, "_"), [])
        self.assertEqual(brain.find(self.research, "Blue"), [])

    def test_import(self) -> None:
        """An import is Research-only and replay is harmless."""
        with self.assertRaises(ValueError):
            brain.ingest(self.personal, self.payload, self.receipt)
        self.assertEqual(brain.ingest(self.research, self.payload, self.receipt)["imported"], 2)
        self.assertEqual(brain.ingest(self.research, self.payload, self.receipt)["unchanged"], 2)
        self.assertEqual(len(brain.find(self.research, "briefing")), 2)
        self.assertFalse(brain.find(self.personal, "breakfast"))

    def test_mismatch(self) -> None:
        """Never accept a digest mismatch or self-selected origin."""
        for field in ("origin", "sha256"):
            with self.assertRaises(ValueError):
                brain.ingest(self.research, self.payload, {**self.receipt, field: "other"})
        self.assertFalse(brain.find(self.research, "briefing"))

    # A new valid digest still cannot supersede an existing source ID.
    def test_conflict(self) -> None:
        """A new run cannot rewrite a previously imported ID."""
        brain.ingest(self.research, self.payload, self.receipt)
        row = json.loads(self.payload.splitlines()[0])
        row.update(text="Changed", sha256=hashlib.sha256(b"Changed").hexdigest())
        data = (json.dumps(row) + "\n").encode()
        receipt = dict(self.receipt, run_id="fixture-2", sha256=hashlib.sha256(data).hexdigest())
        result = brain.ingest(self.research, data, receipt)
        self.assertEqual(result["conflicted"], 1)
        self.assertFalse(result["complete"])
        self.assertFalse(brain.find(self.research, "Changed"))
        self.assertTrue(brain.find(self.research, "breakfast"))

    def test_review(self) -> None:
        """Keep decision history and suppress rejected drafts."""
        brain.ingest(self.research, self.payload, self.receipt)
        key = brain.find(self.research, "playback")[0]["id"]
        brain.review(self.research, key, True)
        for text in ("Try it", "Pause"):
            brain.decide(self.research, key, text)
        self.assertEqual(len(brain.show(self.research, key)["decisions"]), 2)
        brain.review(self.research, brain.find(self.research, "breakfast")[0]["id"], False)
        brain.ingest(self.research, self.payload, self.receipt)
        self.assertFalse(brain.find(self.research, "breakfast"))

    def test_path(self) -> None:
        """Reject invalid partitions and linked directories."""
        for bad_partition in ("../other", "sandbox"):
            with self.assertRaises(ValueError):
                brain.open_db(self.root, bad_partition)
        alias = self.root / "alias"
        alias.symlink_to(self.root)
        with self.assertRaises((ValueError, OSError)):
            brain.open_db(alias, "personal")

    def test_rollback(self) -> None:
        """Roll back the first idea if writing the second fails."""
        self.research.execute("CREATE TEMP TRIGGER stop BEFORE INSERT ON ideas "
                              "WHEN NEW.source_id='000000000002' BEGIN SELECT RAISE(ABORT,'stop'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            brain.ingest(self.research, self.payload, self.receipt)
        self.assertFalse(brain.find(self.research, "briefing"))
        self.assertFalse(self.research.execute("SELECT * FROM receipts").fetchall())
        self.research.execute("DROP TRIGGER stop")
        self.assertEqual(brain.ingest(self.research, self.payload, self.receipt)["imported"], 2)

    def test_swapped(self) -> None:
        """Check stored identities before using a misplaced file."""
        self.personal.close()
        self.research.close()
        (self.root / "personal/brain.sqlite").replace(self.root / "research/brain.sqlite")
        with self.assertRaises(ValueError):
            brain.open_db(self.root, "research")

    def test_bad_row(self) -> None:
        """A false owner approval is refused even when the receipt matches."""
        row = json.loads(self.payload.splitlines()[0])
        row["approved"] = True
        data = self.payload + json.dumps(row).encode()
        receipt = dict(self.receipt, sha256=hashlib.sha256(data).hexdigest())
        result = brain.ingest(self.research, data, receipt)
        self.assertEqual(result["refused"], 1)
        self.assertFalse(result["complete"])
        self.assertEqual(brain.find(self.research, "breakfast")[0]["status"], "draft")

    # Verify partition isolation, HTML escaping, and CSP hash lock on the single static filter script.
    def test_page(self) -> None:
        """Display only the chosen partition, escape markup, and lock CSP to the static filter script."""
        brain.capture(self.personal, "private marker")
        key = brain.capture(self.research, "<script>example</script>")
        knowledge.page(self.research, self.root)
        page = (self.root / "research/view.html").read_text()
        self.assertIn(f'href="#{key}"', page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>example</script>", page)
        self.assertNotIn("private marker", page)
        self.assertEqual(page.lower().count("<script"), 1)
        self.assertRegex(page, r"script-src 'sha256-[A-Za-z0-9+/=]+'")

    # Check exact MAX_TEXT alignment with workspace_tools.MAX_IDEA (100,000 chars).
    def test_max_text_boundary(self) -> None:
        """Accept 10,001 and 100,000 char ideas while rejecting 100,001 chars."""
        base = json.loads(self.payload.splitlines()[0])
        for idx, length in enumerate((10_001, 100_000), 1):
            text = "x" * length
            row = {**base, "id": f"00000000001{idx}", "text": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}
            data = (json.dumps(row) + "\n").encode()
            receipt = dict(self.receipt, run_id=f"boundary-{idx}", sha256=hashlib.sha256(data).hexdigest())
            res = brain.ingest(self.research, data, receipt)
            self.assertEqual(res["imported"], 1)
            self.assertTrue(res["complete"])
            stored = brain.find(self.research, row["id"])
            self.assertEqual(len(stored[0]["text"]), length)
        too_long = "y" * 100_001
        bad_row = {**base, "id": "000000000013", "text": too_long, "sha256": hashlib.sha256(too_long.encode()).hexdigest()}
        bad_data = (json.dumps(bad_row) + "\n").encode()
        bad_receipt = dict(self.receipt, run_id="boundary-3", sha256=hashlib.sha256(bad_data).hexdigest())
        bad_res = brain.ingest(self.research, bad_data, bad_receipt)
        self.assertEqual(bad_res["refused"], 1)
        self.assertEqual(bad_res["imported"], 0)
        self.assertFalse(bad_res["complete"])

    # Exercise workspace_tools -> sync receipt -> intake.load_receipt twice for idempotency.
    def test_receipt_end_to_end_and_idempotency(self) -> None:
        """Round-trip ideas and research from workspace_tools through sync receipt to Research."""
        sandbox_work, space, state = self.root / "sandbox-work", self.root / "space", self.root / "state"
        sandbox_work.mkdir()
        space.mkdir()
        state.mkdir(mode=0o700)
        old_work = os.environ.get("HERMES_WORK_DIR")
        os.environ["HERMES_WORK_DIR"] = str(sandbox_work)
        self.addCleanup(lambda: os.environ.pop("HERMES_WORK_DIR", None) if old_work is None else os.environ.__setitem__("HERMES_WORK_DIR", old_work))
        workspace_tools.save_idea("Track two end-to-end idea")
        ok, _ = workspace_tools.research("solar storage", web=lambda *_: {
            "untrusted_web_results": [{"title": "Solar", "url": "https://example.com", "snippet": "Battery note"}]})
        self.assertTrue(ok)
        files = {p.relative_to(sandbox_work).as_posix(): p.read_bytes() for p in sandbox_work.rglob("*") if p.is_file()}
        results = sync.place_all(files, space, state)
        receipt_path = sync.write_receipt(state, space, "hermes-dev", files, results, [], True)
        first = intake.load_receipt(self.research, receipt_path)
        self.assertTrue(first["complete"])
        self.assertFalse(first["coverage_warning"])
        self.assertEqual(first["ideas"]["imported"], 1)
        self.assertEqual(len(first["reports"]), 1)
        second = intake.load_receipt(self.research, receipt_path)
        self.assertEqual(second["ideas"]["unchanged"], 1)
        self.assertEqual(second["ideas"]["imported"], 0)
        self.assertEqual(next(iter(second["reports"].values()))["unchanged"], 1)
        self.assertEqual(len(brain.find(self.research, "Track two")), 1)
        self.assertEqual(brain.find(self.personal, "Track two"), [])

    # Ensure tampered staged files and conflicts are caught and never imported.
    def test_receipt_catches_tampered_file_and_skips_conflicts(self) -> None:
        """Reject tampered files in mismatches and skip conflict/refused items."""
        space, state = self.root / "space2", self.root / "state2"
        space.mkdir()
        state.mkdir(mode=0o700)
        report_bytes = b"# Research: clean\n\n## Source 1\nOriginal"
        conflict_bytes = b"# Research: conflict\n\n## Source 1\nConflicted"
        files = {"research/clean.md": report_bytes, "research/conflict.md": conflict_bytes}
        results = sync.place_all(files, space, state)
        results["conflict"] = [results["new"].pop(1)]
        receipt_path = sync.write_receipt(state, space, "hermes-dev", files, results, ["bad.sh: refused"], False)
        (space / "research/clean.md").write_bytes(b"# Research: clean\n\n## Source 1\nTampered")
        summary = intake.load_receipt(self.research, receipt_path)
        self.assertTrue(summary["coverage_warning"])
        self.assertEqual(summary["mismatches"], ["research/clean.md"])
        self.assertEqual(summary["skipped_conflicts"], ["research/conflict.md"])
        self.assertEqual(summary["reports"], {})
        self.assertEqual(brain.find(self.research, "Tampered"), [])

    # Importing identical text from the same origin under a new source_id must not create a duplicate.
    def test_same_origin_duplicate_suppressed(self) -> None:
        """Suppress identical text from the same origin even with a new source ID."""
        first = json.loads(self.payload.splitlines()[0])
        second = {**first, "id": "aaaaaaaaaaaa"}
        data_two = (json.dumps(second) + "\n").encode()
        receipt_two = dict(self.receipt, run_id="fixture-dup-1", sha256=hashlib.sha256(data_two).hexdigest())
        self.assertEqual(brain.ingest(self.research, self.payload, self.receipt)["imported"], 2)
        res = brain.ingest(self.research, data_two, receipt_two)
        self.assertEqual(res["imported"], 0)
        self.assertEqual(res["unchanged"], 1)
        self.assertEqual(len(brain.find(self.research, "breakfast")), 1)

    # Identical text from different origins must remain separate for multi-origin provenance.
    def test_different_origin_duplicates_preserved(self) -> None:
        """Preserve identical idea text when imported from different origins."""
        row = json.loads(self.payload.splitlines()[0])
        data = (json.dumps(row) + "\n").encode()
        sha = hashlib.sha256(data).hexdigest()
        res_a = brain.ingest(self.research, data, {"origin": "hermes-dev", "run_id": "r1", "sha256": sha, "complete": True}, allow_host_origin=True)
        res_b = brain.ingest(self.research, data, {"origin": "bot-beta", "run_id": "r2", "sha256": sha, "complete": True}, allow_host_origin=True)
        self.assertEqual(res_a["imported"], 1)
        self.assertEqual(res_b["imported"], 1)
        self.assertEqual(len(brain.find(self.research, "breakfast")), 2)

    # Pre-existing duplicates must keep the accepted or annotated copy and hide the rest via review.
    def test_dedupe_keeps_canonical_and_hides_duplicates(self) -> None:
        """Keep accepted or decision-bearing duplicates and hide older drafts."""
        text = "Shared duplicate idea"
        digest = hashlib.sha256(text.encode()).hexdigest()
        older_id, newer_id, decided_old, decided_new = "1" * 32, "2" * 32, "3" * 32, "4" * 32
        with self.research:
            for item_id, sid, status, imp_at, sha in (
                (older_id, "000000000001", "draft", "2026-01-01T00:00:00+00:00", digest),
                (newer_id, "000000000002", "accepted", "2026-01-02T00:00:00+00:00", digest),
                (decided_old, "000000000003", "draft", "2026-01-01T00:00:00+00:00", "b" * 64),
                (decided_new, "000000000004", "draft", "2026-01-02T00:00:00+00:00", "b" * 64),
            ):
                brain.insert_idea(self.research, {
                    "id": item_id, "origin": "hermes-dev", "source_id": sid, "text": f"{text} {sha[:4]}",
                    "project": "", "status": status, "source_time": imp_at, "imported_at": imp_at,
                    "sha256": sha, "record": "",
                })
        brain.decide(self.research, decided_new, "Keep this annotated one")
        summary = brain.dedupe(self.research)
        self.assertEqual(summary["groups"], 2)
        self.assertEqual(summary["hidden"], 2)
        self.assertEqual(set(summary["kept_ids"]), {newer_id, decided_new})
        self.assertEqual(set(summary["hidden_ids"]), {older_id, decided_old})
        self.assertEqual({h["id"] for h in brain.find(self.research, text)}, {newer_id, decided_new})
        reviews = self.research.execute("SELECT idea_id, accepted FROM reviews").fetchall()
        self.assertEqual({(r["idea_id"], r["accepted"]) for r in reviews}, {(older_id, 0), (decided_old, 0)})
