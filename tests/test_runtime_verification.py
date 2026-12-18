"""Release-vs-runtime verification contracts, using synthetic data only."""
import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_snapshot import record
from ustc_know.cli import main
from ustc_know.corpus.snapshot import build_snapshot, read_manifest, verify_snapshot
from ustc_know.knowledge.index import build_knowledge
from ustc_know.retrieval.sqlite import build_index, verify_index, verify_index_identity


class RuntimeVerificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.raw = root / "input.jsonl"
        self.raw.write_text(json.dumps(record(), ensure_ascii=False) + "\n")
        self.snapshot = build_snapshot(self.raw, root / "snapshots", "full")
        self.index = build_index(self.snapshot, root / "indexes")
        self.knowledge = build_knowledge(self.snapshot, root / "knowledge")
        self.args = ["knowledge-feed", "--snapshot", str(self.snapshot),
                     "--index", str(self.index), "--knowledge", str(self.knowledge),
                     "--as-of", "2026-12-17", "--kind", "form"]

    def test_runtime_skips_full_scans_but_deep_keeps_them(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            with patch("ustc_know.cli.verify_snapshot", side_effect=AssertionError("full scan")), patch(
                    "ustc_know.cli.verify_index", side_effect=AssertionError("full scan")):
                self.assertEqual(main(self.args), 0)
        runtime = json.loads(out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(self.args + ["--verify-deep"]), 0)
        self.assertEqual(runtime, json.loads(out.getvalue()))

    def test_manifest_identity_mismatch_rejected(self):
        path = self.snapshot / "manifest.json"
        m = read_manifest(self.snapshot)
        m["document_count"] += 1
        path.write_text(json.dumps(m))
        with self.assertRaises(ValueError):
            read_manifest(self.snapshot)

    def test_index_corpus_identity_mismatch_rejected(self):
        with sqlite3.connect(self.index) as conn:
            conn.execute("UPDATE meta SET value = ? WHERE key = 'corpus_sha256'", ("0" * 64,))
        with self.assertRaises(ValueError):
            verify_index_identity(self.index, read_manifest(self.snapshot))
        with self.assertRaises(ValueError):
            main(self.args)

    def test_deep_detects_changed_corpus_runtime_reads_only_manifest(self):
        path = self.snapshot / "documents.jsonl"
        row = json.loads(path.read_text())
        row["body"] += "tampered"
        path.write_text(json.dumps(row) + "\n")
        self.assertEqual(read_manifest(self.snapshot)["snapshot_id"], self.snapshot.name)
        with self.assertRaises(ValueError):
            verify_snapshot(self.snapshot)
        with self.assertRaises(ValueError):
            main(self.args + ["--verify-deep"])

    def test_deep_detects_modified_index_records(self):
        with sqlite3.connect(self.index) as conn:
            raw = conn.execute("SELECT record FROM docs").fetchone()[0]
            row = json.loads(raw)
            row["body"] += "tampered"
            conn.execute("UPDATE docs SET record=?", (json.dumps(row) + "\n",))
        manifest = read_manifest(self.snapshot)
        verify_index_identity(self.index, manifest)
        with self.assertRaises(ValueError):
            verify_index(self.index, manifest)
