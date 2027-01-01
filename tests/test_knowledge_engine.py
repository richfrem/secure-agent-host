#!/usr/bin/env python3
"""Unit tests for the shared knowledge engine modules in scripts/.

Purpose:
    Tests scripts/knowledge_store.py, scripts/knowledge_vectors.py, and
    scripts/knowledge_search.py directly: save_record provenance rules, shared vs
    Mac-only partition boundaries, strict read-only guarantees, legacy 4-column
    vector migration, offline-only embedder refusal without downloads, strict
    phrase/keyword/semantic/hybrid search, and read-only duplicate grouping.

Usage Examples:
    python3 -m unittest tests/test_knowledge_engine.py -v

Key Input Dependencies:
    - scripts/knowledge_store.py, scripts/knowledge_vectors.py, scripts/knowledge_search.py
    - plugins/hermes-assistant/.apm/skills/managing-hermes-knowledge/scripts/brain.py (Mac partition check)
    - Python standard library only

Key Functions:
    _topic_embedder() - Build a deterministic offline 3-dim embedder for tests.
    KnowledgeEngineTest.setUp() - Create an isolated temporary directory for each test.
    KnowledgeEngineTest.test_save_record_provenance_and_sandbox_rules() - Verify owner accepted vs sandbox draft rules.
    KnowledgeEngineTest.test_partition_validation_shared_and_mac() - Verify shared accepts sandbox while brain.open_db refuses it.
    KnowledgeEngineTest.test_read_only_never_creates_or_modifies_files() - Verify read_only=True leaves files untouched.
    KnowledgeEngineTest.test_legacy_vector_schema_read_only_and_migration() - Verify 4-col read-only compatibility and drop/rebuild on write.
    KnowledgeEngineTest.test_report_sections_are_embedded_and_old_rows_rebuilt() - Verify title and section embeddings for research, and rebuild of older ones.
    KnowledgeEngineTest.test_record_chunks_strip_links_and_split_long_text() - Verify cleaned section text and the input length limit.
    KnowledgeEngineTest.test_missing_model_dir_unavailable_no_download() - Verify missing model_dir returns None without downloading.
    KnowledgeEngineTest.test_save_and_embed_states() - Verify save_and_embed for ok, unavailable, and failed embedding states.
    KnowledgeEngineTest.test_report_2mib_and_idea_100k_limits() - Verify 2 MiB limit for reports and 100k limit for ideas.
    KnowledgeEngineTest.test_shared_import_idea_and_report_idempotent() - Verify shared idea/report parsing and harmless repeat imports.
    KnowledgeEngineTest.test_sync_vectors_stale_cleanup_and_lazy_model_load() - Verify stale cleanup when offline and zero model load when todo is empty.
    KnowledgeEngineTest.test_default_embedder_lock() - Verify _EMBEDDER_LOCK exists and protects concurrent default_embedder lookups.
    KnowledgeEngineTest.test_phrase_search_strict_order_and_boundaries() - Verify exact word order, normalization, and aliases.
    KnowledgeEngineTest.test_keyword_search_strict_numbers_and_durations() - Verify strict numbers and duration matching.
    KnowledgeEngineTest.test_semantic_and_hybrid_ranking_and_labels() - Verify hybrid ranks phrase/keyword first and labels semantic hits.
    KnowledgeEngineTest.test_short_loose_queries() - Verify labelled partial matches, rarer words first, and nothing for unrelated queries.
    KnowledgeEngineTest.test_group_duplicates_without_modifying_db() - Verify duplicate collapsing without changing brain.sqlite.
    KnowledgeEngineTest.test_unified_sandbox_save_and_import_idea_and_report() - Verify unified idea/report saves match imports with zero held rows.
    KnowledgeEngineTest.test_save_and_embed_idempotent_retry_and_conflict() - Verify duplicate retry embeds missing vectors and conflicts go to held.
    KnowledgeEngineTest.test_centralized_write_guards() - Verify _validate_write_rules across sandbox, personal, and research.
    KnowledgeEngineTest.test_full_rebuild_from_plain_text_files() - Verify deleting and rebuilding SQLite + vectors yields identical records and 4-mode search results.
    KnowledgeEngineTest.test_sandbox_requires_aware_source_time_and_roundtrips() - Verify sandbox source_time requirement and JSONL round-trip.
    KnowledgeEngineTest.test_duplicate_text_rebuild_sandbox_vs_research() - Verify sandbox rebuild keeps duplicate-text IDs while Mac research skips them.
    KnowledgeEngineTest.test_report_save_and_embed_require_research_heading() - Verify save_record and save_and_embed refuse reports missing '# Research: '.
    KnowledgeEngineTest.test_idea_record_excludes_text_and_matches_earlier_format() - Verify stored record omits 'text' and earlier format repeats cleanly.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from typing import Callable
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "plugins/hermes-assistant/.apm/skills/managing-hermes-knowledge/scripts"))

import brain  # noqa: E402
import knowledge_search  # noqa: E402
import knowledge_store  # noqa: E402
import knowledge_vectors  # noqa: E402


# Deterministic 3-dim topic embedder for offline tests.
def _topic_embedder() -> Callable[[list[str]], list[list[float]]]:
    """Build a deterministic offline 3-dim embedder for tests.

    Returns:
        Callable mapping texts to 3-float topic vectors.
    """
    def _embed(texts: list[str]) -> list[list[float]]:
        """Encode coding, solar, and cooking topics into 3D vectors.

        Args:
            texts: Strings to embed.

        Returns:
            List of 3-float vectors.
        """
        vectors: list[list[float]] = []
        for text in texts:
            low = text.casefold()
            coding = 1.0 if any(w in low for w in ("coding", "developer", "programming", "session")) else 0.0
            solar = 1.0 if any(w in low for w in ("solar", "battery", "sunlight")) else 0.0
            cooking = 1.0 if any(w in low for w in ("dough", "bread", "baking")) else 0.0
            vectors.append([coding, solar, cooking])
        return vectors

    return _embed


# Exercise the three shared modules independently and with Mac wrapper boundaries.
class KnowledgeEngineTest(unittest.TestCase):
    """Test suite for scripts/knowledge_store.py, knowledge_vectors.py, and knowledge_search.py."""

    def setUp(self) -> None:
        """Create an isolated temporary directory for each test."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    # Owner records may save as accepted; sandbox records must remain draft with valid hex source_id.
    def test_save_record_provenance_and_sandbox_rules(self) -> None:
        """Verify owner accepted vs sandbox draft rules and refusal of sandbox accepted/owner."""
        res_db = knowledge_store.open_db_at(self.root / "research" / "brain.sqlite", "research")
        self.addCleanup(res_db.close)
        owner_id = knowledge_store.save_record(
            res_db, "Owner accepted note", origin="owner", source_id="a" * 32, status="accepted", project="ops",
        )
        self.assertEqual(knowledge_store.show(res_db, owner_id)["status"], "accepted")

        sb_db = knowledge_store.open_db_at(self.root / "sandbox" / "brain.sqlite", "sandbox")
        self.addCleanup(sb_db.close)
        idea_id = knowledge_store.save_record(
            sb_db, "Sandbox draft idea", origin="sandbox", source_id="0123456789ab", status="draft",
            source_time="2027-01-01T00:00:00+00:00",
        )
        report_id = knowledge_store.save_record(
            sb_db, "# Research: topic", origin="report", source_id="c" * 64, status="draft",
        )
        self.assertEqual(knowledge_store.show(sb_db, idea_id)["status"], "draft")
        self.assertEqual(knowledge_store.show(sb_db, report_id)["status"], "draft")

        for kwargs in (
            {"db": res_db, "text": "Bad", "origin": "sandbox", "source_id": "0123456789ab", "status": "accepted", "source_time": "2027-01-01T00:00:00+00:00"},
            {"db": res_db, "text": "Bad", "origin": "sandbox", "source_id": "not-hex-id", "status": "draft", "source_time": "2027-01-01T00:00:00+00:00"},
            {"db": sb_db, "text": "Bad", "origin": "sandbox", "source_id": "c" * 64, "status": "draft", "source_time": "2027-01-01T00:00:00+00:00"},
            {"db": sb_db, "text": "Bad", "origin": "owner", "source_id": "d" * 32, "status": "accepted"},
            {"db": sb_db, "text": "Bad", "origin": "owner", "source_id": "d" * 32, "status": "draft"},
            {"db": res_db, "text": "Bad", "origin": "", "source_id": "e" * 12, "status": "draft"},
            {"db": res_db, "text": "Bad", "origin": "owner", "source_id": "e" * 12, "status": "published"},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                knowledge_store.save_record(**kwargs)

    # Shared code allows personal/research/sandbox; Mac brain.py allows only personal/research.
    def test_partition_validation_shared_and_mac(self) -> None:
        """Verify shared accepts personal/research/sandbox while Mac brain.open_db refuses sandbox."""
        for part in ("personal", "research", "sandbox"):
            with closing(knowledge_store.open_db_at(self.root / part / "brain.sqlite", part)) as db:
                self.assertEqual(knowledge_store.partition_of(db), part)
            with closing(knowledge_vectors.open_vector_db(self.root / part / "vectors.sqlite", part)) as vdb:
                row = vdb.execute("SELECT value FROM meta WHERE key = 'partition'").fetchone()
                self.assertEqual(row[0], part)

        with self.assertRaises(ValueError):
            knowledge_store.open_db_at(self.root / "other" / "brain.sqlite", "other")
        with self.assertRaises(ValueError):
            knowledge_vectors.open_vector_db(self.root / "other" / "vectors.sqlite", "other")
        with self.assertRaises(ValueError):
            brain.open_db(self.root, "sandbox")
        with self.assertRaises(ValueError):
            brain.vector_db_path(self.root, "sandbox")

    # Opening missing or existing stores with read_only=True must never create or modify disk state.
    def test_read_only_never_creates_or_modifies_files(self) -> None:
        """Verify read_only=True never creates directories/files and leaves existing bytes untouched."""
        missing_dir = self.root / "ro_missing"
        with self.assertRaises(FileNotFoundError):
            knowledge_store.open_db_at(missing_dir / "brain.sqlite", "sandbox", read_only=True)
        with self.assertRaises(FileNotFoundError):
            knowledge_vectors.open_vector_db(missing_dir / "vectors.sqlite", "sandbox", read_only=True)
        self.assertFalse(missing_dir.exists())

        db_path = self.root / "ro_live" / "brain.sqlite"
        vdb_path = self.root / "ro_live" / "vectors.sqlite"
        with closing(knowledge_store.open_db_at(db_path, "research")) as db:
            knowledge_store.save_record(db, "Immutable record", origin="owner", source_id="a" * 32, status="accepted")
            knowledge_vectors.sync_vectors(db, vdb_path, embedder=_topic_embedder())

        db_bytes, db_mtime = db_path.read_bytes(), db_path.stat().st_mtime_ns
        vdb_bytes, vdb_mtime = vdb_path.read_bytes(), vdb_path.stat().st_mtime_ns
        with closing(knowledge_store.open_db_at(db_path, "research", read_only=True)) as ro_db:
            self.assertEqual(len(knowledge_store.find(ro_db, "Immutable")), 1)
            hits = knowledge_search.search(ro_db, "Immutable", vector_db_path=vdb_path, embedder=_topic_embedder())
            self.assertEqual(len(hits), 1)
        with closing(knowledge_vectors.open_vector_db(vdb_path, "research", read_only=True)) as ro_vdb:
            self.assertEqual(ro_vdb.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0], 1)
        self.assertEqual((db_path.read_bytes(), db_path.stat().st_mtime_ns), (db_bytes, db_mtime))
        self.assertEqual((vdb_path.read_bytes(), vdb_path.stat().st_mtime_ns), (vdb_bytes, vdb_mtime))

    # Legacy 4-col vectors.sqlite works read-only untouched and drops/rebuilds on write open.
    def test_legacy_vector_schema_read_only_and_migration(self) -> None:
        """Verify legacy 4-col vectors.sqlite reads cleanly in read-only and drops/rebuilds on write."""
        db_path = self.root / "legacy" / "brain.sqlite"
        vdb_path = self.root / "legacy" / "vectors.sqlite"
        with closing(knowledge_store.open_db_at(db_path, "research")) as db:
            item_id = knowledge_store.save_record(
                db, "Long coding sessions", origin="owner", source_id="a" * 32, status="accepted",
            )
            digest = knowledge_vectors._visible_docs(db)[item_id][1]
            vdb_path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(vdb_path)) as legacy:
                legacy.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
                legacy.execute("CREATE TABLE embeddings (idea_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, vector BLOB NOT NULL, updated_at TEXT NOT NULL)")
                legacy.execute("INSERT INTO meta VALUES ('partition', 'research')")
                legacy.execute(
                    "INSERT INTO embeddings VALUES (?, ?, ?, ?)",
                    (item_id, digest, knowledge_vectors.pack_vector([1.0, 0.0, 0.0]), "2027-01-01T00:00:00+00:00"),
                )
                legacy.commit()
            vdb_path.chmod(0o600)

            before_bytes = vdb_path.read_bytes()
            self.assertEqual(knowledge_vectors.count_missing_embeddings(db, vdb_path), 0)
            ro_hits = knowledge_vectors.semantic_search(db, vdb_path, "coding", embedder=_topic_embedder())
            self.assertEqual([h["id"] for h in ro_hits], [item_id])
            self.assertEqual(vdb_path.read_bytes(), before_bytes)

            with closing(knowledge_vectors.open_vector_db(vdb_path, "research", read_only=False)) as rebuilt:
                cols = [r[1] for r in rebuilt.execute("PRAGMA table_info(embeddings)")]
                self.assertEqual(cols, ["idea_id", "chunk_id", "kind", "sha256", "vector", "updated_at"])
                self.assertEqual(rebuilt.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0], 0)

            sync_res = knowledge_vectors.sync_vectors(db, vdb_path, embedder=_topic_embedder())
            self.assertEqual(sync_res, {"embedded": 1, "removed": 0, "unchanged": 0, "available": True})
            with closing(knowledge_vectors.open_vector_db(vdb_path, "research", read_only=True)) as after:
                row = after.execute("SELECT idea_id, chunk_id, kind, sha256 FROM embeddings").fetchone()
                self.assertEqual(tuple(row), (item_id, "full", "full", digest))

    # A report is found by what one section says, and embeddings from before sections existed are replaced.
    def test_report_sections_are_embedded_and_old_rows_rebuilt(self) -> None:
        """Verify saving research embeds its title and sections, and outdated rows are rebuilt completely."""
        vdb_path = self.root / "sections" / "vectors.sqlite"
        report = "# Research: weekend reading\n\n## Source 1\n\nAll about sunlight.\n\n## Source 2\n\nAll about bread.\n"
        db = knowledge_store.open_db_at(self.root / "sections" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        saved = knowledge_vectors.save_and_embed(
            db, vdb_path, report, origin="report", source_id="", status="draft", project="reading.md", embedder=_topic_embedder(),
        )
        self.assertEqual((saved["embedding_state"], saved["embedded"], saved["missing_embeddings"]), ("ok", 1, 0))

        def _rows() -> list[tuple]:
            """Read the stored chunk identities.

            Returns:
                Chunk ID and kind pairs in order.
            """
            with closing(knowledge_vectors.open_vector_db(vdb_path, "research", read_only=True)) as vdb:
                return [tuple(r) for r in vdb.execute("SELECT chunk_id, kind FROM embeddings ORDER BY chunk_id")]

        expected = [("full", "title"), ("section-1", "section"), ("section-2", "section")]
        self.assertEqual(_rows(), expected)
        for query in ("solar", "baking"):
            hits = knowledge_search.search(db, query, vector_db_path=vdb_path, embedder=_topic_embedder(), mode="semantic")
            self.assertEqual([hit["id"] for hit in hits], [saved["id"]], query)

        with closing(knowledge_vectors.open_vector_db(vdb_path, "research")) as vdb, vdb:
            vdb.execute("UPDATE embeddings SET sha256 = ?", (hashlib.sha256(report.encode()).hexdigest(),))
            vdb.execute("UPDATE embeddings SET chunk_id = 'section-9' WHERE chunk_id = 'section-2'")
        self.assertEqual(knowledge_vectors.count_missing_embeddings(db, vdb_path), 1)
        self.assertEqual(knowledge_vectors.sync_vectors(db, vdb_path, embedder=_topic_embedder())["embedded"], 1)
        self.assertEqual(_rows(), expected)

    # Cleaning must drop addresses only, and splitting must keep every word.
    def test_record_chunks_strip_links_and_split_long_text(self) -> None:
        """Verify report text is cleaned and no chunk exceeds the limit or loses words."""
        report = ("# Research: pumps\n\n**Saved:** today\n\n> UNTRUSTED WEB CONTENT. Copied.\n\nOpening words.\n\n"
                  "## Source 1\n\n```text\nhttps://example.com/a\n**Quiet** [pump](https://example.com/b) guide\n```\n")
        self.assertEqual(knowledge_vectors.record_chunks(report, "pumps.md", ["well"]), [
            ("full", "title", "pumps\nwell"), ("section-1", "section", "Opening words."),
            ("section-2", "section", "Quiet pump guide"),
        ])
        words = " ".join(f"word{n}" for n in range(1000))
        for text in (words, f"# Research: long\n\n## Part\n\n{words}"):
            chunks = [chunk for _, kind, chunk in knowledge_vectors.record_chunks(text) if kind != "title"]
            self.assertGreater(len(chunks), 1)
            self.assertLessEqual(max(map(len, chunks)), knowledge_vectors.CHUNK_CHARS)
            self.assertIn(words, " ".join(chunks))

    # Shared code never downloads models; missing or empty model_dir yields None / available=False.
    def test_missing_model_dir_unavailable_no_download(self) -> None:
        """Verify missing or empty model_dir returns None and reports available=False."""
        empty_dir = self.root / "empty-models"
        empty_dir.mkdir()
        self.assertIsNone(knowledge_vectors.default_embedder(None))
        self.assertIsNone(knowledge_vectors.default_embedder(self.root / "nonexistent"))
        self.assertIsNone(knowledge_vectors.default_embedder(empty_dir))

        db = knowledge_store.open_db_at(self.root / "sb" / "brain.sqlite", "sandbox")
        self.addCleanup(db.close)
        knowledge_store.save_record(
            db, "Offline test", origin="sandbox", source_id="0123456789ab", status="draft",
            source_time="2027-01-01T00:00:00+00:00",
        )
        res = knowledge_vectors.sync_vectors(db, self.root / "sb" / "vectors.sqlite", model_dir=empty_dir)
        self.assertEqual(res, {"embedded": 0, "removed": 0, "unchanged": 0, "available": False})

    # Verify save_and_embed persists SQLite records before attempting embedding and reports ok/unavailable/failed.
    def test_save_and_embed_states(self) -> None:
        """Verify save_and_embed handles ok, unavailable, and failed embeddings without losing notes."""
        db = knowledge_store.open_db_at(self.root / "sae" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        vdb_path = self.root / "sae" / "vectors.sqlite"

        ok_res = knowledge_vectors.save_and_embed(
            db, vdb_path, "Solar storage note", origin="owner", source_id="1" * 32,
            status="accepted", embedder=_topic_embedder(),
        )
        self.assertEqual(ok_res["embedding_state"], "ok")
        self.assertEqual(ok_res["missing_embeddings"], 0)
        self.assertEqual(ok_res["embedded"], 1)
        self.assertNotIn("embedding_error", ok_res)
        self.assertEqual(knowledge_store.fetch(db, ok_res["id"])["text"], "Solar storage note")

        empty_dir = self.root / "no-model"
        empty_dir.mkdir()
        unavail_res = knowledge_vectors.save_and_embed(
            db, vdb_path, "Second offline note", origin="owner", source_id="2" * 32,
            status="accepted", model_dir=empty_dir,
        )
        self.assertEqual(unavail_res["embedding_state"], "unavailable")
        self.assertEqual(unavail_res["missing_embeddings"], 1)
        self.assertEqual(unavail_res["embedded"], 0)
        self.assertNotIn("embedding_error", unavail_res)
        self.assertEqual(knowledge_store.fetch(db, unavail_res["id"])["text"], "Second offline note")

        def _failing_embed(_texts: list[str]) -> list[list[float]]:
            """Simulate an embedding backend failure."""
            raise RuntimeError("simulated embed crash")

        fail_res = knowledge_vectors.save_and_embed(
            db, vdb_path, "Preserved during failure", origin="owner", source_id="3" * 32,
            status="accepted", embedder=_failing_embed,
        )
        self.assertEqual(fail_res["embedding_state"], "failed")
        self.assertEqual(fail_res["embedding_error"], "RuntimeError")
        self.assertEqual(fail_res["missing_embeddings"], 2)
        self.assertEqual(fail_res["embedded"], 0)
        self.assertEqual(knowledge_store.fetch(db, fail_res["id"])["text"], "Preserved during failure")

    # Reports accept up to 2 MiB everywhere while ideas remain bounded at 100,000 characters.
    def test_report_2mib_and_idea_100k_limits(self) -> None:
        """Verify 120k-char reports succeed in save_record and import_report while 100k+ ideas fail."""
        db = knowledge_store.open_db_at(self.root / "limits" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        long_report = "# Research: Long Study\n\n" + ("a" * 120_000)
        saved_id = knowledge_store.save_record(
            db, long_report, origin="owner", source_id="a" * 32, status="accepted",
        )
        self.assertEqual(len(knowledge_store.fetch(db, saved_id)["text"]), len(long_report))

        origin_report = "# Research: Draft Study\n\n" + ("b" * 120_000)
        rep_id = knowledge_store.save_record(
            db, origin_report, origin="report", source_id="b" * 64, status="draft",
        )
        self.assertEqual(len(knowledge_store.fetch(db, rep_id)["text"]), len(origin_report))

        imp_outcome = knowledge_store.import_report(db, "long.md", long_report.encode("utf-8"))
        self.assertEqual(imp_outcome, "imported")

        with self.assertRaises(ValueError):
            knowledge_store.save_record(db, "x" * 100_001, origin="owner", source_id="c" * 32, status="accepted")

    # Shared idea and report importers must accept valid inputs and return unchanged on repeat.
    def test_shared_import_idea_and_report_idempotent(self) -> None:
        """Verify parse_idea_row, import_idea_row, parse_report_text, and import_report repeat cleanly."""
        db = knowledge_store.open_db_at(self.root / "imp" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        text = "Shared helper idea"
        line = json.dumps({
            "id": "000000000001", "time": "2027-01-01T00:00:00+00:00",
            "project": "ops", "possible_projects": ["ops"],
            "sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text,
        }).encode("utf-8")
        row = knowledge_store.parse_idea_row(line)
        with db:
            self.assertEqual(knowledge_store.import_idea_row(db, row, "run-1", "hermes-dev"), "imported")
            self.assertEqual(knowledge_store.import_idea_row(db, row, "run-2", "hermes-dev"), "unchanged")

        rep_bytes = b"# Research: Topic\n\n## Source 1\nBody"
        self.assertTrue(knowledge_store.parse_report_text(rep_bytes).startswith("# Research: "))
        self.assertEqual(len(knowledge_store.report_source_id("topic.md", rep_bytes)), 64)
        self.assertEqual(knowledge_store.import_report(db, "topic.md", rep_bytes), "imported")
        self.assertEqual(knowledge_store.import_report(db, "topic.md", rep_bytes), "unchanged")
        with self.assertRaises(ValueError):
            knowledge_store.parse_report_text(b"Not a research heading\nBody")

    # sync_vectors must purge stale rows even offline and avoid calling default_embedder when todo is empty.
    def test_sync_vectors_stale_cleanup_and_lazy_model_load(self) -> None:
        """Verify stale rows purge without a model and model is never loaded when todo is empty."""
        db = knowledge_store.open_db_at(self.root / "lazy" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        vdb_path = self.root / "lazy" / "vectors.sqlite"
        keep_id = knowledge_store.save_record(db, "Keep solar note", origin="owner", source_id="a" * 32, status="accepted")
        drop_id = knowledge_store.save_record(db, "Drop noisy note", origin="owner", source_id="b" * 32, status="accepted")
        knowledge_vectors.sync_vectors(db, vdb_path, embedder=_topic_embedder())

        with db:
            db.execute("UPDATE ideas SET status = 'rejected' WHERE id = ?", (drop_id,))
        with mock.patch.object(knowledge_vectors, "default_embedder", side_effect=AssertionError("should not load model")):
            res = knowledge_vectors.sync_vectors(db, vdb_path, model_dir=self.root / "unused")
        self.assertEqual(res, {"embedded": 0, "removed": 1, "unchanged": 1, "available": True})

        pending_id = knowledge_store.save_record(db, "Pending note", origin="owner", source_id="c" * 32, status="accepted")
        with db:
            db.execute("UPDATE ideas SET status = 'rejected' WHERE id = ?", (keep_id,))
        with mock.patch.object(knowledge_vectors, "default_embedder", return_value=None):
            offline = knowledge_vectors.sync_vectors(db, vdb_path, model_dir=self.root / "missing")
        self.assertEqual(offline, {"embedded": 0, "removed": 1, "unchanged": 0, "available": False})
        with closing(knowledge_vectors.open_vector_db(vdb_path, "research", read_only=True)) as vdb:
            ids = [r[0] for r in vdb.execute("SELECT idea_id FROM embeddings")]
            self.assertEqual(ids, [])
        self.assertEqual(knowledge_store.fetch(db, pending_id)["status"], "accepted")

    # Verify _EMBEDDER_LOCK is a threading Lock and protects default_embedder().
    def test_default_embedder_lock(self) -> None:
        """Verify _EMBEDDER_LOCK exists and default_embedder handles concurrent calls safely."""
        self.assertIsInstance(knowledge_vectors._EMBEDDER_LOCK, type(threading.Lock()))
        results: list[object] = []

        def _worker() -> None:
            """Probe default_embedder concurrently."""
            results.append(knowledge_vectors.default_embedder(self.root / "absent"))

        threads = [threading.Thread(target=_worker) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=2)
        self.assertEqual(results, [None, None, None, None])

    # Strict phrase_search checks consecutive word order across text, project, and aliases.
    def test_phrase_search_strict_order_and_boundaries(self) -> None:
        """Verify strict consecutive word order, NFKC/whitespace normalization, and boundary rules."""
        db = knowledge_store.open_db_at(self.root / "phrase" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        item_id = knowledge_store.save_record(
            db, "I enjoy long\n  coding   sessions at night", origin="owner", source_id="a" * 32,
            status="accepted", project="deep work",
        )
        cat_id = knowledge_store.save_record(
            db, "Catalogue 30 notebooks", origin="owner", source_id="b" * 32, status="accepted",
        )
        with db:
            db.execute("INSERT INTO aliases VALUES (?, ?)", (item_id, "late evening focus"))

        hits = knowledge_search.phrase_search(db, "long coding sessions")
        self.assertEqual([h["id"] for h in hits], [item_id])
        self.assertEqual(hits[0]["match_type"], "phrase")
        self.assertEqual(hits[0]["match_types"], ["phrase"])
        self.assertEqual(knowledge_search.phrase_search(db, "sessions coding long"), [])
        self.assertEqual([h["id"] for h in knowledge_search.phrase_search(db, "DEEP   WORK")], [item_id])
        self.assertEqual([h["id"] for h in knowledge_search.phrase_search(db, "evening focus")], [item_id])
        self.assertEqual(knowledge_search.phrase_search(db, "cat"), [])
        self.assertEqual(knowledge_search.phrase_search(db, "3"), [])
        self.assertEqual([h["id"] for h in knowledge_search.phrase_search(db, "30 notebooks")], [cat_id])

    # Keyword search matches durations strictly and refuses mismatched numbers.
    def test_keyword_search_strict_numbers_and_durations(self) -> None:
        """Verify strict number and duration matching in keyword_search."""
        db = knowledge_store.open_db_at(self.root / "kw" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        two_id = knowledge_store.save_record(
            db, "Steep brew for two hours", origin="owner", source_id="a" * 32, status="accepted",
        )
        twelve_id = knowledge_store.save_record(
            db, "Charge pack for 12 hours", origin="owner", source_id="b" * 32, status="accepted",
        )
        hits_120 = knowledge_search.keyword_search(db, "120 minutes")
        self.assertEqual([h["id"] for h in hits_120], [two_id])
        self.assertEqual(hits_120[0]["match_type"], "keyword")
        self.assertEqual(hits_120[0]["match_types"], ["keyword"])
        self.assertEqual(knowledge_search.keyword_search(db, "three hours"), [])
        hits_2h = knowledge_search.keyword_search(db, "2 hours")
        self.assertEqual([h["id"] for h in hits_2h], [two_id])
        self.assertNotIn(twelve_id, [h["id"] for h in hits_2h])

    # Hybrid search ranks phrase/keyword hits first and labels semantic-only hits with score.
    def test_semantic_and_hybrid_ranking_and_labels(self) -> None:
        """Verify semantic scores and hybrid ranking with merged match_types."""
        db = knowledge_store.open_db_at(self.root / "hyb" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        vdb_path = self.root / "hyb" / "vectors.sqlite"
        embedder = _topic_embedder()

        phrase_id = knowledge_store.save_record(
            db, "Daily long coding sessions in Rust", origin="owner", source_id="a" * 32, status="accepted",
        )
        kw_id = knowledge_store.save_record(
            db, "Long sessions focused on coding", origin="owner", source_id="b" * 32, status="accepted",
        )
        sem_id = knowledge_store.save_record(
            db, "Deep programming habits for developer focus", origin="owner", source_id="c" * 32, status="accepted",
        )
        knowledge_vectors.sync_vectors(db, vdb_path, embedder=embedder)

        sem_hits = knowledge_vectors.semantic_search(db, vdb_path, "coding session", embedder=embedder)
        self.assertEqual(len(sem_hits), 3)
        self.assertTrue(all(h["match_type"] == "semantic" and h["match_types"] == ["semantic"] for h in sem_hits))
        self.assertTrue(all(isinstance(h["score"], float) for h in sem_hits))

        hybrid = knowledge_search.search(db, "long coding sessions", vector_db_path=vdb_path, embedder=embedder, mode="hybrid")
        self.assertEqual([h["id"] for h in hybrid], [phrase_id, kw_id, sem_id])
        self.assertEqual(hybrid[0]["match_type"], "phrase")
        self.assertEqual(hybrid[0]["match_types"], ["phrase", "keyword", "semantic"])
        self.assertIn("score", hybrid[0])
        self.assertEqual(hybrid[1]["match_type"], "keyword")
        self.assertEqual(hybrid[1]["match_types"], ["keyword", "semantic"])
        self.assertEqual(hybrid[2]["match_type"], "semantic")
        self.assertEqual(hybrid[2]["match_types"], ["semantic"])
        self.assertGreaterEqual(hybrid[2]["score"], 0.62)

    # Expected answers were written before the first run. Each query is what an owner might type from memory.
    def test_short_loose_queries(self) -> None:
        """Verify partial matches appear only when nothing else does, and only for a shared meaningful word."""
        db = knowledge_store.open_db_at(self.root / "loose" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        notes = {
            "qwen": "Best cyber optimized version of qwen for a laptop", "host": "Use the old laptop as a front door and the new one for model hosting",
            "herbs": "Grow basil and mint on the balcony", "story": "Write a bedtime story about a lighthouse keeper and a whale",
            "trip": "Plan a cycling weekend along the river trail", "soup": "Freeze leftover soup in muffin trays",
        }
        ids = {knowledge_store.save_record(db, text, origin="owner", source_id=f"{num:032x}", status="accepted"): name
               for num, (name, text) in enumerate(notes.items())}
        full = {"cyber": ["qwen"], "front door": ["host"], "basil": ["herbs"], "old laptop": ["host"], "river trail": ["trip"],
                "whale story": ["story"], "laptop": ["qwen", "host"]}
        partial = {"cyber models": ["qwen", "host"], "basil recipe": ["herbs"], "cycling shoes": ["trip"], "soup recipe": ["soup"],
                   "laptop whale": ["story", "qwen", "host"]}
        nothing = ["bathroom tap", "car insurance", "wedding", "new shoes", "old car", "the of and", "repair a leaking bathroom tap", "cyber 2026", "cyber tax return for my car"]
        for query, names in full.items():
            hits = knowledge_search.search(db, query, partial=True)
            self.assertEqual(([ids[hit["id"]] for hit in hits], {"partial"} & {hit["match_type"] for hit in hits}), (names, set()), query)
        for query, names in partial.items():
            hits = knowledge_search.search(db, query, partial=True)
            self.assertEqual([ids[hit["id"]] for hit in hits], names, query)
            self.assertTrue(all(hit["match_types"] == ["partial"] for hit in hits), query)
            self.assertEqual(knowledge_search.search(db, query), [], query)
            for mode in ("keyword", "phrase", "semantic"):
                self.assertEqual(knowledge_search.search(db, query, mode=mode), [], (query, mode))
        for query in nothing:
            self.assertEqual(knowledge_search.search(db, query, partial=True), [], query)
        self.assertEqual(knowledge_search.search(db, "cyber models", partial=True)[0]["matched_words"], ["cyber"])
        self.assertEqual(knowledge_search.search(db, "cyber models", partial=True)[1]["matched_words"], ["models"])

    # Identical (origin, sha256) hits collapse in search results without altering brain.sqlite.
    def test_group_duplicates_without_modifying_db(self) -> None:
        """Verify duplicate grouping collapses same-origin identical records without modifying DB."""
        db_path = self.root / "dup" / "brain.sqlite"
        with closing(knowledge_store.open_db_at(db_path, "research")) as db:
            id_a = knowledge_store.save_record(
                db, "Shared solar note", origin="hermes-dev", source_id="000000000001", status="draft",
            )
            id_b = knowledge_store.save_record(
                db, "Shared solar note", origin="hermes-dev", source_id="000000000002", status="draft",
            )
            id_other_origin = knowledge_store.save_record(
                db, "Shared solar note", origin="owner", source_id="c" * 32, status="accepted",
            )
            before_count = db.execute("SELECT COUNT(*) FROM ideas WHERE status != 'rejected'").fetchone()[0]
            self.assertEqual(before_count, 3)

            grouped = knowledge_search.search(db, "Shared solar note", group=True)
            self.assertEqual(len(grouped), 2)
            self.assertEqual(grouped[0]["id"], id_a)
            self.assertEqual(grouped[0]["duplicate_count"], 2)
            self.assertEqual(grouped[0]["duplicate_ids"], [id_a, id_b])
            self.assertEqual(grouped[1]["id"], id_other_origin)
            self.assertNotIn("duplicate_count", grouped[1])

            ungrouped = knowledge_search.search(db, "Shared solar note", group=False)
            self.assertEqual([h["id"] for h in ungrouped], [id_a, id_b, id_other_origin])

            after_count = db.execute("SELECT COUNT(*) FROM ideas WHERE status != 'rejected'").fetchone()[0]
            self.assertEqual(after_count, 3)

    # Saving an idea or report directly and then importing the exact export must return unchanged with 0 held rows.
    def test_unified_sandbox_save_and_import_idea_and_report(self) -> None:
        """Verify unified idea/report saves match imports with zero held rows."""
        db = knowledge_store.open_db_at(self.root / "uni" / "brain.sqlite", "sandbox")
        self.addCleanup(db.close)
        vdb_path = self.root / "uni" / "vectors.sqlite"
        sid, ts, proj = "abcdef012345", "2027-01-01T12:00:00+00:00", "solar"
        text = "Measure solar battery charge cycles"
        saved = knowledge_vectors.save_and_embed(
            db, vdb_path, text, origin="sandbox", source_id=sid, status="draft",
            project=proj, source_time=ts, embedder=_topic_embedder(),
        )
        self.assertEqual(saved["outcome"], "saved")
        line = json.dumps({
            "id": sid, "time": ts, "project": proj, "possible_projects": [],
            "sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text,
        }, ensure_ascii=True).encode("utf-8")
        row = knowledge_store.parse_idea_row(line)
        self.assertEqual(knowledge_store.import_idea_row(db, row, "run-1", origin="sandbox"), "unchanged")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM held").fetchone()[0], 0)

        rep_text = "# Research: Battery Storage\n\n## Source 1\nSolar cell notes"
        rep_saved = knowledge_vectors.save_and_embed(
            db, vdb_path, rep_text, origin="report", source_id="", status="draft",
            project="battery.md", embedder=_topic_embedder(),
        )
        self.assertEqual(rep_saved["outcome"], "saved")
        self.assertEqual(
            knowledge_store.import_report(db, "battery.md", rep_text.encode("utf-8"), origin="report"),
            "unchanged",
        )
        self.assertEqual(db.execute("SELECT COUNT(*) FROM held").fetchone()[0], 0)

    # Identical (origin, source_id) retries must embed missing vectors without IntegrityError; conflicts go to held.
    def test_save_and_embed_idempotent_retry_and_conflict(self) -> None:
        """Verify duplicate retry embeds missing vectors and conflicts go to held."""
        db = knowledge_store.open_db_at(self.root / "retry" / "brain.sqlite", "sandbox")
        self.addCleanup(db.close)
        vdb_path = self.root / "retry" / "vectors.sqlite"
        sid, ts = "112233445566", "2027-01-01T10:00:00+00:00"
        text = "Long coding sessions improve focus"

        first = knowledge_vectors.save_and_embed(
            db, vdb_path, text, origin="sandbox", source_id=sid, status="draft",
            project="focus", source_time=ts, model_dir=None,
        )
        self.assertEqual(first["outcome"], "saved")
        self.assertEqual(first["embedding_state"], "unavailable")
        self.assertEqual(first["missing_embeddings"], 1)

        retry = knowledge_vectors.save_and_embed(
            db, vdb_path, text, origin="sandbox", source_id=sid, status="draft",
            project="focus", source_time=ts, embedder=_topic_embedder(),
        )
        self.assertEqual(retry["id"], first["id"])
        self.assertEqual(retry["outcome"], "unchanged")
        self.assertEqual(retry["embedding_state"], "ok")
        self.assertEqual(retry["missing_embeddings"], 0)
        self.assertEqual(retry["embedded"], 1)

        conflict = knowledge_vectors.save_and_embed(
            db, vdb_path, "Modified coding note", origin="sandbox", source_id=sid, status="draft",
            project="focus", source_time=ts, embedder=_topic_embedder(),
        )
        self.assertEqual(conflict["id"], first["id"])
        self.assertEqual(conflict["outcome"], "conflicted")
        self.assertEqual(knowledge_store.fetch(db, first["id"])["text"], text)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM held").fetchone()[0], 1)
        self.assertEqual(len(knowledge_store.show(db, first["id"])["conflicts"]), 1)

    # Centralized _validate_write_rules must enforce sandbox, personal, and research boundaries everywhere.
    def test_centralized_write_guards(self) -> None:
        """Verify _validate_write_rules across sandbox, personal, and research."""
        sb_db = knowledge_store.open_db_at(self.root / "guard_sb" / "brain.sqlite", "sandbox")
        pe_db = knowledge_store.open_db_at(self.root / "guard_pe" / "brain.sqlite", "personal")
        self.addCleanup(sb_db.close)
        self.addCleanup(pe_db.close)

        line = json.dumps({
            "id": "0000000000aa", "time": "2027-01-01T00:00:00+00:00",
            "project": "", "possible_projects": [],
            "sha256": hashlib.sha256(b"Guard test").hexdigest(), "text": "Guard test",
        }).encode("utf-8")
        row = knowledge_store.parse_idea_row(line)

        with self.assertRaises(ValueError):
            knowledge_store.import_idea_row(sb_db, row, "run-1", origin="manual")
        with self.assertRaises(ValueError):
            knowledge_store.insert_idea(sb_db, {
                "id": "1" * 32, "origin": "sandbox", "source_id": "0000000000aa", "text": "Bad",
                "project": "", "status": "accepted", "source_time": "2027-01-01T00:00:00+00:00",
                "imported_at": "2027-01-01T00:00:00+00:00",
                "sha256": hashlib.sha256(b"Bad").hexdigest(), "record": "",
            })
        with self.assertRaises(ValueError):
            knowledge_store.import_idea_row(pe_db, row, "run-1", origin="manual")
        with self.assertRaises(ValueError):
            knowledge_store.import_idea_row(pe_db, row, "run-1", origin="owner")
        with self.assertRaises(ValueError):
            knowledge_store.import_report(pe_db, "note.md", b"# Research: X\n\nBody", origin="owner")
        with self.assertRaises(ValueError):
            knowledge_store.save_record(pe_db, "Bad", origin="sandbox", source_id="0000000000aa", status="draft")
        self.assertEqual(
            knowledge_store.show(pe_db, knowledge_store.save_record(
                pe_db, "Private owner note", origin="owner", source_id="f" * 32, status="accepted",
            ))["origin"],
            "owner",
        )

    # Deleting SQLite and vectors and rebuilding from ideas.jsonl + research/*.md must yield identical state and search results.
    def test_full_rebuild_from_plain_text_files(self) -> None:
        """Verify deleting and rebuilding SQLite + vectors yields identical records and 4-mode search results."""
        part_dir = self.root / "rebuild"
        db_path = part_dir / "brain.sqlite"
        vdb_path = part_dir / "vectors.sqlite"
        embedder = _topic_embedder()

        ideas_spec = [
            ("aaaa00000001", "2027-01-01T08:00:00+00:00", "focus", "Daily long coding sessions for developer productivity"),
            ("aaaa00000002", "2027-01-01T09:00:00+00:00", "baking", "Ferment sourdough bread for two hours before baking"),
            ("aaaa00000003", "2027-01-01T10:00:00+00:00", "energy", "Deep programming routines for session speed"),
        ]
        report_name = "2027-01-01-solar.md"
        report_text = "# Research: Solar Microgrid\n\n## Source 1\nSolar battery sunlight efficiency study"

        with closing(knowledge_store.open_db_at(db_path, "sandbox")) as db:
            jsonl_lines: list[str] = []
            for sid, ts, proj, text in ideas_spec:
                knowledge_vectors.save_and_embed(
                    db, vdb_path, text, origin="sandbox", source_id=sid, status="draft",
                    project=proj, source_time=ts, embedder=embedder,
                )
                jsonl_lines.append(json.dumps({
                    "id": sid, "time": ts, "project": proj, "possible_projects": [],
                    "sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text,
                }, ensure_ascii=True))
            knowledge_vectors.save_and_embed(
                db, vdb_path, report_text, origin="report", source_id="", status="draft",
                project=report_name, embedder=embedder,
            )

            ideas_file = self.root / "plain" / "inbox" / "ideas.jsonl"
            report_file = self.root / "plain" / "research" / report_name
            ideas_file.parent.mkdir(parents=True, exist_ok=True)
            report_file.parent.mkdir(parents=True, exist_ok=True)
            ideas_file.write_text("\n".join(jsonl_lines) + "\n", encoding="utf-8")
            report_file.write_text(report_text, encoding="utf-8")

            queries = [
                ("keyword", "120 minutes"),
                ("phrase", "long coding sessions"),
                ("semantic", "developer programming"),
                ("hybrid", "solar battery"),
                ("hybrid", "long coding sessions"),
            ]
            before_rows = [
                (r["origin"], r["source_id"], r["text"], r["project"], r["status"], r["source_time"], r["sha256"], r["record"])
                for r in db.execute("SELECT * FROM ideas ORDER BY origin, source_id").fetchall()
            ]
            id_to_key = {r["id"]: (r["origin"], r["source_id"]) for r in db.execute("SELECT id, origin, source_id FROM ideas")}
            before_searches = {
                (mode, q): [
                    (id_to_key[h["id"]], h["text"], h["project"], h["status"], h["match_type"], h["match_types"], h.get("score"))
                    for h in knowledge_search.search(db, q, vector_db_path=vdb_path, embedder=embedder, mode=mode)
                ]
                for mode, q in queries
            }

        db_path.unlink()
        vdb_path.unlink()

        with closing(knowledge_store.open_db_at(db_path, "sandbox")) as rebuilt:
            for raw_line in ideas_file.read_bytes().splitlines():
                row = knowledge_store.parse_idea_row(raw_line)
                self.assertEqual(knowledge_store.import_idea_row(rebuilt, row, "rebuild-1", origin="sandbox"), "imported")
            self.assertEqual(
                knowledge_store.import_report(rebuilt, report_file.name, report_file.read_bytes(), origin="report"),
                "imported",
            )
            knowledge_vectors.sync_vectors(rebuilt, vdb_path, embedder=embedder)

            after_rows = [
                (r["origin"], r["source_id"], r["text"], r["project"], r["status"], r["source_time"], r["sha256"], r["record"])
                for r in rebuilt.execute("SELECT * FROM ideas ORDER BY origin, source_id").fetchall()
            ]
            self.assertEqual(after_rows, before_rows)
            rebuilt_key = {r["id"]: (r["origin"], r["source_id"]) for r in rebuilt.execute("SELECT id, origin, source_id FROM ideas")}
            after_searches = {
                (mode, q): [
                    (rebuilt_key[h["id"]], h["text"], h["project"], h["status"], h["match_type"], h["match_types"], h.get("score"))
                    for h in knowledge_search.search(rebuilt, q, vector_db_path=vdb_path, embedder=embedder, mode=mode)
                ]
                for mode, q in queries
            }
            self.assertEqual(after_searches, before_searches)

    # Sandbox ideas require a non-empty timezone-aware ISO 8601 source_time and round-trip cleanly with JSONL.
    def test_sandbox_requires_aware_source_time_and_roundtrips(self) -> None:
        """Verify sandbox source_time requirement and JSONL round-trip."""
        db = knowledge_store.open_db_at(self.root / "sb_time" / "brain.sqlite", "sandbox")
        self.addCleanup(db.close)
        vdb_path = self.root / "sb_time" / "vectors.sqlite"
        for bad_time in (None, "", "   ", "2027-01-01T12:00:00", "2027-01-01", "not-a-timestamp"):
            with self.subTest(bad_time=bad_time), self.assertRaises(ValueError):
                knowledge_store.save_record(
                    db, "Missing tz", origin="sandbox", source_id="001122334455",
                    status="draft", source_time=bad_time,
                )
            with self.subTest(bad_time=bad_time), self.assertRaises(ValueError):
                knowledge_vectors.save_and_embed(
                    db, vdb_path, "Missing tz", origin="sandbox", source_id="001122334455",
                    status="draft", source_time=bad_time, embedder=_topic_embedder(),
                )
        sid, ts, text = "001122334455", "2027-01-02T14:30:00+00:00", "Battery pack check"
        saved = knowledge_vectors.save_and_embed(
            db, vdb_path, text, origin="sandbox", source_id=sid, status="draft",
            project="energy", source_time=ts, embedder=_topic_embedder(),
        )
        self.assertEqual(saved["outcome"], "saved")
        line = json.dumps({
            "id": sid, "time": ts, "project": "energy", "possible_projects": [],
            "sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text,
        }, ensure_ascii=True).encode("utf-8")
        self.assertEqual(
            knowledge_store.import_idea_row(db, knowledge_store.parse_idea_row(line), "run-1", origin="sandbox"),
            "unchanged",
        )

    # Rebuilding sandbox preserves all distinct source_ids with identical text; Mac research skips duplicate text.
    def test_duplicate_text_rebuild_sandbox_vs_research(self) -> None:
        """Verify sandbox rebuild keeps duplicate-text IDs while Mac research skips them."""
        ts, text = "2027-01-03T08:00:00+00:00", "Repeated solar note"
        digest = hashlib.sha256(text.encode()).hexdigest()
        lines = [
            json.dumps({
                "id": sid, "time": ts, "project": "energy", "possible_projects": [],
                "sha256": digest, "text": text,
            }, ensure_ascii=True).encode("utf-8")
            for sid in ("cccc00000001", "cccc00000002")
        ]
        with closing(knowledge_store.open_db_at(self.root / "dup_sb" / "brain.sqlite", "sandbox")) as sb_db:
            outcomes = [
                knowledge_store.import_idea_row(sb_db, knowledge_store.parse_idea_row(line), "rebuild", origin="sandbox")
                for line in lines
            ]
            self.assertEqual(outcomes, ["imported", "imported"])
            stored_ids = [r[0] for r in sb_db.execute("SELECT source_id FROM ideas ORDER BY source_id")]
            self.assertEqual(stored_ids, ["cccc00000001", "cccc00000002"])

        with closing(knowledge_store.open_db_at(self.root / "dup_res" / "brain.sqlite", "research")) as res_db:
            outcomes = [
                knowledge_store.import_idea_row(res_db, knowledge_store.parse_idea_row(line), "imp-1", origin="hermes-dev")
                for line in lines
            ]
            self.assertEqual(outcomes, ["imported", "unchanged"])
            stored_ids = [r[0] for r in res_db.execute("SELECT source_id FROM ideas ORDER BY source_id")]
            self.assertEqual(stored_ids, ["cccc00000001"])

    # Direct report saves via save_record and save_and_embed must enforce '# Research: ' just like import_report.
    def test_report_save_and_embed_require_research_heading(self) -> None:
        """Verify save_record and save_and_embed refuse reports missing '# Research: '."""
        db = knowledge_store.open_db_at(self.root / "rep_head" / "brain.sqlite", "sandbox")
        self.addCleanup(db.close)
        vdb_path = self.root / "rep_head" / "vectors.sqlite"
        for bad_text in ("Plain report body", "## Research: Wrong heading", "# Research: One\n\n# Research: Two"):
            with self.subTest(bad_text=bad_text), self.assertRaises(ValueError):
                knowledge_store.save_record(
                    db, bad_text, origin="report", source_id="", status="draft", project="bad.md",
                )
            with self.subTest(bad_text=bad_text), self.assertRaises(ValueError):
                knowledge_vectors.save_and_embed(
                    db, vdb_path, bad_text, origin="report", source_id="", status="draft",
                    project="bad.md", embedder=_topic_embedder(),
                )
        self.assertEqual(db.execute("SELECT COUNT(*) FROM ideas").fetchone()[0], 0)

    # Stored ideas.record JSON omits 'text' and matches existing earlier-format rows on repeat import.
    def test_idea_record_excludes_text_and_matches_earlier_format(self) -> None:
        """Verify stored record omits 'text' and earlier format repeats cleanly."""
        db = knowledge_store.open_db_at(self.root / "rec_fmt" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        sid, ts, proj, text = "dddd00000001", "2027-01-04T10:00:00+00:00", "ops", "Earlier format note"
        digest = hashlib.sha256(text.encode()).hexdigest()
        item_id = knowledge_store.save_record(
            db, text, origin="hermes-dev", source_id=sid, status="draft",
            project=proj, source_time=ts, possible_projects=["ops", "lab"],
        )
        stored_raw = db.execute("SELECT record FROM ideas WHERE id = ?", (item_id,)).fetchone()[0]
        stored_json = json.loads(stored_raw)
        self.assertNotIn("text", stored_json)
        expected = json.dumps(
            {"id": sid, "possible_projects": ["ops", "lab"], "project": proj, "sha256": digest, "time": ts},
            sort_keys=True, ensure_ascii=True,
        )
        self.assertEqual(stored_raw, expected)

        legacy_sid, legacy_text = "dddd00000002", "Legacy row without text key"
        legacy_digest = hashlib.sha256(legacy_text.encode()).hexdigest()
        legacy_record = json.dumps(
            {"id": legacy_sid, "possible_projects": ["ops"], "project": proj, "sha256": legacy_digest, "time": ts},
            sort_keys=True, ensure_ascii=True,
        )
        with db:
            knowledge_store.insert_idea(db, {
                "id": "e" * 32, "origin": "hermes-dev", "source_id": legacy_sid, "text": legacy_text,
                "project": proj, "status": "draft", "source_time": ts, "imported_at": ts,
                "sha256": legacy_digest, "record": legacy_record,
            })
        row = knowledge_store.parse_idea_row(json.dumps({
            "id": legacy_sid, "time": ts, "project": proj, "possible_projects": ["ops"],
            "sha256": legacy_digest, "text": legacy_text,
        }, ensure_ascii=True).encode("utf-8"))
        self.assertEqual(knowledge_store.import_idea_row(db, row, "run-repeat", origin="hermes-dev"), "unchanged")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM held").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
