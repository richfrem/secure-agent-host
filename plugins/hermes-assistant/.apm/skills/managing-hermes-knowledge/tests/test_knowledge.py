"""Check the persistent command interface across processes.

Purpose:
    Verify the actual terminal commands against isolated test homes.
Usage Examples:
    python3 -m unittest discover -s tests
Key Input Dependencies:
    Python with sqlite3 and the bundled test fixtures.
Key Functions:
    Commands.setUp() - Create isolated home directories.
    Commands.call() - Invoke one command with controlled standard input.
    Commands.test_history() - Verify persistence and recall.
    Commands.test_duration() - Exercise strict keyword duration matching without crossing partitions.
    Commands.test_hybrid_semantic_label() - Verify hybrid mode labels semantic hits as 'semantic'.
    Commands.test_export() - Check portable scope.
    Commands.test_backup() - Check restore identity and overwrite refusal.
    Commands.test_report() - Check real file routing and linked results.
    Commands.test_import_receipt_requires_research_and_defaults_path() - Enforce --research, zero-prompt default, and --file path.
    Commands.test_research_query_flag() - Enforce --research on --query and return Research matches.
    Commands.test_dedupe_cli() - Verify --research dedupe hides pre-existing duplicates.
    Commands.test_unavailable_model_warns_stderr_and_saves_note() - Verify unavailable model warns stderr and keeps note.
    Commands.test_onnx_runtime_exception_warns_stderr_and_saves_note() - Verify ONNX Fail warns stderr and keeps note.
"""
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
CLI = HERE.parent / "scripts/knowledge.py"


