"""Verify automatic Research receipt ingestion and launchd plist generation.

Purpose:
    Exercise knowledge_schedule.py in isolated temporary directories without
    touching ~/DigitalBrain, ~/Library/LaunchAgents, or launchctl.

Usage Examples:
    python3 -m unittest discover -s tests -v

Key Input Dependencies:
    Python standard library, brain.py, and knowledge_schedule.py.

Key Functions:
    ScheduleTest.setUp() - Create isolated temporary workspace and DigitalBrain root.
    ScheduleTest._write_staged_receipt() - Stage ideas.jsonl, report, and private receipt.
    ScheduleTest.test_plist_watches_latest_receipt() - Verify LaunchAgent plist fields.
    ScheduleTest.test_run_ingest_auto_imports_and_renders_page() - Verify ingest, view.html, and idempotency.
    ScheduleTest.test_run_ingest_flags_coverage_warning_on_tamper() - Verify tamper returns 1 with warning.
    ScheduleTest.test_run_ingest_waits_cleanly_when_receipt_missing() - Verify missing receipt waits cleanly.
    ScheduleTest.test_run_ingest_skips_malformed_report_and_still_embeds() - Verify malformed report warns, skips, imports others, and embeds.
    ScheduleTest.test_embedding_states_ok_unavailable_and_failed() - Verify ok, unavailable, and failed embedding states.
    ScheduleTest.test_onnx_runtime_exception_recorded_as_failed() - Verify real ONNX Runtime Fail is caught and recorded.
"""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import brain
import knowledge_schedule
import knowledge_vectors


