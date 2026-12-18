"""Synthetic checks, no campus documents needed."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit import canonical_id, compare, load_snapshot, reference_ids, summarize


def doc(i, text="正文", fmt="html", parent=None):
    return {"document_id": str(i), "canonical_url": f"https://example.org/{i}",
            "parent_url": parent, "source_type": "public_website", "source_id": "example",
            "title": "标题", "body": text, "body_sha256": sha256(text.encode()).hexdigest(),
            "parse_status": "complete" if text.strip() else "unreadable_scan", "format": fmt,
            "published_date": None, "collected_at": "2026-12-07T00:00:00Z"}


class AuditTests(unittest.TestCase):
    def test_counts_and_privacy(self):
        rows = [doc(1), doc(2), doc(3, "", "pdf"), doc(4, "", "pdf"), doc(5, "\ue000\ufffd")]
        a = summarize(rows, {"example", "uncovered"})
        self.assertEqual(a["coverage"]["absent"], 1)
        self.assertEqual(a["empty_body"]["total"], 2)
        self.assertEqual(a["exact_nonempty_body"], dict(groups=1, members=2, extra=1))
        self.assertEqual(a["same_source_title_empty_body"]["groups"], 1)
        self.assertEqual(a["signals"]["replacement_char"], 1)
        self.assertEqual(a["signals"]["private_use"], 1)
        output = json.dumps(a, ensure_ascii=False)
        for s in ["example", "uncovered", "正文", "标题", "https://"]:
            self.assertNotIn(s, output)

    def test_links_and_dates(self):
        rows = [doc(1), doc(2, "PDF", "pdf", "https://example.org/1"),
                doc(3, "PDF2", "pdf", "http://example.org/1#part"),
                doc(4, "PDF3", "pdf", "https://example.org/9"), doc(5, "PDF4", "pdf")]
        rows[0]["published_date"] = "2026-12-08"
        a = summarize(rows)
        self.assertEqual(a["dates"]["after_collection_day"], 1)
        self.assertEqual(a["attachment_parent"], dict(indexed_html=1, no_url=1, no_exact_html=2,
                                                       distinct_unmatched_urls=2, recovered_relaxed=1))

    def test_compare(self):
        a = compare([doc(1), doc(2)], [doc(1, ""), doc(3)])
        self.assertEqual(a, dict(previous_documents=2, added=1, removed=1, shared=1,
                                 changed_body=1, changed_status=1))

    def test_nonblank_attachments_without_text(self):
        rows = [doc(1, "   ", "pdf"), doc(2, "[幻灯片] 1\n——", "pptx"),
                doc(3, "[工作表] 1\n申请材料", "xlsx"), doc(4, "---")]
        a = summarize(rows)
        self.assertEqual(a["empty_body"]["total"], 1)
        self.assertEqual(a["attachments_without_text"],
                         {"total": 2, "nonblank_by_format": {"pptx": 1}})

    def test_reference_config(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "reference.yaml"
            path.write_text("sites:\n  - id: demo\nother:\n  - id: unrelated\n", encoding="utf-8")
            self.assertEqual(reference_ids(path), {"demo"})
            path.write_text("sites:\n  - id: demo\n  - id: demo\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                reference_ids(path)

    def test_manifest_and_tampering(self):
        rows = [doc(1)]
        raw = (json.dumps(rows[0]) + "\n").encode()
        data = dict(schema_version=2, kind="smoke", document_count=1, source_count=1,
                    input_sha256="0"*64, corpus_sha256=sha256(raw).hexdigest())
        for key, field in (("source", "source_id"), ("source_type", "source_type"),
                           ("format", "format"), ("parse_status", "parse_status")):
            data[key + "_counts"] = dict(Counter(r[field] for r in rows))
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / canonical_id(data)
            folder.mkdir()
            (folder / "manifest.json").write_text(json.dumps(dict(data, snapshot_id=folder.name)))
            corpus = folder / "documents.jsonl"
            corpus.write_bytes(raw)
            self.assertEqual(load_snapshot(folder), rows)
            corpus.write_bytes(raw.replace(b"example", b"changed"))
            with self.assertRaises(ValueError):
                load_snapshot(folder)
            corpus.write_bytes((json.dumps(doc(1) | {"body": "modified"}) + "\n").encode())
            with self.assertRaisesRegex(ValueError, "body fingerprint"):
                load_snapshot(folder)


if __name__ == "__main__":
    unittest.main()
