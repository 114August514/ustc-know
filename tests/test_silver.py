import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from test_snapshot import record
from ustc_know.corpus.snapshot import build_snapshot, digest, encoded, verify_snapshot
from ustc_know.evaluation.ir import evaluate_dataset, load_dataset
from ustc_know.evaluation.silver import ORAL_ALIASES, _available_in_split, build_silver_dataset
from ustc_know.retrieval.contract import Context, Result


class SilverLabelReuseTests(unittest.TestCase):
    def test_reuse_is_allowed_only_inside_the_assigned_split(self):
        assigned = {}
        self.assertTrue(_available_in_split("doc-a", "dev", assigned))
        assigned["doc-a"] = "dev"
        self.assertTrue(_available_in_split("doc-a", "dev", assigned))
        self.assertFalse(_available_in_split("doc-a", "held_out", assigned))


class SilverFingerprintTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        rows = []

        def add(title, body, source="cs", **fields):
            rows.append(dict(record(len(rows), source), title=title, content_text=body, **fields))

        # Six paired versions, twenty target/policy documents, aliases and forms.
        for i in range(6):
            for year in (2024, 2025):
                add(f"测试培养计划申请指南{i}", str(year) + "a" * 85, published_at=f"{year}-01-01")
        for i in range(20):
            add(f"测试政策申请办法{i}", "b" * 200)
        for _, aliases, sources, _ in ORAL_ALIASES:
            add(aliases[0], "c" * 60, min(sources) if sources else "cs")
        for i in range(10):
            add(f"测试申请表{i}", "d" * 60, f"forms{i}", doc_type="pdf")
        raw = self.root / "raw.jsonl"
        raw.write_bytes(b"".join(map(encoded, rows)))
        snapshot = build_snapshot(raw, self.root / "snapshots", "full")
        self.manifest = verify_snapshot(snapshot)
        payload = {**self.manifest, "records": {}}
        knowledge = self.root / "knowledge.json"
        knowledge.write_bytes(encoded({"payload": payload, "sha256": digest(encoded(payload))}))
        output = self.root / "silver"
        self.metadata = build_silver_dataset(snapshot, knowledge, output)
        self.queries = output / "queries.jsonl"
        self.qrels = output / "qrels.txt"
        self.metadata_path = output / "metadata.json"

    def load(self):
        return load_dataset(self.manifest, self.queries, self.qrels, self.metadata_path)

    def test_generated_fingerprints_survive_crlf_and_reach_both_reports(self):
        for path, key in ((self.queries, "queries_sha256"), (self.qrels, "qrels_sha256")):
            original = path.read_bytes()
            self.assertEqual(self.metadata[key], hashlib.sha256(original).hexdigest())
            path.write_bytes(original.replace(b"\n", b"\r\n"))
        dataset = self.load()
        # A slow backend startup must not cause a second read of either input.
        self.queries.unlink()
        self.qrels.unlink()
        for backend in ("sqlite", "hbase"):
            context = Context(self.manifest["snapshot_id"], backend)
            engine = Mock(context=context)
            engine.search.return_value = Result(context, 0, (), None)
            report = self.root / f"{backend}.json"
            result = evaluate_dataset(engine, dataset, backend=backend, run_path=self.root / "test.run",
                                      report_path=report, tag=backend)
            self.assertEqual(json.loads(report.read_bytes()), result)
            for key in ("dataset_id", "queries_sha256", "qrels_sha256", "corpus_sha256"):
                self.assertEqual(result[key], self.metadata[key])

    def test_same_count_query_edit_fails(self):
        lines = self.queries.read_bytes().splitlines(keepends=True)
        edited = {**json.loads(lines[0]), "query": "不同的查询"}
        lines[0] = (json.dumps(edited, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        self.queries.write_bytes(b"".join(lines))
        with self.assertRaisesRegex(ValueError, "queries_sha256 mismatch"):
            self.load()

    def test_same_count_grade_edit_fails(self):
        original = self.qrels.read_bytes()
        self.assertIn(b" 3\n", original)
        self.qrels.write_bytes(original.replace(b" 3\n", b" 2\n", 1))
        with self.assertRaisesRegex(ValueError, "qrels_sha256 mismatch"):
            self.load()

    def test_missing_fingerprints_require_regeneration(self):
        for key in ("queries_sha256", "qrels_sha256"):
            legacy = self.metadata.copy()
            del legacy[key]
            self.metadata_path.write_bytes(encoded(legacy))
            with self.assertRaisesRegex(ValueError, f"missing {key}.*regenerate"):
                self.load()

    def test_fingerprints_do_not_replace_metadata_checks(self):
        for key, value in (("dataset_id", ""), ("judgment_type", "unknown"), ("query_count", 59),
                           ("qrel_count", 0), ("snapshot_id", "x"), ("corpus_sha256", "x")):
            with self.subTest(key=key):
                self.metadata_path.write_bytes(encoded({**self.metadata, key: value}))
                with self.assertRaises(ValueError):
                    self.load()


if __name__ == "__main__":
    unittest.main()