# Exercise knowledge_schedule.py in isolated temporary directories only.
class ScheduleTest(unittest.TestCase):
    """Verify plist configuration and isolated run_ingest behavior."""

    def setUp(self) -> None:
        """Create isolated temporary workspace and DigitalBrain root."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "DigitalBrain"
        self.space = self.base / "space"
        (self.space / "inbox").mkdir(parents=True)
        (self.space / "research").mkdir(parents=True)
        self.receipt_path = self.base / "latest-receipt.json"

    # Write bounded staged files and a private 0o600 host receipt in temp storage.
    def _write_staged_receipt(self, idea_text: str, report_text: str) -> tuple[Path, Path]:
        """Stage ideas.jsonl, report, and private receipt.

        Args:
            idea_text: Private idea text to stage.
            report_text: Private report body text to stage.

        Returns:
            (ideas_path, report_path).
        """
        idea_line = json.dumps({
            "id": "000000000001", "time": "2026-01-01T00:00:00+00:00",
            "project": "lab", "possible_projects": ["lab"],
            "sha256": hashlib.sha256(idea_text.encode("utf-8")).hexdigest(),
            "text": idea_text,
        })
        ideas_bytes = (idea_line + "\n").encode("utf-8")
        report_bytes = f"# Research: topic\n\n## Source 1\n{report_text}".encode("utf-8")
        ideas_path = self.space / "inbox" / "ideas.jsonl"
        report_path = self.space / "research" / "note.md"
        ideas_path.write_bytes(ideas_bytes)
        report_path.write_bytes(report_bytes)
        receipt = {
            "version": 1,
            "run_id": "sched-run-1",
            "origin": "hermes-dev",
            "workspace_dir": str(self.space),
            "complete": True,
            "counts": {"new": 2, "updated": 0, "same": 0, "conflict": 0, "refused": 0},
            "items": {
                "inbox/ideas.jsonl": {"sha256": hashlib.sha256(ideas_bytes).hexdigest(), "bytes": len(ideas_bytes), "outcome": "new"},
                "research/note.md": {"sha256": hashlib.sha256(report_bytes).hexdigest(), "bytes": len(report_bytes), "outcome": "new"},
            },
            "refused": [],
        }
        self.receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        self.receipt_path.chmod(0o600)
        return ideas_path, report_path

    # Verify LaunchAgent plist fields and brain-venv Python preference when present.
    def test_plist_watches_latest_receipt(self) -> None:
        """Verify LaunchAgent plist fields and brain-venv Python preference."""
        script = SCRIPTS / "knowledge_schedule.py"
        missing_venv = self.base / "missing-venv" / "bin" / "python"
        with mock.patch.object(brain, "VENV_PYTHON", missing_venv):
            plist = knowledge_schedule.plist_data(script, self.receipt_path)
            self.assertEqual(plist["Label"], knowledge_schedule.LABEL)
            self.assertEqual(plist["WatchPaths"], [str(self.receipt_path)])
            self.assertEqual(plist["StartInterval"], 900)
            self.assertEqual(plist["Umask"], 0o077)
            self.assertEqual(plist["ProgramArguments"],
                             [sys.executable, str(script), "run", "--receipt", str(self.receipt_path)])

        present_venv = self.base / "brain-venv" / "bin" / "python"
        present_venv.parent.mkdir(parents=True)
        present_venv.write_text("#!/bin/sh\n", encoding="utf-8")
        with mock.patch.object(brain, "VENV_PYTHON", present_venv):
            venv_plist = knowledge_schedule.plist_data(script, self.receipt_path)
            self.assertEqual(venv_plist["ProgramArguments"],
                             [str(present_venv), str(script), "run", "--receipt", str(self.receipt_path)])

    # Verify auto-import, view.html generation, Personal isolation, and idempotent re-runs.
    def test_run_ingest_auto_imports_and_renders_page(self) -> None:
        """Verify ingest, view.html rendering, Personal isolation, and idempotency."""
        secret_idea = "Secret staged idea marker"
        secret_report = "Secret staged report marker"
        self._write_staged_receipt(secret_idea, secret_report)
        code = knowledge_schedule.run_ingest(self.root, self.receipt_path)
        self.assertEqual(code, 0)
        self.assertFalse((self.root / "personal" / "brain.sqlite").exists())
        with closing(brain.open_db(self.root, "research")) as db:
            hits = brain.find(db, "")
            self.assertEqual(len(hits), 2)
        view_html = (self.root / "research" / "view.html").read_text(encoding="utf-8")
        self.assertIn(secret_idea, view_html)
        status_text = (self.root / "research" / "ingest-status.json").read_text(encoding="utf-8")
        status = json.loads(status_text)
        self.assertEqual(status["status"], "ok")
        self.assertEqual(status["counts"]["ideas_imported"], 1)
        self.assertEqual(status["counts"]["reports_imported"], 1)
        self.assertNotIn(secret_idea, status_text)
        self.assertNotIn(secret_report, status_text)
        # Second run on unchanged receipt must be idempotent.
        self.assertEqual(knowledge_schedule.run_ingest(self.root, self.receipt_path), 0)
        second_status = json.loads((self.root / "research" / "ingest-status.json").read_text(encoding="utf-8"))
        self.assertEqual(second_status["counts"]["ideas_imported"], 0)
        self.assertEqual(second_status["counts"]["reports_imported"], 0)
        self.assertEqual(second_status["counts"]["ideas_unchanged"], 1)
        self.assertEqual(second_status["counts"]["reports_unchanged"], 1)

    def test_run_ingest_flags_coverage_warning_on_tamper(self) -> None:
        """Verify tampered staged file returns 1 and records coverage_warning without importing."""
        _, report_path = self._write_staged_receipt("Clean idea", "Original report")
        report_path.write_bytes(b"# Research: topic\n\n## Source 1\nTampered report")
        code = knowledge_schedule.run_ingest(self.root, self.receipt_path)
        self.assertEqual(code, 1)
        status = json.loads((self.root / "research" / "ingest-status.json").read_text(encoding="utf-8"))
        self.assertTrue(status["coverage_warning"])
        self.assertEqual(status["counts"]["mismatches"], 1)
        with closing(brain.open_db(self.root, "research")) as db:
            self.assertEqual(len(brain.find(db, "Tampered")), 0)

    def test_run_ingest_waits_cleanly_when_receipt_missing(self) -> None:
        """Verify missing receipt returns 0 and records waiting."""
        code = knowledge_schedule.run_ingest(self.root, self.receipt_path)
        self.assertEqual(code, 0)
        status = json.loads((self.root / "research" / "ingest-status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "waiting")
        self.assertFalse(status["coverage_warning"])

    # One malformed report between two valid files must warn without leaking text, skip only itself, and still embed.
    def test_run_ingest_skips_malformed_report_and_still_embeds(self) -> None:
        """Verify malformed report between two valid files is refused while others import and embed."""
        idea_text = "Valid idea beside malformed report"
        idea_line = json.dumps({
            "id": "000000000001", "time": "2026-01-01T00:00:00+00:00",
            "project": "lab", "possible_projects": ["lab"],
            "sha256": hashlib.sha256(idea_text.encode("utf-8")).hexdigest(),
            "text": idea_text,
        })
        ideas_bytes = (idea_line + "\n").encode("utf-8")
        bad_secret = "SECRET_PRIVATE_MALFORMED_BODY"
        bad_bytes = f"Wrong first heading\n\n{bad_secret}".encode("utf-8")
        good_bytes = b"# Research: Good Report\n\n## Source 1\nValid report body"
        (self.space / "inbox" / "ideas.jsonl").write_bytes(ideas_bytes)
        (self.space / "research" / "bad.md").write_bytes(bad_bytes)
        (self.space / "research" / "good.md").write_bytes(good_bytes)
        receipt = {
            "version": 1, "run_id": "sched-bad-rep-1", "origin": "hermes-dev",
            "workspace_dir": str(self.space), "complete": True,
            "counts": {"new": 3, "updated": 0, "same": 0, "conflict": 0, "refused": 0},
            "items": {
                "inbox/ideas.jsonl": {"sha256": hashlib.sha256(ideas_bytes).hexdigest(), "bytes": len(ideas_bytes), "outcome": "new"},
                "research/bad.md": {"sha256": hashlib.sha256(bad_bytes).hexdigest(), "bytes": len(bad_bytes), "outcome": "new"},
                "research/good.md": {"sha256": hashlib.sha256(good_bytes).hexdigest(), "bytes": len(good_bytes), "outcome": "new"},
            },
            "refused": [],
        }
        self.receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        self.receipt_path.chmod(0o600)

        fake = lambda texts: [[1.0, 0.0, 0.0, 0.0] for _ in texts]
        err_buf = io.StringIO()
        with mock.patch.object(knowledge_vectors, "default_embedder", return_value=fake), redirect_stderr(err_buf):
            code = knowledge_schedule.run_ingest(self.root, self.receipt_path)
        self.assertEqual(code, 1)
        warning = err_buf.getvalue()
        self.assertIn("Warning: refused research/bad.md:", warning)
        self.assertNotIn(bad_secret, warning)
        with closing(brain.open_db(self.root, "research")) as db:
            self.assertEqual(len(brain.find(db, "")), 2)
        st = json.loads((self.root / "research" / "ingest-status.json").read_text(encoding="utf-8"))
        self.assertTrue(st["coverage_warning"])
        self.assertEqual(st["counts"]["skipped_refused"], 1)
        self.assertEqual(st["counts"]["ideas_imported"], 1)
        self.assertEqual(st["counts"]["reports_imported"], 1)
        self.assertEqual(st["counts"]["vectors_embedded"], 2)
        self.assertEqual(st["counts"]["missing_embeddings"], 0)

    # Verify ingest succeeds while accurately reporting ok, unavailable, and failed embedding states.
    def test_embedding_states_ok_unavailable_and_failed(self) -> None:
        """Verify ok, unavailable, and failed embedding states and missing_embeddings counts."""
        self._write_staged_receipt("Idea for embedding state test", "Report for embedding state test")
        # 1. unavailable (embedder absent): ingest succeeds, missing_embeddings == 2.
        with mock.patch.object(knowledge_vectors, "default_embedder", return_value=None):
            self.assertEqual(knowledge_schedule.run_ingest(self.root, self.receipt_path), 0)
        st = json.loads((self.root / "research" / "ingest-status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["embedding_state"], "unavailable")
        self.assertEqual(st["counts"]["vectors_embedded"], 0)
        self.assertEqual(st["counts"]["missing_embeddings"], 2)
        self.assertNotIn("embedding_error", st)

        # 2. failed (sync raises): ingest still succeeds, error recorded, missing_embeddings == 2.
        with mock.patch.object(knowledge_vectors, "sync_vectors", side_effect=RuntimeError("boom")):
            self.assertEqual(knowledge_schedule.run_ingest(self.root, self.receipt_path), 0)
        st = json.loads((self.root / "research" / "ingest-status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["embedding_state"], "failed")
        self.assertEqual(st["embedding_error"], "RuntimeError")
        self.assertEqual(st["counts"]["missing_embeddings"], 2)

        # 3. ok (fake embedder embeds both): missing_embeddings == 0.
        fake = lambda texts: [[1.0, 0.0, 0.0, 0.0] for _ in texts]
        with mock.patch.object(knowledge_vectors, "default_embedder", return_value=fake):
            self.assertEqual(knowledge_schedule.run_ingest(self.root, self.receipt_path), 0)
        st = json.loads((self.root / "research" / "ingest-status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["embedding_state"], "ok")
        self.assertEqual(st["counts"]["vectors_embedded"], 2)
        self.assertEqual(st["counts"]["missing_embeddings"], 0)
        self.assertNotIn("embedding_error", st)

    # ONNX Runtime Fail derives from Exception (not RuntimeError); ingest must still record failed status.
    def test_onnx_runtime_exception_recorded_as_failed(self) -> None:
        """Verify real ONNX Runtime Fail is caught, recorded as failed, and keeps imported notes."""
        try:
            from onnxruntime.capi.onnxruntime_pybind11_state import Fail as OrtFail
        except ImportError:
            self.skipTest("onnxruntime not installed in this interpreter")
        self.assertFalse(issubclass(OrtFail, RuntimeError))
        self._write_staged_receipt("ONNX idea test", "ONNX report test")
        with mock.patch.object(knowledge_vectors, "sync_vectors", side_effect=OrtFail("simulated onnx failure")):
            code = knowledge_schedule.run_ingest(self.root, self.receipt_path)
        self.assertEqual(code, 0)
        with closing(brain.open_db(self.root, "research")) as db:
            self.assertEqual(len(brain.find(db, "")), 2)
        st = json.loads((self.root / "research" / "ingest-status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["embedding_state"], "failed")
        self.assertEqual(st["embedding_error"], "Fail")
        self.assertEqual(st["counts"]["missing_embeddings"], 2)
