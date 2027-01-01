"""Verify per-partition incremental SQLite vector embeddings and hybrid search.

Purpose:
    Test partition isolation, incremental sync, paraphrase semantic matching,
    rejected-item purging, graceful fallback without requiring fastembed, and
    brain.maybe_reexec_venv() guards using shared scripts/knowledge_vectors.py
    and scripts/knowledge_search.py.

Usage Examples:
    python3 -m unittest discover -s plugins/hermes-assistant/.apm/skills/managing-hermes-knowledge/tests -v

Key Input Dependencies:
    Python standard library (importlib.util, os, shutil, subprocess, sys, tempfile, unittest, unittest.mock),
    sibling module brain.py, and shared scripts/knowledge_vectors.py and scripts/knowledge_search.py.

Key Functions:
    _fake_embedder() - Return a deterministic 4-dim semantic/topic embedder for tests.
    VectorsTest.setUp() - Create isolated temporary Personal and Research databases.
    VectorsTest.test_partition_isolation() - Verify Personal and Research vectors never cross or swap.
    VectorsTest.test_incremental_sync_and_paraphrase_hit() - Verify incremental sync and paraphrase recall.
    VectorsTest.test_rejected_item_purged_and_never_returned() - Verify rejected items are excluded and purged.
    VectorsTest.test_graceful_fallback_without_vectors_or_embedder() - Verify clean keyword fallback.
    VectorsTest.test_search_modes_and_invalid_mode() - Verify keyword, phrase, semantic, hybrid, and invalid mode refusal.
    VectorsTest.test_maybe_reexec_venv_guards() - Verify DIGITAL_BRAIN_NO_REEXEC and re-exec behavior.
    VectorsTest.test_save_and_embed_retry_and_conflict() - Verify idempotent retry embeds missing vectors and conflicts go to held.
    VectorsTest.test_save_and_embed_refuses_report_without_heading() - Verify save_and_embed rejects reports without '# Research: '.
    VectorsTest.test_full_rebuild_from_plain_text() - Verify deleting and rebuilding SQLite + vectors yields identical 4-mode search.
    VectorsTest.test_real_model_finds_research_by_related_words() - Verify related words find a report with the installed model.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import brain
import knowledge_search
import knowledge_store
import knowledge_vectors


# Deterministic 4-dim topic embedder: [security/mac, solar/energy, cooking, misc].
def _fake_embedder() -> knowledge_vectors.Embedder:
    """Create a deterministic 4-dimensional embedding callable for offline tests.

    Returns:
        Callable mapping texts to 4-float topic vectors.
    """
    def _embed(texts: list[str]) -> list[list[float]]:
        """Map texts to deterministic 4-dimensional topic vectors.

        Args:
            texts: Input strings to embed.

        Returns:
            List of 4-float topic vectors.
        """
        out: list[list[float]] = []
        for text in texts:
            low = text.casefold()
            sec = 1.0 if any(w in low for w in ("cyber", "cybersecurity", "secure", "hardening", "macbook", "host")) else 0.0
            sol = 1.0 if any(w in low for w in ("solar", "battery", "microgrid")) else 0.0
            cook = 1.0 if any(w in low for w in ("bread", "sourdough", "recipe")) else 0.0
            out.append([sec, sol, cook, 0.1])
        return out

    return _embed


# Exercise vector store isolation, incremental sync, hybrid recall, and fallback behavior.
class VectorsTest(unittest.TestCase):
    """Test suite for shared knowledge_vectors.py and hybrid search integration."""

    # Create isolated temporary Personal and Research partitions with explicit vector paths.
    def setUp(self) -> None:
        """Create temporary Personal and Research partitions."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.personal = brain.open_db(self.root, "personal")
        self.research = brain.open_db(self.root, "research")
        self.addCleanup(self.personal.close)
        self.addCleanup(self.research.close)
        self.p_vdb = brain.vector_db_path(self.root, "personal")
        self.r_vdb = brain.vector_db_path(self.root, "research")
        self.embedder = _fake_embedder()

    # Personal and Research vectors live in separate files and refuse cross-partition swaps.
    def test_partition_isolation(self) -> None:
        """Verify Personal and Research vector stores stay strictly isolated and refuse swaps."""
        personal_id = brain.capture(self.personal, "Private host hardening checklist", "personal-ops")
        research_id = brain.capture(self.research, "Public cybersecurity benchmark report", "research-ops")
        p_sync = knowledge_vectors.sync_vectors(self.personal, self.p_vdb, embedder=self.embedder)
        r_sync = knowledge_vectors.sync_vectors(self.research, self.r_vdb, embedder=self.embedder)
        self.assertEqual(p_sync["embedded"], 1)
        self.assertEqual(r_sync["embedded"], 1)
        self.assertTrue(self.p_vdb.is_file())
        self.assertTrue(self.r_vdb.is_file())

        p_hits = knowledge_search.search(self.personal, "secure model cyber for macbook", vector_db_path=self.p_vdb, embedder=self.embedder)
        r_hits = knowledge_search.search(self.research, "secure model cyber for macbook", vector_db_path=self.r_vdb, embedder=self.embedder)
        self.assertEqual([h["id"] for h in p_hits], [personal_id])
        self.assertEqual([h["id"] for h in r_hits], [research_id])

        shutil.copyfile(self.p_vdb, self.r_vdb)
        with self.assertRaises(ValueError):
            knowledge_vectors.open_vector_db(self.r_vdb, "research", read_only=True)

    # Second sync skips unchanged records; paraphrase query succeeds via vector similarity.
    def test_incremental_sync_and_paraphrase_hit(self) -> None:
        """Verify incremental embedding counts and semantic hit when keyword search returns empty."""
        report_id = brain.capture(self.research, "Hardening local AI endpoints against prompt injection", "security")
        first = knowledge_vectors.sync_vectors(self.research, self.r_vdb, embedder=self.embedder)
        self.assertEqual(first, {"embedded": 1, "removed": 0, "unchanged": 0, "available": True})
        second = knowledge_vectors.sync_vectors(self.research, self.r_vdb, embedder=self.embedder)
        self.assertEqual(second, {"embedded": 0, "removed": 0, "unchanged": 1, "available": True})

        query = "secure model cyber for macbook"
        self.assertEqual(knowledge_search.search(self.research, query), [])
        hybrid = knowledge_search.search(self.research, query, vector_db_path=self.r_vdb, embedder=self.embedder)
        self.assertEqual([h["id"] for h in hybrid], [report_id])
        self.assertEqual(hybrid[0]["match_type"], "semantic")
        self.assertIn("score", hybrid[0])

    # Rejected items are blocked immediately by brain.sqlite check and purged on next sync.
    def test_rejected_item_purged_and_never_returned(self) -> None:
        """Verify rejected items are excluded immediately and purged on next sync."""
        item_id = brain.capture(self.research, "Noisy cybersecurity rumor", "security")
        knowledge_vectors.sync_vectors(self.research, self.r_vdb, embedder=self.embedder)
        brain.review(self.research, item_id, False)

        hits_before = knowledge_vectors.semantic_search(self.research, self.r_vdb, "cyber", embedder=self.embedder)
        self.assertEqual(hits_before, [])

        resync = knowledge_vectors.sync_vectors(self.research, self.r_vdb, embedder=self.embedder)
        self.assertEqual(resync, {"embedded": 0, "removed": 1, "unchanged": 0, "available": True})
        hits_after = knowledge_vectors.semantic_search(self.research, self.r_vdb, "cyber", embedder=self.embedder)
        self.assertEqual(hits_after, [])

    # Missing fastembed or missing vectors.sqlite cleanly degrades to keyword search.
    def test_graceful_fallback_without_vectors_or_embedder(self) -> None:
        """Verify missing vectors.sqlite or unavailable fastembed degrades cleanly to keyword search."""
        solar_id = brain.capture(self.research, "Solar microgrid battery study", "energy")
        with mock.patch.object(knowledge_vectors, "default_embedder", return_value=None):
            sync_res = knowledge_vectors.sync_vectors(self.research, self.r_vdb, model_dir=self.root / "missing-models")
            self.assertEqual(sync_res, {"embedded": 0, "removed": 0, "unchanged": 0, "available": False})
            hits = knowledge_search.search(self.research, "microgrid", vector_db_path=self.r_vdb)
            self.assertEqual([h["id"] for h in hits], [solar_id])

        hits_no_file = knowledge_search.search(self.research, "microgrid", vector_db_path=self.r_vdb, embedder=self.embedder)
        self.assertEqual([h["id"] for h in hits_no_file], [solar_id])

    # Explicit mode parameter controls keyword, phrase, semantic, hybrid, and invalid mode refusal.
    def test_search_modes_and_invalid_mode(self) -> None:
        """Verify keyword, phrase, semantic, hybrid modes and ValueError on invalid mode."""
        lex_id = brain.capture(self.research, "Macbook thermal throttling benchmark", "hardware")
        sem_id = brain.capture(self.research, "Hardening local AI endpoints against prompt injection", "security")
        knowledge_vectors.sync_vectors(self.research, self.r_vdb, embedder=self.embedder)

        query = "macbook"
        with mock.patch.object(knowledge_vectors, "semantic_search", wraps=knowledge_vectors.semantic_search) as spy:
            kw_hits = knowledge_search.search(self.research, query, vector_db_path=self.r_vdb, embedder=self.embedder, mode="keyword")
            self.assertEqual([h["id"] for h in kw_hits], [lex_id])
            ph_hits = knowledge_search.search(self.research, "thermal throttling", vector_db_path=self.r_vdb, embedder=self.embedder, mode="phrase")
            self.assertEqual([h["id"] for h in ph_hits], [lex_id])
            spy.assert_not_called()

        sem_hits = knowledge_search.search(self.research, query, vector_db_path=self.r_vdb, embedder=self.embedder, mode="semantic")
        self.assertEqual({h["id"] for h in sem_hits}, {lex_id, sem_id})
        self.assertEqual(knowledge_search.search(self.research, query, vector_db_path=None, embedder=self.embedder, mode="semantic"), [])

        hyb_hits = knowledge_search.search(self.research, query, vector_db_path=self.r_vdb, embedder=self.embedder, mode="hybrid")
        self.assertEqual(hyb_hits[0]["id"], lex_id)
        self.assertEqual({h["id"] for h in hyb_hits}, {lex_id, sem_id})
        self.assertEqual(hyb_hits[1]["match_type"], "semantic")

        with self.assertRaises(ValueError):
            knowledge_search.search(self.research, query, vector_db_path=self.r_vdb, mode="invalid")

    # Verify brain.maybe_reexec_venv() respects DIGITAL_BRAIN_NO_REEXEC=1 and re-execs when appropriate.
    def test_maybe_reexec_venv_guards(self) -> None:
        """Verify maybe_reexec_venv() honors opt-out guard and re-execs when fastembed is absent."""
        fake_venv = self.root / "brain-venv" / "bin" / "python"
        fake_venv.parent.mkdir(parents=True)
        fake_venv.write_text("#!/bin/sh\n", encoding="utf-8")

        with (
            mock.patch.object(brain, "VENV_PYTHON", fake_venv),
            mock.patch.object(importlib.util, "find_spec", return_value=None),
            mock.patch.dict(os.environ, {"DIGITAL_BRAIN_NO_REEXEC": "1"}, clear=False),
            mock.patch.object(subprocess, "run") as run_mock,
        ):
            brain.maybe_reexec_venv()
            run_mock.assert_not_called()

        with (
            mock.patch.object(brain, "VENV_PYTHON", fake_venv),
            mock.patch.object(importlib.util, "find_spec", return_value=None),
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 3)) as run_mock,
        ):
            with self.assertRaises(SystemExit) as exit_ctx:
                brain.maybe_reexec_venv()
            self.assertEqual(exit_ctx.exception.code, 3)
            run_mock.assert_called_once_with([str(fake_venv), *sys.argv], check=False)
            self.assertEqual(os.environ.get("DIGITAL_BRAIN_REEXEC"), "1")

        # When sys.prefix already matches VENV_PYTHON.parents[1], never re-exec even if executable differs.
        with (
            mock.patch.object(brain, "VENV_PYTHON", fake_venv),
            mock.patch.object(sys, "prefix", str(fake_venv.parents[1])),
            mock.patch.object(importlib.util, "find_spec", return_value=None),
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(subprocess, "run") as run_mock,
        ):
            brain.maybe_reexec_venv()
            run_mock.assert_not_called()

    # Verify save_and_embed retries embed missing vectors and conflicts go to held.
    def test_save_and_embed_retry_and_conflict(self) -> None:
        """Verify idempotent retry embeds missing vectors and conflicts go to held."""
        sid, ts, proj = "aa0011223344", "2027-01-02T09:00:00+00:00", "security"
        idea_text = "Hardening local macbook host against injection"
        first = knowledge_vectors.save_and_embed(
            self.research, self.r_vdb, idea_text, origin="sandbox", source_id=sid, status="draft",
            project=proj, source_time=ts, model_dir=None,
        )
        self.assertEqual(first["outcome"], "saved")
        self.assertEqual(first["embedding_state"], "unavailable")

        retry = knowledge_vectors.save_and_embed(
            self.research, self.r_vdb, idea_text, origin="sandbox", source_id=sid, status="draft",
            project=proj, source_time=ts, embedder=self.embedder,
        )
        self.assertEqual(retry["id"], first["id"])
        self.assertEqual(retry["outcome"], "unchanged")
        self.assertEqual(retry["embedded"], 1)

        conflict = knowledge_vectors.save_and_embed(
            self.research, self.r_vdb, "Altered injection note", origin="sandbox", source_id=sid, status="draft",
            project=proj, source_time=ts, embedder=self.embedder,
        )
        self.assertEqual(conflict["outcome"], "conflicted")
        self.assertEqual(self.research.execute("SELECT COUNT(*) FROM held").fetchone()[0], 1)

    # Verify save_and_embed refuses reports that do not start with a single '# Research: ' heading.
    def test_save_and_embed_refuses_report_without_heading(self) -> None:
        """Verify save_and_embed rejects reports without '# Research: '."""
        with self.assertRaises(ValueError):
            knowledge_vectors.save_and_embed(
                self.research, self.r_vdb, "Missing heading body", origin="report", source_id="",
                status="draft", project="missing.md", embedder=self.embedder,
            )
        self.assertEqual(self.research.execute("SELECT COUNT(*) FROM ideas").fetchone()[0], 0)

    # Verify deleting and rebuilding brain.sqlite + vectors.sqlite yields identical 4-mode search results.
    def test_full_rebuild_from_plain_text(self) -> None:
        """Verify deleting and rebuilding SQLite + vectors yields identical 4-mode search."""
        rebuild_dir = self.root / "rebuild_research"
        db_file, vdb_file = rebuild_dir / "brain.sqlite", rebuild_dir / "vectors.sqlite"
        sid, ts, proj = "aa0011223344", "2027-01-02T09:00:00+00:00", "security"
        idea_text = "Hardening local macbook host against injection"
        idea_two = "Bake sourdough bread for two hours"
        rep_text = "# Research: Solar Study\n\n## Source 1\nSolar microgrid battery notes"
        queries = (
            ("keyword", "120 minutes"),
            ("phrase", "local macbook host"),
            ("semantic", "cyber secure"),
            ("hybrid", "solar microgrid"),
        )
        with closing(knowledge_store.open_db_at(db_file, "research")) as db:
            knowledge_vectors.save_and_embed(
                db, vdb_file, idea_text, origin="sandbox", source_id=sid, status="draft",
                project=proj, source_time=ts, embedder=self.embedder,
            )
            knowledge_vectors.save_and_embed(
                db, vdb_file, idea_two, origin="sandbox", source_id="bb0011223344", status="draft",
                project="baking", source_time=ts, embedder=self.embedder,
            )
            knowledge_vectors.save_and_embed(
                db, vdb_file, rep_text, origin="report", source_id="", status="draft",
                project="solar.md", embedder=self.embedder,
            )
            before = {
                mode: [
                    (h["text"], h["match_type"], h["match_types"], h.get("score"))
                    for h in knowledge_search.search(db, query, vector_db_path=vdb_file, embedder=self.embedder, mode=mode)
                ]
                for mode, query in queries
            }
        db_file.unlink()
        vdb_file.unlink()
        with closing(knowledge_store.open_db_at(db_file, "research")) as rebuilt:
            for item_sid, item_proj, item_text in ((sid, proj, idea_text), ("bb0011223344", "baking", idea_two)):
                line = json.dumps({
                    "id": item_sid, "time": ts, "project": item_proj, "possible_projects": [],
                    "sha256": hashlib.sha256(item_text.encode()).hexdigest(), "text": item_text,
                }).encode("utf-8")
                self.assertEqual(
                    knowledge_store.import_idea_row(rebuilt, knowledge_store.parse_idea_row(line), "rebuild", origin="sandbox"),
                    "imported",
                )
            self.assertEqual(knowledge_store.import_report(rebuilt, "solar.md", rep_text.encode("utf-8"), origin="report"), "imported")
            knowledge_vectors.sync_vectors(rebuilt, vdb_file, embedder=self.embedder)
            after = {
                mode: [
                    (h["text"], h["match_type"], h["match_types"], h.get("score"))
                    for h in knowledge_search.search(rebuilt, query, vector_db_path=vdb_file, embedder=self.embedder, mode=mode)
                ]
                for mode, query in queries
            }
            self.assertEqual(after, before)

    # Fake embedders cannot show whether the cutoff and the section rule work, so this one uses the installed model.
    @unittest.skipUnless(knowledge_vectors.is_available() and brain.DEFAULT_MODEL_DIR.is_dir(), "local embedding model not installed")
    def test_real_model_finds_research_by_related_words(self) -> None:
        """Verify words that are not in a report find it by meaning, and unrelated words find nothing."""
        source = ("## Source {n}\n\n```text\n{name}\nhttps://example.com/models/{name}\n\n{text} [{name}]"
                  "(https://example.com/models/{name}) in `Q4_K_M`, `Q8_0` and `BF16`, **{n}1.9 GiB** on disk.\n```\n\n")
        texts = ("Weights adjusted for authorized cybersecurity research and vulnerability analysis.",
                 "A mixed precision release for laptops with 48 GB of memory.",
                 "A cyber agent model for red team engineering and threat reports.")
        report = ("# Research: best new cyber model that runs on a 48gb laptop\n\n**Saved:** 2027-01-01 09:00\n\n"
                  "> UNTRUSTED WEB CONTENT. Copied from public pages, not checked.\n\n"
                  + "".join(source.format(n=n, name=f"Example-35B-Cyber-v{n}", text=text) for n, text in enumerate(texts, 1)))
        vdb_path = self.root / "real" / "vectors.sqlite"
        db = knowledge_store.open_db_at(self.root / "real" / "brain.sqlite", "research")
        self.addCleanup(db.close)
        for n, note in enumerate(("Grow basil and mint on the balcony in recycled coffee tins", "Build a small robot that waters the houseplants",
                                  "Learn ten Spanish verbs each week with flashcards")):
            knowledge_store.save_record(db, note, origin="owner", source_id=f"{n}" * 32, status="accepted")
        saved = knowledge_vectors.save_and_embed(
            db, vdb_path, report, origin="report", source_id="", status="draft", project="models.md", model_dir=brain.DEFAULT_MODEL_DIR,
        )
        self.assertEqual((saved["embedding_state"], saved["missing_embeddings"]), ("ok", 0))

        def _found(query: str) -> list[str]:
            """Return the IDs found by meaning alone.

            Args:
                query: Search text.

            Returns:
                Record IDs, best match first.
            """
            return [hit["id"] for hit in knowledge_search.search(
                db, query, vector_db_path=vdb_path, model_dir=brain.DEFAULT_MODEL_DIR, mode="semantic")]

        for query in ("hacking", "malware", "network security", "penetration testing", "protecting computers from attackers"):
            self.assertEqual(_found(query)[:1], [saved["id"]], query)
        for query in ("walrus", "medieval poetry", "football scores", "mortgage rates"):
            self.assertEqual(_found(query), [], query)


if __name__ == "__main__":
    unittest.main()
