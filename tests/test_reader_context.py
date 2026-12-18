import json
from pathlib import Path
import unittest

from test_snapshot import record
from ustc_know.corpus.snapshot import import_record
from ustc_know.knowledge.context import retrieve
from ustc_know.knowledge.evidence import check_evidence


def document(n, body, title="虚构通知"):
    return import_record(dict(record(n), title=title, content_text=body))


class ReaderContextTests(unittest.TestCase):
    def test_single_body_preserves_every_nonblank_line_and_source_offsets(self):
        body = "首页\r\n\r\n  学号\t姓名  \r\ue000\n\t\n😀一\u2028二\n返回顶部"
        doc = document(1, body)
        mode, evidence = retrieve([doc], "这份材料说了什么？")
        self.assertEqual(mode, "full_text")
        self.assertEqual([(e.paragraph, e.quote) for e in evidence], [
            (1, "首页"), (3, "  学号\t姓名  "), (4, "\ue000"), (6, "😀一\u2028二"), (7, "返回顶部")
        ])
        self.assertTrue(all(check_evidence(doc, e) for e in evidence))
        self.assertEqual(retrieve([document(1, "\r\n\t ")], "摘要"), ("full_text", []))

    def test_long_body_searches_beyond_the_cutoff(self):
        body = "正文" * 6000
        mode, evidence = retrieve([document(1, body)], "结尾")
        self.assertEqual(mode, "full_text")
        self.assertEqual([e.quote for e in evidence], [body])
        doc = document(1, body + "结尾")
        mode, evidence = retrieve([doc], "结尾")
        self.assertEqual(mode, "bm25")
        self.assertEqual(len(evidence), 1)
        self.assertTrue(evidence[0].quote.endswith("结尾"))
        self.assertTrue(check_evidence(doc, evidence[0]))

    def test_token_crossing_a_long_line_boundary_keeps_exact_offsets(self):
        doc = document(1, "首行\r\n" + "." * 999 + "Astronomy 选修课")
        _, evidence = retrieve([doc, document(2, "其他")], "astronomy")
        self.assertEqual(len(evidence), 1)
        self.assertIn("Astronomy", evidence[0].quote)
        self.assertTrue(check_evidence(doc, evidence[0]))

    def test_demo_questions_retrieve_from_both_documents(self):
        demo = Path(__file__).resolve().parents[1] / "demo" / "campus.json"
        fixtures = json.loads(demo.read_text(encoding="utf-8"))["documents"]
        docs = [document(i, "\n".join(r["paragraphs"]), r["title"])
                for i, r in enumerate(fixtures)
                if r["path"] in {"teaching/transfer-2026", "aid/scholarship"}]
        by_id = {r["document_id"]: r for r in docs}
        self.assertEqual(len(by_id), 2)
        for question in ("转专业和奖学金分别需要哪些申请材料？", "请汇总所选材料的核心事项、时间和办理要求"):
            with self.subTest(question=question):
                mode, hits = retrieve(docs, question)
                self.assertEqual(mode, "bm25")
                self.assertEqual({e.document_id for e in hits[:2]}, set(by_id))
                self.assertLessEqual(len(hits), 12)
                self.assertTrue(all(check_evidence(by_id[e.document_id], e) for e in hits))
                if "转专业" in question:
                    self.assertTrue(any("最新成绩单" in e.quote for e in hits))
                    self.assertTrue(any("一项可核验成果" in e.quote for e in hits))

    def test_title_match_only_and_no_match_never_send_unmatched_documents(self):
        docs = [document(1, "周三开放", "C++"), document(2, "周四休息", "C#")]
        mode, hits = retrieve(docs, '“C++”')
        self.assertEqual(mode, "bm25")
        self.assertEqual([e.quote for e in hits], ["周三开放"])
        for question in ("", "？", "银河航线", '" OR *'):
            self.assertEqual(retrieve(docs, question), ("bm25", []))

    def test_bounded_results_cover_all_matching_documents(self):
        docs = [document(0, ("时间\n" * 20))] + [
            document(i, "时间" * 800) for i in range(1, 12)
        ]
        mode, hits = retrieve(docs, "时间")
        self.assertEqual(mode, "bm25")
        self.assertEqual(len(hits), 12)
        self.assertEqual({e.document_id for e in hits}, {r["document_id"] for r in docs})
        self.assertTrue(all(len(e.quote) <= 1000 for e in hits))
        self.assertEqual(retrieve(docs, "时间"), (mode, hits))

    def test_invalid_selection_rejected_even_when_query_would_match_nothing(self):
        doc = document(1, "说明")
        for docs in ([], [doc, doc], [document(i, "说明") for i in range(13)]):
            with self.assertRaises(ValueError):
                retrieve(docs, "摘要")
        for change in (dict(source_type="restricted"), dict(source_type=None),
                       dict(source_id="i_ustc"), dict(access_note="requires_authentication"),
                       dict(parse_status="metadata_only"), dict(body=None), dict(body="篡改")):
            bad = dict(doc, **change)
            for docs in ([bad], [document(2, "说明"), bad]):
                with self.subTest(change=change, count=len(docs)), self.assertRaises(ValueError):
                    retrieve(docs, "？")
