import json
import tempfile
import unittest
from pathlib import Path

from test_snapshot import record
from ustc_know.corpus.snapshot import build_snapshot,verify_snapshot
from ustc_know.retrieval.sqlite import build_index,SQLiteRetrieval
from ustc_know.evaluation.ir import (read_queries,read_qrels,evaluate,evaluate_dataset,pool_runs,
    compare_candidate_sets,VerifiedDataset,input_fingerprints,score_run_rows,
    load_diagnostic_dataset,diagnostic_audit)
from ustc_know.evaluation.saved import score_saved_run

class IREvaluationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        rows=[dict(record(1),title="转专业申请办法",content_text="转专业申请办法规定提交成绩单。"),
              dict(record(2),title="培养方案",content_text="培养方案包含课程要求和学分。"),
              dict(record(3),title="旧版转专业通知",content_text="旧版转专业申请通知。")]
        raw=self.root/"corpus.jsonl"
        raw.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows))
        self.snapshot=build_snapshot(raw,self.root/"snapshots","full")
        self.manifest=verify_snapshot(self.snapshot)
        self.engine=SQLiteRetrieval(build_index(self.snapshot,self.root/"indexes"),self.snapshot.name)
        self.ids=[r["doc_id"] for r in rows]
        self.queries=[
            dict(qid="dev-known-1",split="dev",family="known_target",group_id="doc-a",
                 kind="retrieval",query="转专业申请办法",filters={},as_of="2026-12-17"),
            dict(qid="dev-negative-1",split="dev",family="no_answer",group_id="negative-a",
                 kind="no_answer",query="zzqzxvnonexistentterm",filters={},as_of="2026-12-17"),
            dict(qid="held-policy-1",split="held_out",family="policy_question",group_id="doc-b",
                 kind="retrieval",query="培养方案",filters={},as_of="2026-12-17")]
        self.query_path=self.root/"queries.jsonl"
        self.query_path.write_text("".join(json.dumps(q,ensure_ascii=False)+"\n" for q in self.queries))
        self.qrels=self.root/"qrels.txt"
        self.qrels.write_text(f"dev-known-1 0 {self.ids[0]} 3\n"
                              f"dev-known-1 0 {self.ids[2]} 1\n"
                              f"held-policy-1 0 {self.ids[1]} 3\n")
    def test_standard_trec_metrics_and_negative_set(self):
        queries=read_queries(self.query_path)
        qrels=read_qrels(self.qrels,queries)
        run=self.root/"sqlite.run";report=self.root/"report.json"
        result=evaluate(self.engine,snapshot_id=self.snapshot.name,backend="sqlite",
            queries=queries,qrels_path=self.qrels,run_path=run,report_path=report,
            tag="sqlite_bm25",judgment_type="silver")
        self.assertEqual(result["query_count"],3)
        self.assertEqual(result["judgment_type"],"silver")
        self.assertEqual(result["metrics"]["dev"]["retrieval_queries"],1)
        self.assertGreater(result["metrics"]["dev"]["nDCG@10"],0.0)
        self.assertEqual(result["metrics"]["dev"]["RR(rel=2)@10"],1.0)
        self.assertEqual(result["metrics"]["held_out"]["R@50"],1.0)
        self.assertEqual(result["metrics"]["no_answer"]["nonempty_queries"],0)
        self.assertEqual(result["metrics"]["by_family"]["known_target"]["dev"]["retrieval_queries"],1)
        self.assertEqual(result["metrics"]["by_family"]["no_answer"]["dev"]["nonempty_queries"],0)
        lines=run.read_text().splitlines()
        self.assertTrue(all(len(x.split())==6 for x in lines))
        self.assertEqual(json.loads(report.read_text())["snapshot_id"],self.snapshot.name)
    def test_verified_run_has_receipt_and_can_be_rescored_offline(self):
        queries=read_queries(self.query_path)
        qrels=read_qrels(self.qrels,queries)
        query_text=self.query_path.read_text(encoding="utf-8")
        qrels_text=self.qrels.read_text(encoding="utf-8")
        fingerprints=input_fingerprints(query_text,qrels_text)
        metadata={"dataset_id":"synthetic-ir-v1","snapshot_id":self.snapshot.name,
            "corpus_sha256":self.manifest["corpus_sha256"],**fingerprints,
            "judgment_type":"silver"}
        dataset=VerifiedDataset(queries,qrels,metadata)
        run=self.root/"verified.run";report=self.root/"verified-report.json"
        live=evaluate_dataset(self.engine,dataset,backend="sqlite",run_path=run,
            report_path=report,tag="sqlite_test")
        receipt=Path(str(run)+".manifest.json")
        self.assertTrue(receipt.is_file())
        saved=score_saved_run(dataset,run_path=run,run_manifest_path=receipt,
            report_path=self.root/"saved-report.json")
        self.assertEqual(saved["metrics"],live["metrics"])
        self.assertEqual(saved["run_tag"],"sqlite_test")
        self.assertEqual(saved["execution_receipt"]["executed_queries"],3)
        self.assertEqual(saved["query_plan_version"],live["query_plan_version"])

        original=run.read_bytes()
        run.write_bytes(original+b"\n")
        with self.assertRaisesRegex(ValueError,"fingerprint"):
            score_saved_run(dataset,run_path=run,run_manifest_path=receipt,
                report_path=self.root/"tampered-report.json")

    def test_saved_run_requires_complete_per_query_execution_receipt(self):
        queries=read_queries(self.query_path);qrels=read_qrels(self.qrels,queries)
        fingerprints=input_fingerprints(self.query_path.read_text(),self.qrels.read_text())
        metadata={"dataset_id":"synthetic-ir-v1","snapshot_id":self.snapshot.name,
            "corpus_sha256":self.manifest["corpus_sha256"],**fingerprints,"judgment_type":"silver"}
        dataset=VerifiedDataset(queries,qrels,metadata)
        run=self.root/"receipt.run"
        evaluate_dataset(self.engine,dataset,backend="sqlite",run_path=run,
            report_path=self.root/"receipt-live.json",tag="sqlite_test")
        receipt=Path(str(run)+".manifest.json")
        value=json.loads(receipt.read_text())
        value["result_counts"].pop(queries[-1]["qid"])
        receipt.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError,"result-count receipt"):
            score_saved_run(dataset,run_path=run,run_manifest_path=receipt,
                report_path=self.root/"receipt-saved.json")

    def test_zero_only_queries_are_not_misreported_as_rank_quality(self):
        from ir_measures import Qrel
        queries=[dict(qid="dev-zero",split="dev",family="policy_question",kind="retrieval"),
                 dict(qid="dev-positive",split="dev",family="known_target",kind="retrieval"),
                 dict(qid="held-unjudged",split="held_out",family="oral_synonym",kind="retrieval")]
        qrels=[Qrel("dev-zero",self.ids[0],0),Qrel("dev-positive",self.ids[1],2)]
        metrics=score_run_rows(queries,qrels,[],{"dev-zero":0,"dev-positive":0,"held-unjudged":0})
        self.assertEqual(metrics["dev"]["zero_only_queries"],1)
        self.assertEqual(metrics["dev"]["positive_qrel_queries"],1)
        self.assertEqual(metrics["held_out"]["unjudged_queries"],1)
        self.assertTrue(metrics["held_out"]["metrics_unavailable"])
        self.assertEqual(metrics["dev"]["nDCG@10"],0.0)

    def _diagnostic_dataset(self):
        queries=[
            dict(qid="dev-zero",split="dev",family="policy_question",group_id="zero-a",
                kind="retrieval",query="转专业申请办法",filters={},as_of="2026-12-17"),
            dict(qid="dev-unjudged",split="dev",family="oral_synonym",group_id="unjudged-a",
                kind="retrieval",query="zzqzxvnonexistentterm",filters={},as_of="2026-12-17"),
            dict(qid="held-positive",split="held_out",family="known_target",group_id="positive-b",
                kind="retrieval",query="转专业申请办法",filters={},as_of="2026-12-17"),
            dict(qid="dev-negative",split="dev",family="no_answer",group_id="negative-c",
                kind="no_answer",query="zzqzxvnonexistentterm",filters={},as_of="2026-12-17"),
        ]
        query_path=self.root/"diagnostic-queries.jsonl"
        query_path.write_text("".join(json.dumps(q,ensure_ascii=False)+"\n" for q in queries),encoding="utf-8")
        qrels_path=self.root/"diagnostic-qrels.txt"
        qrels_path.write_text(f"dev-zero 0 {self.ids[0]} 0\nheld-positive 0 {self.ids[0]} 2\n",encoding="utf-8")
        query_text=query_path.read_text(encoding="utf-8")
        qrels_text=qrels_path.read_text(encoding="utf-8")
        metadata={"dataset_id":"synthetic-diagnostic-v1","snapshot_id":self.snapshot.name,
            "corpus_sha256":self.manifest["corpus_sha256"],"evaluation_protocol":"diagnostic_v1",
            "judgment_type":"silver",**input_fingerprints(query_text,qrels_text),
            "query_count":len(queries),"qrel_count":2}
        metadata_path=self.root/"diagnostic-metadata.json"
        metadata_path.write_text(json.dumps(metadata),encoding="utf-8")
        dataset=load_diagnostic_dataset(self.manifest,query_path,qrels_path,metadata_path)
        return dataset,query_path,qrels_path,metadata_path

    def test_diagnostic_v1_allows_zero_unjudged_and_cross_split_reuse(self):
        dataset,query_path,qrels_path,metadata_path=self._diagnostic_dataset()
        with self.assertRaisesRegex(ValueError,"lacks a positive"):
            read_qrels(qrels_path,dataset.queries)
        self.assertEqual(len(dataset.qrels),2)
        audit=diagnostic_audit(dataset.queries,dataset.qrels)
        self.assertEqual(audit["cross_split_document_reuse_count"],1)
        self.assertEqual(audit["cross_split_document_reuse"],[self.ids[0]])
        self.assertEqual(audit["zero_only_queries"],["dev-zero"])
        self.assertEqual(audit["unjudged_queries"],["dev-unjudged"])
        self.assertEqual(dataset.protocol,"diagnostic_v1")
        bad=self.root/"diagnostic-no-answer-qrel.txt"
        bad.write_text(f"dev-negative 0 {self.ids[0]} 0\n",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"no-answer query"):
            read_qrels(bad,dataset.queries,protocol="diagnostic_v1")

    def test_diagnostic_v1_live_and_saved_scoring_preserve_missingness(self):
        dataset,_,_,_=self._diagnostic_dataset()
        run=self.root/"diagnostic.run"
        live=evaluate_dataset(self.engine,dataset,backend="sqlite",run_path=run,
            report_path=self.root/"diagnostic-live.json",tag="diag_sqlite")
        self.assertFalse(live["strict_design"])
        self.assertEqual(live["diagnostic_audit"]["cross_split_document_reuse_count"],1)
        self.assertTrue(live["metrics"]["dev"]["metrics_unavailable"])
        self.assertEqual(live["metrics"]["dev"]["zero_only_queries"],1)
        self.assertEqual(live["metrics"]["dev"]["unjudged_queries"],1)
        saved=score_saved_run(dataset,run_path=run,run_manifest_path=Path(str(run)+".manifest.json"),
            report_path=self.root/"diagnostic-saved.json")
        self.assertEqual(saved["metrics"],live["metrics"])
        self.assertEqual(saved["diagnostic_audit"],live["diagnostic_audit"])
        self.assertEqual(saved["evaluation_protocol"],"diagnostic_v1")

    def test_diagnostic_v1_accepts_an_empty_qrels_file(self):
        queries=[self.queries[0]]
        empty=self.root/"empty-qrels.txt";empty.write_text("",encoding="utf-8")
        self.assertEqual(read_qrels(empty,queries,protocol="diagnostic_v1"),[])
        with self.assertRaisesRegex(ValueError,"lacks a positive"):
            read_qrels(empty,queries)

    def test_unattested_labels_cannot_promote_a_live_or_saved_report(self):
        dataset, queries, qrels, metadata = self._diagnostic_dataset()
        run = self.root / "untouched.run"
        evaluate_dataset(self.engine, dataset, backend="sqlite", run_path=run,
                         report_path=self.root / "initial.json", tag="original")
        for label in ("gold", "human_calibrated", "ai_verified", "ai_single_judge"):
            with self.subTest(label=label):
                metadata.write_text(json.dumps(dict(dataset.metadata, judgment_type=label)))
                changed = load_diagnostic_dataset(self.manifest, queries, qrels, metadata)
                saved = score_saved_run(changed, run_path=run, run_manifest_path=str(run)+".manifest.json",
                                        report_path=self.root / "offline.json")
                live = evaluate_dataset(self.engine, changed, backend="sqlite",
                                        run_path=self.root / "second.run",
                                        report_path=self.root / "live.json", tag="second")
                for report in (saved, live):
                    self.assertEqual(report["declared_judgment_type"], label)
                    self.assertEqual(report["judgment_type"], "unverified")
                    self.assertIsNone(report["verified_judgment_type"])
                    self.assertEqual(report["judgment_provenance"], "metadata_only")

    def test_pair_coverage_includes_returned_rows_from_unjudged_queries(self):
        from ir_measures import Qrel
        queries = [dict(qid=qid, kind="retrieval", family="policy_question", split="dev")
                   for qid in ("q1", "q2", "q3")]
        rows = [("q1", self.ids[0], 1), ("q2", self.ids[1], 1)]
        qrels = [Qrel("q1", self.ids[0], 1)]
        counts = {"q1": 1, "q2": 1, "q3": 0}
        metrics = score_run_rows(queries, qrels, rows, counts)["dev"]
        self.assertEqual(metrics["Judged@50"], 1)
        self.assertEqual(metrics["judged_queries"], 1)
        self.assertEqual(metrics["zero_result_queries"], 1)
        self.assertEqual(metrics["top50_judged_pairs"], 1)
        self.assertEqual(metrics["top50_returned_pairs"], 2)
        self.assertEqual(metrics["top50_judged_rate"], 0.5)
        self.assertEqual(metrics["top5_grade1_rate_among_judged"], 1)
        self.assertNotIn("top5_stale_rate_among_judged", metrics)
        self.assertEqual(metrics["strong_positive_qrel_queries"], 0)
        self.assertIsNone(metrics["R(rel=2)@50"])
        qrels.append(Qrel("q2", self.ids[1], 2))
        strong = score_run_rows(queries, qrels, rows, counts)["dev"]
        self.assertEqual(strong["strong_positive_qrel_queries"], 1)
        self.assertEqual(strong["R(rel=2)@50"], 1)

    def test_nested_input_mutation_after_loading_cannot_change_a_saved_score(self):
        dataset, _, _, _ = self._diagnostic_dataset()
        run = self.root / "original.run"
        evaluate_dataset(self.engine, dataset, backend="sqlite", run_path=run,
                         report_path=self.root / "initial.json", tag="original")
        dataset.qrels[0] = dataset.qrels[0]._replace(relevance=3)
        with self.assertRaisesRegex(ValueError, "unchanged"):
            score_saved_run(dataset, run_path=run, run_manifest_path=str(run)+".manifest.json",
                            report_path=self.root / "mutated.json")
        with self.assertRaisesRegex(ValueError, "unchanged"):
            evaluate_dataset(self.engine, dataset, backend="sqlite",
                             run_path=self.root / "second.run",
                             report_path=self.root / "new.json", tag="second")

    def test_context_and_qrels_fail_closed(self):
        queries=read_queries(self.query_path)
        with self.assertRaises(ValueError):
            evaluate(self.engine,snapshot_id="0"*64,backend="sqlite",queries=queries,
                qrels_path=self.qrels,run_path=self.root/"r",report_path=self.root/"o",tag="x")
        bad=self.root/"bad-qrels.txt";bad.write_text(f"dev-negative-1 0 {self.ids[0]} 3\n")
        with self.assertRaises(ValueError):read_qrels(bad,queries)
        bad.write_text(f"dev-known-1 0 {self.ids[0]} 4\n")
        with self.assertRaises(ValueError):read_qrels(bad,queries)
        bad.write_text(f"dev-known-1 0 {self.ids[0]} 3\nheld-policy-1 0 {self.ids[0]} 2\n")
        with self.assertRaises(ValueError):read_qrels(bad,queries,strict_design=True)
    def test_qrels_allow_same_document_reuse_within_split_only(self):
        dev_second=dict(self.queries[0],qid="dev-known-2",group_id="doc-a2")
        queries=[self.queries[0],dev_second,self.queries[2]]
        path=self.root/"same-split-qrels.txt"
        path.write_text(f"dev-known-1 0 {self.ids[0]} 3\n"
                        f"dev-known-2 0 {self.ids[0]} 2\n"
                        f"held-policy-1 0 {self.ids[1]} 3\n")
        self.assertEqual(len(read_qrels(path,queries,strict_design=True)),3)
        path.write_text(f"dev-known-1 0 {self.ids[0]} 3\n"
                        f"dev-known-2 0 {self.ids[0]} 2\n"
                        f"held-policy-1 0 {self.ids[0]} 3\n")
        with self.assertRaises(ValueError):
            read_qrels(path,queries,strict_design=True)

    def test_queries_reject_split_leakage_and_invalid_filters(self):
        bad=self.root/"bad.jsonl"
        bad.write_text(json.dumps(self.queries[0])+"\n"+
            json.dumps(dict(self.queries[2],group_id="doc-a"))+"\n")
        with self.assertRaises(ValueError):read_queries(bad)
        bad.write_text(json.dumps(dict(self.queries[0],filters={"unexpected":True}))+"\n")
        with self.assertRaises(ValueError):read_queries(bad)
    def test_strict_design_counts(self):
        rows=[]
        families=["known_target","policy_question","oral_synonym","recency","multi_condition","no_answer"]
        for family in families:
            for i in range(10):
                rows.append(dict(qid=f"{family}-{i}",split="dev" if i<6 else "held_out",
                    family=family,group_id=f"{family}-{i}",kind="no_answer" if family=="no_answer" else "retrieval",
                    query=f"query {family} {i}",filters={},as_of="2026-12-17"))
        path=self.root/"strict.jsonl";path.write_text("".join(json.dumps(x)+"\n" for x in rows))
        self.assertEqual(len(read_queries(path,strict_design=True)),60)
    def test_build_query_preserves_newest_sort(self):
        from ustc_know.evaluation.ir import build_query
        query=build_query({"query":"latest policy","as_of":"2026-12-17",
            "filters":{"sort":"newest"}})
        self.assertEqual(query.sort,"newest")
    def test_full_candidate_set_parity_uses_all_pages(self):
        queries=read_queries(self.query_path)
        result=compare_candidate_sets(self.engine,self.engine,queries,page_size=1)
        self.assertTrue(result["candidate_set_parity"])
        self.assertEqual(result["queries_compared"],3)
    def test_pooling_deduplicates_and_keeps_audit(self):
        a=self.root/"a.run";b=self.root/"b.run"
        a.write_text(f"q1 Q0 {self.ids[0]} 1 50 a\nq1 Q0 {self.ids[1]} 2 49 a\n")
        b.write_text(f"q1 Q0 {self.ids[0]} 2 50 b\nq1 Q0 {self.ids[2]} 1 49 b\n")
        out=self.root/"pool.jsonl"
        blind=self.root/"blind.tsv"
        stats=pool_runs([a,b],out,depth=2,blind_output=blind)
        self.assertEqual(stats,{"candidate_count":3,"query_count":1})
        self.assertNotIn("systems",blind.read_text().splitlines()[1])
        self.assertEqual(len(blind.read_text().splitlines()),4)
        rows=[json.loads(x) for x in out.read_text().splitlines()]
        first=next(x for x in rows if x["doc_id"]==self.ids[0])
        self.assertEqual(first["systems"],["a","b"])
        self.assertIsNone(first["relevance"])

if __name__=="__main__":unittest.main()
