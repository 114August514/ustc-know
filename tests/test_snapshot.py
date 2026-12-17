import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from ustc_know.corpus.snapshot import SnapshotError, build_snapshot, verify_snapshot


def record(n=1, source="cs"):
    url = f"https://example.edu.cn/{n}"
    return dict(doc_id=hashlib.sha1(url.encode()).hexdigest()[:16],
                canonical_url=url, site_id=source, site_name="Synthetic source",
                dept_type="college", doc_type="html", title="Synthetic title",
                published_at="2026-01-01", collected_at="2026-01-02T00:00:00Z",
                content_text="Example body", file_size=12, parse_status="complete")


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.input = self.root / "input.jsonl"
        self.output = self.root / "snapshots"

    def write(self, records):
        self.input.write_text("".join(json.dumps(r) + "\n" for r in records))

    def test_deterministic_isolated_and_rebuild(self):
        self.write([record(), record(2, "catalog"), record(3, "i_ustc")])
        first = build_snapshot(self.input, self.output, "full")
        self.assertEqual(first, build_snapshot(self.input, self.output, "full"))
        old_bytes = (first / "documents.jsonl").read_bytes()
        smoke = build_snapshot(self.input, self.output, "smoke")
        self.assertNotEqual(first, smoke)
        m = verify_snapshot(first)
        self.assertEqual(m["source_count"], 3)
        self.assertEqual(m["source_type_counts"], {"public_website": 1, "public_api": 1, "restricted": 1})
        self.write([record()])
        second = build_snapshot(self.input, self.output, "full")
        self.assertNotEqual(first, second)
        self.assertEqual(verify_snapshot(second)["document_count"], 1)
        self.assertEqual((first / "documents.jsonl").read_bytes(), old_bytes)

    def test_duplicate_or_invalid_never_publishes(self):
        for rows in ([record(), record()], [dict(record(), doc_id="wrong")], []):
            self.write(rows)
            with self.assertRaises(SnapshotError):
                build_snapshot(self.input, self.output, "full")
        self.assertFalse(self.output.exists())

    def test_tampering_is_rejected(self):
        self.write([record()])
        p = build_snapshot(self.input, self.output, "full")
        f = p / "documents.jsonl"
        f.write_bytes(f.read_bytes().replace(b"Example body", b"Changed body"))
        with self.assertRaises(SnapshotError):
            verify_snapshot(p)
        with self.assertRaises(SnapshotError):
            build_snapshot(self.input, self.output, "full")

    def test_changed_record_preserves_old_snapshot(self):
        self.write([record()])
        old = build_snapshot(self.input, self.output, "full")
        self.write([dict(record(), content_text="Updated body")])
        new = build_snapshot(self.input, self.output, "full")
        self.assertNotEqual(old, new)
        self.assertNotEqual(verify_snapshot(old)["corpus_sha256"], verify_snapshot(new)["corpus_sha256"])


if __name__ == "__main__":
    unittest.main()
