import json
import tempfile
import unittest
from pathlib import Path

from test_snapshot import record
from ustc_know.corpus.snapshot import build_snapshot
from ustc_know.retrieval.analyzer import normalize, terms, plan_query
from ustc_know.retrieval.contract import Query
from ustc_know.retrieval.sqlite import build_index, SQLiteRetrieval


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def index(self, rows):
        source = self.root / "input.jsonl"
        source.write_text("".join(json.dumps(r) + "\n" for r in rows))
        snapshot = build_snapshot(source, self.root / "snapshots", "full")
        path = build_index(snapshot, self.root / "indexes")
        return SQLiteRetrieval(path, snapshot.name)

    def test_exact_phrase_synonyms_and_single_character(self):
        r = self.index([dict(record(1), title="转专业申请", content_text="保研 GPA A+"),
                        dict(record(2), title="专业介绍", content_text="专业 A C++"),
                        dict(record(3), title="推免办法", content_text="绩点")])
        self.assertEqual(r.search(Query("转专业")).total, 1)
        self.assertEqual(r.search(Query("保研")).total, 2)
        self.assertEqual(r.search(Query("GPA")).total, 2)
        self.assertEqual(r.search(Query('"保研"')).total, 1)
        self.assertEqual(r.search(Query("A+")).total, 1)
        self.assertEqual(r.search(Query("转")).total, 1)
        self.assertIn("转专", terms("转专业"))
        self.assertEqual(plan_query("保研")[0].variants[1], "推免")
        self.assertIn("基本医疗保险",plan_query("医保报销")[0].variants)
        self.assertIn("校园班车",plan_query("校车")[0].variants)
        self.assertIn("放弃课程修读",plan_query("退课")[0].variants)
        self.assertIn("专业调整",plan_query("转专业")[0].variants)

    def test_procedure_question_spacing_and_literal_contract(self):
        r = self.index([dict(record(1), title="校园通行申请"),
                        dict(record(2), title="如何办理其他手续"),
                        dict(record(3), title="校园通行", content_text="申请"),
                        dict(record(4), title="推免办法"),
                        dict(record(5), title="实验室预约", content_text="如何办理实验室预约")])
        for q in ("如何办理 校园通行申请", "如何办理校园通行申请",
                  "怎么办理校园通行申请？", "如何办理　校园通行申请?"):
            with self.subTest(q=q):
                self.assertEqual(plan_query(q), plan_query("校园通行申请"))
                self.assertEqual([h.document_id for h in r.search(Query(q)).hits], [record(1)["doc_id"]])
        self.assertEqual(r.search(Query('"如何办理校园通行申请"')).total, 0)
        self.assertEqual(r.search(Query('"如何办理实验室预约"')).total, 1)
        self.assertEqual(r.search(Query('如何办理 "校园通行申请"')).total, 1)
        self.assertEqual(r.search(Query("如何办理保研")).total, 1)
        self.assertEqual(r.search(Query("如何办理不存在的主题")).total, 0)
        self.assertEqual(plan_query("如何办理")[0].variants, ("如何办理",))
        self.assertEqual(plan_query("如何办理 C++")[0].variants, ("如何办理",))
        self.assertEqual(plan_query("关于如何办理校园通行申请")[0].variants, ("关于如何办理校园通行申请",))
        with self.assertRaises(ValueError):
            plan_query('如何办理"校园通行申请')

    def test_query_normalization_and_service_boundaries(self):
        self.assertEqual(normalize("  Ａ\ue000\t校\uf8ff车\U000f0000\U000ffffd时\U00100000刻\U0010fffd表 "),
                         "a 校车时刻表")
        self.assertEqual(normalize("\ud7ff\uf900\U000ffffe\U0010fffe"),
                         "\ud7ff豈\U000ffffe\U0010fffe")
        self.assertTrue(all(c.required and c.nearby for c in plan_query(" 转专业申请表 ")))
        for text in ("如何办理转专业申请表", "如何办理 转专业申请表", "怎么办理转专业申请表？"):
            self.assertEqual(plan_query(text), plan_query("转专业申请表"))
        for text in ('"转专业申请表"', "转专业 申请表", "推免申请 通知", "图书馆座位", "奖学金申请"):
            self.assertFalse(any(c.nearby for c in plan_query(text)))

    def test_compound_and_ambiguous_abbreviation(self):
        r = self.index([dict(record(1),title="国防科大研委会"),
                        dict(record(2),title="大研申请"),
                        dict(record(3),title="图书馆阅览座位预约"),
                        dict(record(4),title="图书馆月度考勤"),
                        dict(record(5),title="两项重大研究计划")])
        self.assertEqual(r.search(Query("大研")).total,1)
        self.assertEqual(r.search(Query("图书馆座位")).total,1)
        self.assertEqual(r.search(Query('"图书馆座位"')).total,0)

    def test_complete_recall_filter_and_paging(self):
        rows = [dict(record(i), title=f"needle {i}") for i in range(2000)]
        last = dict(record(2000, "teach"), title="needle", doc_type="pdf", published_at="2026-01-02")
        rows.append(last)
        r = self.index(rows)
        self.assertEqual(r.search(Query("needle", source_id="teach", attachments_only=True)).hits[0].document_id, last["doc_id"])
        self.assertEqual(r.search(Query("needle")).total, 2001)
        a = r.search(Query("needle", limit=30))
        b = r.search(Query("needle", limit=30, offset=a.next_offset))
        self.assertFalse({h.document_id for h in a.hits} & {h.document_id for h in b.hits})
        self.assertEqual(r.search(Query("needle", sort="newest", limit=1)).hits[0].document_id,last["doc_id"])
        self.assertEqual(r.search(Query("needle", source_id="unknown")).total,0)

    def test_index_publication_isolated_and_content_verified(self):
        from ustc_know.retrieval.sqlite import verify_index
        from ustc_know.corpus.snapshot import verify_snapshot
        import sqlite3
        rows = [record(1),record(2)]
        r = self.index(rows)
        source = self.root / "input.jsonl"
        full = self.root / "snapshots" / "full" / r.context.snapshot_id
        baseline = r.path.read_bytes()
        source.write_text(json.dumps(record(3))+"\n")
        smoke = build_snapshot(source,self.root/"snapshots","smoke")
        build_index(smoke,self.root/"indexes")
        self.assertEqual(r.path.read_bytes(),baseline)
        self.assertEqual(build_index(full,self.root/"indexes"),r.path)
        with sqlite3.connect(r.path) as conn:
            conn.execute("UPDATE docs SET record=replace(record,'Example body','Changed body')")
        with self.assertRaises(ValueError):
            verify_index(r.path,verify_snapshot(full))

    def test_identity_sources_and_wrong_snapshot(self):
        rows = [record(i, s) for i,s in enumerate(["cs","catalog","rstar","xgyth","i_ustc"])]
        r = self.index(rows)
        ids = [x["doc_id"] for x in reversed(rows)]
        self.assertEqual([x["document_id"] for x in r.documents(ids)],ids)
        self.assertEqual(r.document(ids[0])["source_id"],"i_ustc")
        self.assertEqual(len(r.sources()),5)
        with self.assertRaises(ValueError):
            SQLiteRetrieval(r.path,"wrong")

    def test_navigation_procurement_and_safe_dedupe(self):
        r=self.index([dict(record(1),title="通知公告",content_text="申请"),
                      dict(record(2),title="采购申请",content_text="申请"),
                      dict(record(3),title="申请表",content_text="申请"),
                      dict(record(4),title="申请表",content_text="申请"),
                      dict(record(5,"teach"),title="申请表",content_text="申请")])
        self.assertEqual(r.search(Query("申请")).total,2)

    def test_coverage_and_future_date(self):
        r=self.index([dict(record(1),title="申请",content_text="奖学金",published_at="2028-01-01"),
                      dict(record(2),title="申请 奖学金"),dict(record(3),title="奖学金")])
        res=r.search(Query("申请 奖学金"))
        self.assertEqual(res.hits[0].matched_clauses,2)
        self.assertEqual(r.search(Query("申请",year=2028)).total,0)
        self.assertEqual(r.search(Query("申请",sort="newest")).hits[0].published_date,"2026-01-01")


if __name__ == "__main__":
    unittest.main()
