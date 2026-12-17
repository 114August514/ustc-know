import unittest
from test_snapshot import record
from ustc_know.corpus.snapshot import import_record
from ustc_know.corpus.candidate import choose, to_raw, selected_for_reparse, atomic_once

def parsed(body,status="complete",reasons=()):
    return dict(body=body,status=status,reasons=reasons)

class CandidateTests(unittest.TestCase):
    def old(self,body,status="complete"):
        return import_record(dict(record(),doc_type="pdf",content_text=body,parse_status=status))
    def test_roundtrip_all_metadata(self):
        old=self.old("旧内容")
        self.assertEqual(import_record(to_raw(old)),old)
    def test_restore_empty_with_explicit_partial(self):
        old=self.old("","unreadable_scan")
        new,action=choose(old,parsed("正文","partial",("ocr_page_budget",)))
        self.assertEqual(action,"recover_empty")
        self.assertEqual(new["parse_status"],"partial")
        self.assertNotEqual(new["body_sha256"],old["body_sha256"])
        self.assertEqual(new["document_id"],old["document_id"])
        self.assertIn("ocr_page_budget",new["parse_note"])
    def test_non_superset_and_failure_preserve_old(self):
        old=self.old("旧正文 原有课程")
        for p in (parsed("不同文本 更多内容"),parsed("", "failed"),parsed("原有课程","partial")):
            self.assertIs(choose(old,p)[0],old)
    def test_expansion_preserves_text(self):
        old=self.old("保留正文")
        new,action=choose(old,parsed("保留正文 新增课程"))
        self.assertEqual(action,"expand_preserved")
        self.assertIn(old["body"],new["body"])
    def test_only_marker_not_recovery(self):
        old=self.old("","metadata_only")
        self.assertIs(choose(old,parsed("[工作表] sheet1"))[0],old)
    def test_equivalent_status(self):
        old=self.old("原文","partial")
        new,action=choose(old,parsed("原文"))
        self.assertEqual((action,new["parse_status"]),("upgrade_equivalent","complete"))
        self.assertIs(choose(new,parsed("原文","partial"))[0],new)


    def test_recovery_selection_is_explicit(self):
        self.assertFalse(selected_for_reparse(self.old("正文"),"recovery"))
        self.assertTrue(selected_for_reparse(self.old("正文"),"all"))
        self.assertTrue(selected_for_reparse(self.old("","unreadable_scan"),"recovery"))
        self.assertTrue(selected_for_reparse(dict(self.old("正文"),format="xlsx"),"recovery"))
        self.assertFalse(selected_for_reparse(dict(self.old("正文"),format="html"),"all"))

    def test_write_once_never_overwrites(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as d:
            p=Path(d)/"record.json"
            atomic_once(p,b"first")
            atomic_once(p,b"first")
            with self.assertRaises(ValueError):atomic_once(p,b"second")
            self.assertEqual(p.read_bytes(),b"first")