# No invocation sees an owner library or active workspace.
class Commands(unittest.TestCase):
    """Exercise separate invocations under independent home directories."""

    def setUp(self) -> None:
        """Make private directories for each run."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.other = self.home / "other"
        self.other.mkdir(mode=0o700)

    # Use the real script and interpreter, with no shell involved.
    def call(self, command: str, data: str = "", fail: bool = False, other: bool = False) -> str:
        """Read a local command result.

        Args:
            command: Command and optional research flag.
            data: Input lines.
            fail: Expect a refusal.
            other: Use the restore home.
        """
        env = dict(os.environ, HOME=str(self.other if other else self.home), DIGITAL_BRAIN_NO_REEXEC="1")
        run = subprocess.run([sys.executable, str(CLI), *command.split()], input=data,
                             capture_output=True, text=True, env=env, timeout=15)
        self.assertEqual(run.returncode != 0, fail, run.stderr)
        return run.stdout

    def test_history(self) -> None:
        """An alias and two decisions persist across process restarts."""
        result = self.call("capture", "Morning reading\nnews\n")
        key = json.loads(result[result.index("{"):])["id"]
        self.call("alias", f"{key}\nbreakfast\n")
        self.assertIn(key, self.call("find", "breakfast\n"))
        self.assertNotIn(key, self.call("--research find", "breakfast\n", fail=True))
        self.call("decide", f"{key}\nTry audio\n")
        self.call("decide", f"{key}\nPause\n")
        self.assertIn('"supersedes": 1', self.call("show", key + "\n"))

    def test_backup(self) -> None:
        """Restore into a new home only and refuse a swapped backup."""
        path = str(self.home / "safe.sqlite") + "\n"
        self.call("capture", "A lasting note\n\n")
        self.call("backup", path)
        self.call("backup", path, fail=True)
        self.call("restore", path, fail=True)
        self.call("--research restore", path, fail=True, other=True)
        self.call("restore", path, other=True)
        self.assertIn("A lasting note", self.call("find", "lasting\n", other=True))

    # The two input formats enter through the same terminal command.
    def test_report(self) -> None:
        """Import actual files, review, link and replay."""
        note = self.home / "reading.md"
        note.write_text("# Research: testing\n\n## Source 1\nSample excerpt")
        self.call("import", str(note), fail=True)
        self.assertFalse((self.home / "DigitalBrain/personal").exists())
        self.call("--research import", str(note))
        self.assertIn('"unchanged": 1', self.call("--research import", str(note)))
        self.call("--research import", str(HERE / "fixtures/ideas.jsonl"))
        rows = json.loads(self.call("--research drafts"))
        self.assertEqual(len(rows), 3)
        first, second = rows[0]["id"], rows[1]["id"]
        self.call("--research link", f"{first}\nrelated\n{second}\n")
        self.assertIn(second, self.call("--research show", first))
        self.call("--research page")
        self.assertIn("Sample excerpt", (self.home / "DigitalBrain/research/view.html").read_text())
        self.call("--research reject", first)
        self.assertFalse((self.home / "DigitalBrain/research/view.html").exists())

    def test_export(self) -> None:
        """Export exactly one partition to a new file."""
        self.call("capture", "Blue paper\nnotes\n")
        self.call("--research capture", "Red paper\nnotes\n")
        output = self.home / "notes.json"
        self.call("export", str(output))
        self.assertIn("Blue paper", output.read_text())
        self.assertNotIn("Red paper", output.read_text())
        self.call("export", str(output), fail=True)

    def test_duration(self) -> None:
        """Match equivalent time units strictly in keyword mode without crossing partitions."""
        self.call("capture", "Leave the dough for two hours.\nfood\n")
        self.call("--research capture", "Lab test lasts two hours.\nlab\n")
        hits = self.call("find --mode keyword", "120 minutes\n")
        self.assertIn("dough", hits)
        self.assertNotIn("Lab test", hits)
        self.assertNotIn("dough", self.call("find --mode keyword", "three hours\n"))

    # Semantic-only hits returned through hybrid mode must carry match_type='semantic' and score.
    def test_hybrid_semantic_label(self) -> None:
        """Verify hybrid mode returns the semantic match label and score on semantic hits."""
        sys.path.insert(0, str(HERE.parent / "scripts"))
        import brain
        import knowledge_search
        import knowledge_vectors

        root = self.home / "DigitalBrain"
        embedder = lambda texts: [[1.0, 0.0] if ("hardening" in t.casefold() or "security" in t.casefold()) else [0.0, 1.0] for t in texts]
        with closing(brain.open_db(root, "research")) as db:
            item_id = brain.capture(db, "Hardening local endpoints", "ops")
            vdb_path = brain.vector_db_path(root, "research")
            knowledge_vectors.sync_vectors(db, vdb_path, embedder=embedder)
            hits = knowledge_search.search(db, "security posture", vector_db_path=vdb_path, embedder=embedder, mode="hybrid")
            self.assertEqual([h["id"] for h in hits], [item_id])
            self.assertEqual(hits[0]["match_type"], "semantic")
            self.assertEqual(hits[0]["match_types"], ["semantic"])
            self.assertIn("score", hits[0])

    # Verify CLI --research guard, zero-prompt default receipt, and --file flag.
    def test_import_receipt_requires_research_and_defaults_path(self) -> None:
        """Refuse import-receipt without --research, default with zero prompt, and accept --file."""
        self.call("import-receipt", fail=True)
        space = self.home / "space"
        (space / "research").mkdir(parents=True)
        note = b"# Research: cli\n\n## Source 1\nCLI receipt test"
        (space / "research/cli.md").write_bytes(note)
        state = self.home / "Library" / "Application Support" / "secure-agent-host"
        state.mkdir(parents=True, mode=0o700)
        receipt = {
            "version": 1,
            "run_id": "cli-run-1",
            "origin": "hermes-dev",
            "workspace_dir": str(space),
            "complete": True,
            "counts": {"new": 1, "updated": 0, "same": 0, "conflict": 0, "refused": 0},
            "items": {"research/cli.md": {"sha256": hashlib.sha256(note).hexdigest(), "bytes": len(note), "outcome": "new"}},
            "refused": [],
        }
        latest = state / "latest-receipt.json"
        latest.write_text(json.dumps(receipt), encoding="utf-8")
        latest.chmod(0o600)
        output = self.call("--research import-receipt")
        parsed = json.loads(output[output.index("{"):])
        self.assertTrue(parsed["complete"])
        self.assertFalse(parsed["coverage_warning"])
        self.assertEqual(parsed["reports"]["research/cli.md"]["imported"], 1)
        custom = self.home / "custom-receipt.json"
        custom.write_text(json.dumps(receipt), encoding="utf-8")
        custom.chmod(0o600)
        again = json.loads(self.call(f"--research import-receipt --file {custom}"))
        self.assertEqual(again["reports"]["research/cli.md"]["unchanged"], 1)
        self.call(f"--research import-receipt --file {self.home / 'missing.json'}", fail=True)

    # Verify --query is restricted to --research find and works non-interactively.
    def test_research_query_flag(self) -> None:
        """Refuse --query without --research and return matching Research records."""
        self.call("capture", "Personal note alpha\n\n")
        self.call("--research capture", "Research note alpha\n\n")
        self.call("find --query alpha", fail=True)
        self.call("--research capture --query alpha", fail=True)
        hits = json.loads(self.call("--research find --query alpha --mode keyword"))
        self.assertEqual(len(hits), 1)
        self.assertIn("Research note alpha", hits[0]["text"])

    # Seed two pre-existing same-origin duplicates directly and invoke --research dedupe via CLI.
    def test_dedupe_cli(self) -> None:
        """Invoke --research dedupe to hide duplicate records and clear stale view.html."""
        self.call("--research capture", "Initial seed\n\n")
        db_path = self.home / "DigitalBrain" / "research" / "brain.sqlite"
        with sqlite3.connect(db_path) as conn:
            digest = hashlib.sha256(b"CLI duplicate text").hexdigest()
            for item_id, sid, imp_at in (
                ("a" * 32, "000000000001", "2026-01-01T00:00:00+00:00"),
                ("b" * 32, "000000000002", "2026-01-02T00:00:00+00:00"),
            ):
                conn.execute("INSERT INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?)", (
                    item_id, "hermes-dev", sid, "CLI duplicate text", "", "draft", imp_at, imp_at, digest, ""))
        self.call("--research page")
        output = self.call("--research dedupe")
        parsed = json.loads(output[output.index("{"):])
        self.assertEqual(parsed, {"groups": 1, "hidden": 1, "kept_ids": ["a" * 32], "hidden_ids": ["b" * 32]})
        self.assertFalse((self.home / "DigitalBrain/research/view.html").exists())
        self.assertEqual(len(json.loads(self.call("--research drafts"))), 1)

    # Missing local model must warn on stderr with state=unavailable while keeping the saved note.
    def test_unavailable_model_warns_stderr_and_saves_note(self) -> None:
        """Verify missing embedding model prints stderr warning and keeps the saved note."""
        sys.path.insert(0, str(HERE.parent / "scripts"))
        import brain
        import knowledge
        import knowledge_vectors

        root = self.home / "DigitalBrain"
        err_buf = io.StringIO()
        with closing(brain.open_db(root, "research")) as db:
            with mock.patch("builtins.input", side_effect=["Note saved while model missing", "lab"]), \
                 mock.patch.object(knowledge_vectors, "default_embedder", return_value=None), \
                 redirect_stderr(err_buf):
                result = knowledge.action(db, root, "capture")
            self.assertIn("id", result)
            self.assertEqual(len(brain.find(db, "model missing")), 1)
        warning = err_buf.getvalue()
        self.assertIn("not embedded", warning)
        self.assertIn("state=unavailable", warning)
        self.assertIn("missing=1", warning)

    # ONNX Runtime Fail must warn on stderr without losing the saved note in knowledge.py.
    def test_onnx_runtime_exception_warns_stderr_and_saves_note(self) -> None:
        """Verify real ONNX Runtime Fail prints a stderr warning and keeps the saved note."""
        try:
            from onnxruntime.capi.onnxruntime_pybind11_state import Fail as OrtFail
        except ImportError:
            self.skipTest("onnxruntime not installed in this interpreter")
        self.assertFalse(issubclass(OrtFail, RuntimeError))
        sys.path.insert(0, str(HERE.parent / "scripts"))
        import brain
        import knowledge
        import knowledge_vectors

        root = self.home / "DigitalBrain"
        err_buf = io.StringIO()
        with closing(brain.open_db(root, "research")) as db:
            with mock.patch("builtins.input", side_effect=["Note saved during ONNX failure", "lab"]), \
                 mock.patch.object(knowledge_vectors, "sync_vectors", side_effect=OrtFail("simulated onnx failure")), \
                 redirect_stderr(err_buf):
                result = knowledge.action(db, root, "capture")
            self.assertIn("id", result)
            self.assertEqual(len(brain.find(db, "ONNX failure")), 1)
        warning = err_buf.getvalue()
        self.assertIn("not embedded", warning)
        self.assertIn("Fail", warning)
