import hashlib
import json
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest.mock import Mock

from test_snapshot import record
from ustc_know.corpus.snapshot import build_snapshot,verify_snapshot
from ustc_know.pipeline.batch import Run,send,receive,check_payload
from ustc_know.pipeline.hbase import publish,bucket
from ustc_know.pipeline.postings import contributions,pack_term_rows
from ustc_know.pipeline.mr_stats import mapper,reducer
from ustc_know.retrieval.contract import Query
from ustc_know.retrieval.analyzer import fts_token
from ustc_know.evaluation.ir import compare_candidate_sets
from ustc_know.retrieval.sqlite import build_index,SQLiteRetrieval
from ustc_know.retrieval.hbase import HBaseRetrieval


class MemoryStore:
    def __init__(self):
        self.rows=None
    def create(self):
        if self.rows is not None:
            raise ValueError("existing")
        self.rows={}
    def put_many(self,rows):
        self.rows.update(json.loads(json.dumps(rows)))
    def get_many(self,keys):
        return {k:self.rows[k] for k in keys if k in self.rows}


def posting_rows(snapshot):
    groups=defaultdict(list)
    for line in (snapshot/"documents.jsonl").read_text().splitlines():
        for key,entry in contributions(json.loads(line)):
            groups[key].append(entry)
    for term,entries in groups.items():
        yield from pack_term_rows((term,entries))


def message(topic,offset,line):
    msg=Mock()
    msg.error.return_value=None
    msg.topic.return_value=topic
    msg.partition.return_value=0
    msg.offset.return_value=offset
    msg.key.return_value=str(offset).encode()
    msg.value.return_value=line
    return msg


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)

    def snapshot(self,rows,kind="full"):
        source=self.root/"input.jsonl"
        source.write_text("".join(json.dumps(r)+"\n" for r in rows))
        return build_snapshot(source,self.root/"snapshots",kind)

    def test_ack_and_incomplete_delivery(self):
        data=b"a\nb\n"
        p=Mock()
        p.flush.return_value=0
        p.produce.side_effect=lambda topic,**kw:kw["on_delivery"](None,message(topic,int(kw["key"]),kw["value"]))
        self.assertEqual(send(p,"topic",data),2)
        p.flush.return_value=1
        with self.assertRaises(RuntimeError):
            send(p,"topic",data)
        p.flush.return_value=0
        p.produce.side_effect=lambda topic,**kw:kw["on_delivery"]("failed",None)
        with self.assertRaises(RuntimeError):
            send(p,"topic",data)

    def test_receive_waits_for_offsets_and_checks_content(self):
        payload=b"a\nb\n"
        m={"document_count":2,"corpus_sha256":hashlib.sha256(payload).hexdigest()}
        c=Mock()
        c.poll.side_effect=[message("t",0,b"a\n"),None,None,None,None,message("t",1,b"b\n")]
        self.assertEqual(receive(c,"t",m),payload)
        c.close.assert_called_once()
        c.poll.side_effect=[message("t",1,b"b\n")]
        with self.assertRaises(RuntimeError):
            receive(c,"t",m)
        c.poll.side_effect=[message("t",0,b"a\n"),message("t",1,b"x\n")]
        with self.assertRaises(ValueError):
            receive(c,"t",m)
        c.poll.side_effect=None
        c.poll.return_value=None
        with self.assertRaises(TimeoutError):
            receive(c,"t",m,timeout=0.01)

    def test_run_and_mr_isolation(self):
        s=self.snapshot([record(1),record(2)])
        m=verify_snapshot(s)
        a,b=Run.new(m),Run.new(m)
        self.assertNotEqual(a.topic,b.topic)
        self.assertNotEqual(a.hdfs,b.hdfs)
        self.assertNotEqual(a.table,b.table)
        smoke=Run.new(verify_snapshot(self.snapshot([record(1)],"smoke")))
        self.assertIn("/smoke/",smoke.hdfs)
        payload=(s/"documents.jsonl").read_bytes()
        self.assertEqual(check_payload(payload,m).count,2)
        self.assertEqual(list(reducer(sorted(mapper(payload.decode().splitlines())))),["cs\thtml\tcomplete\t2"])
        # Hadoop Streaming sorts only before the first tab by default.
        from ustc_know.pipeline.verify_stats import parse_tsv
        lines=[json.dumps(dict(source_id="cs",format=f,parse_status="complete")) for f in ("pdf","html","pdf")]
        self.assertEqual(parse_tsv(reducer(sorted(mapper(lines),key=lambda x:x.split("\t")[0]))),
                         {("cs","html","complete"):1,("cs","pdf","complete"):2})
        with self.assertRaises(ValueError):
            parse_tsv(["cs\thtml\tcomplete\t1","cs\thtml\tcomplete\t1"])

    def test_hbase_complete_recall_parity_and_corruption(self):
        for n in (1999,2000,2001):
            with self.subTest(df=n):
                rows=[dict(record(i),title=f"needle {i}") for i in range(n-1)]
                last=dict(record(n-1,"teach"),title="needle",doc_type="pdf",published_at="2026-01-02")
                rows.append(last)
                s=self.snapshot(rows)
                m=verify_snapshot(s)
                canonical_rows=[json.loads(line) for line in (s/"documents.jsonl").read_text().splitlines()]
                teach_id=next(r["document_id"] for r in canonical_rows if r["source_id"]=="teach")
                store=MemoryStore()
                meta=publish(store,Run.new(m),s,posting_rows(s))
                self.assertEqual(meta["posting_count"],sum(len(list(contributions(r))) for r in canonical_rows))
                token=fts_token("needle")
                term_row=store.rows[f"tc_{bucket(token,'tc')}"][token]
                self.assertEqual(term_row["df"],n)
                self.assertEqual(sum(x["count"] for x in term_row["chunks"].values()),n)
                self.assertEqual(len(term_row["chunks"]),2)
                h=HBaseRetrieval(store,s.name)
                sq=SQLiteRetrieval(build_index(s,self.root/"indexes"),s.name)
                checks=[
                    {"qid":"high-df-all","query":"needle","filters":{},"as_of":"2026-12-17"},
                    {"qid":"high-df-teach-attachments","query":"needle",
                     "filters":{"source_id":"teach","attachments_only":True},"as_of":"2026-12-17"},
                    {"qid":"high-df-newest","query":"needle","filters":{"sort":"newest"},"as_of":"2026-12-17"},
                ]
                parity=compare_candidate_sets(sq,h,checks,page_size=100)
                self.assertTrue(parity["candidate_set_parity"])
                self.assertEqual(parity["queries_compared"],3)
                self.assertEqual(h.search(Query("needle")).total,n)
                filtered=h.search(Query("needle",source_id="teach",attachments_only=True))
                self.assertEqual(filtered.total,1)
                self.assertEqual(filtered.hits[0].document_id,teach_id)
                newest=h.search(Query("needle",sort="newest",limit=1))
                self.assertEqual(newest.hits[0].document_id,teach_id)
                self.assertEqual(h.search(Query("needle",source_id="unknown")).total,0)
        # The final high-DF run must fail closed if any required chunk is absent.
        term="p_"+fts_token("needle")+"_0"
        del store.rows[term]
        with self.assertRaises(ValueError):
            HBaseRetrieval(store,s.name).search(Query("needle"))

    def test_procedure_question_candidate_parity(self):
        rows = [dict(record(1), title="校园通行申请"),
                dict(record(2), title="如何办理其他手续"),
                dict(record(3), title="校园通行", content_text="申请"),
                dict(record(4, "teach"), title="校园通行申请", doc_type="pdf"),
                dict(record(5), title="推免办法")]
        s = self.snapshot(rows)
        store = MemoryStore()
        publish(store, Run.new(verify_snapshot(s)), s, posting_rows(s))
        h = HBaseRetrieval(store, s.name)
        sq = SQLiteRetrieval(build_index(s, self.root/"indexes"), s.name)
        for text in ("如何办理 校园通行申请", "如何办理校园通行申请",
                     "怎么办理校园通行申请？", '"如何办理校园通行申请"',
                     "如何办理保研", "如何办理不存在的主题"):
            for filters in ({}, {"source_id": "teach", "attachments_only": True}):
                with self.subTest(text=text, filters=filters):
                    query = Query(text, limit=100, **filters)
                    a, b = sq.search(query), h.search(query)
                    self.assertEqual(a.total, b.total)
                    self.assertEqual({x.document_id for x in a.hits}, {x.document_id for x in b.hits})
        for backend in (sq, h):
            self.assertEqual(backend.search(Query("如何办理校园通行申请")).total, 2)
            self.assertEqual(backend.search(Query("如何办理校园通行申请", source_id="teach", attachments_only=True)).total, 1)

    def test_missing_postings_no_commit_and_rerun_isolated(self):
        s=self.snapshot([record(1),record(2)])
        m=verify_snapshot(s)
        store=MemoryStore()
        rows=list(posting_rows(s))
        with self.assertRaises(ValueError):
            publish(store,Run.new(m),s,rows[1:])
        self.assertNotIn("commit",store.rows)
        with self.assertRaises(ValueError):
            HBaseRetrieval(store,s.name)
        fresh=MemoryStore()
        publish(fresh,Run.new(m),s,rows)
        self.assertEqual(HBaseRetrieval(fresh,s.name).search(Query()).total,1) # exact duplicate body/title
        with self.assertRaises(ValueError):
            publish(fresh,Run.new(m),s,rows)

    def test_compact_posting_boundaries_and_corruption(self):
        from ustc_know.pipeline.postings import CHUNK_SIZE,unpack_entries
        for n in (1,16,17,CHUNK_SIZE-1,CHUNK_SIZE,CHUNK_SIZE+1,2001):
            rows=[(f"{i:016x}",i%7+1,i%11) for i in range(n)]
            packed=dict(pack_term_rows(("t_test",rows)))
            desc=packed["t_t_test"]
            self.assertEqual(desc["df"],n)
            if n<=CHUNK_SIZE:
                self.assertEqual(len(packed),1)
                self.assertEqual(unpack_entries(desc["inline"]),rows)
            else:
                blocks=[packed["p_t_test_"+i] for i in sorted(desc["chunks"],key=int)]
                self.assertEqual([x for b in blocks for x in unpack_entries(b)],rows)
            block=desc["inline"] if n<=CHUNK_SIZE else blocks[0]
            with self.assertRaises(ValueError):
                unpack_entries(dict(block,n=0))
            with self.assertRaises(Exception):
                unpack_entries(dict(block,b=block["b"][:-4]))
        with self.assertRaises(ValueError):
            list(pack_term_rows(("t_test",[("0000000000000001",1,0)]*2)))

    def test_verified_row_cache_reuses_chunks_and_document_rows_with_a_hard_budget(self):
        class CountingStore(MemoryStore):
            def __init__(self):
                super().__init__();self.calls=0;self.rows_read=0
            def get_many(self,keys):
                keys=list(keys);self.calls+=1;self.rows_read+=len(keys)
                return super().get_many(keys)
        rows=[dict(record(i),title=f"cache candidate {i}",
                   content_text="培养方案 其他自定义长句 "*4) for i in range(1,1101)]
        snapshot=self.snapshot(rows);store=CountingStore()
        publish(store,Run.new(verify_snapshot(snapshot)),snapshot,posting_rows(snapshot))
        engine=HBaseRetrieval(store,snapshot.name)
        sqlite=SQLiteRetrieval(build_index(snapshot,self.root/"indexes"),snapshot.name)
        store.calls=store.rows_read=0
        for query in (Query("培养方案"),Query("其他自定义长句")):
            expected=sqlite.search(query)
            first=engine.search(query)
            self.assertEqual(first.total,expected.total)
            first_calls=store.calls
            first_rows=store.rows_read
            self.assertGreater(first_calls,0)
            second=engine.search(query)
            self.assertEqual(second.total,expected.total)
            self.assertEqual(store.calls,first_calls)
            self.assertEqual(store.rows_read,first_rows)
        info=engine.cache_info()
        self.assertGreater(info["hits"],0)
        self.assertGreater(info["entries"],0)
        self.assertLessEqual(info["bytes"],info["max_bytes"])
        self.assertEqual(info["evictions"],0)
        bounded=HBaseRetrieval(store,snapshot.name,cache_max_bytes=4096,cache_max_entries=4)
        bounded.search(Query("其他自定义长句"))
        bounded_info=bounded.cache_info()
        self.assertLessEqual(bounded_info["bytes"],4096)
        self.assertLessEqual(bounded_info["entries"],4)
        self.assertGreater(bounded_info["evictions"],0)

    def test_service_phrases_keep_exact_priority_and_require_local_evidence(self):
        rows = [
            dict(record(1), title="转专业学生申请表", published_at="2026-01-02"),
            dict(record(2, "teach"), title="相关表单", content_text="转专业申请表",
                 doc_type="pdf", published_at="2025-02-01"),
            dict(record(3), title="附件", content_text="请下载申请表（转专业用）"),
            dict(record(4), title="转专业指南"),
            dict(record(5), title="申请表下载"),
            dict(record(6), title="转专业", content_text="入学申请表"),
            dict(record(7), content_text="转专业\n\n申请表用于奖学金"),
            dict(record(8), content_text="转专业" + "甲"*80 + "申请表"),
            dict(record(9), content_text="转专业。申请表用于奖学金"),
            dict(record(10), title="转专业申请表", published_at="2024-01-01"),
            dict(record(11), title="校园班车时刻表"),
            dict(record(12), title="机场班车时刻表"),
            dict(record(13), title="推免资格申请"),
            dict(record(14), content_text="宿舍\n申请奖学金"),
            dict(record(15), content_text="申请校内宿舍"),
            dict(record(16), title="优秀学生奖学金 个人申请表"),
            dict(record(17), title="基本医疗保险"),
        ]
        snapshot = self.snapshot(rows)
        store = MemoryStore()
        publish(store, Run.new(verify_snapshot(snapshot)), snapshot, posting_rows(snapshot))
        hbase = HBaseRetrieval(store, snapshot.name)
        sqlite = SQLiteRetrieval(build_index(snapshot, self.root/"indexes"), snapshot.name)
        text = "转专业申请表"
        cases = [
            (Query(text), {1, 2, 3, 10}),
            (Query("如何办理转专业申请表"), {1, 2, 3, 10}),
            (Query("如何办理 转专业申请表"), {1, 2, 3, 10}),
            (Query("怎么办理转专业申请表？"), {1, 2, 3, 10}),
            (Query('"转专业申请表"'), {2, 10}),
            (Query('"转专业" "申请表"'), {1, 2, 3, 6, 7, 8, 9, 10}),
            (Query(text, year=2025, source_id="teach", attachments_only=True), {2}),
            (Query(text, format="html"), {1, 3, 10}),
            (Query(text, source_id="unknown"), set()),
            (Query("校车时刻表"), {11}),
            (Query('"校车时刻表"'), set()),
            (Query("推免申请"), {13}),
            (Query("宿舍申请"), {15}),
            (Query("奖学金申请表"), {7, 9, 16}),
            (Query("医保报销"), {17}),
        ]
        for engine in (sqlite, hbase):
            for query, expected in cases:
                with self.subTest(backend=engine.context.backend, query=query):
                    result = engine.search(query)
                    self.assertEqual(result.total, len(expected))
                    self.assertEqual({h.document_id for h in result.hits},
                                     {rows[i-1]["doc_id"] for i in expected})
            first = engine.search(Query(text, limit=2))
            self.assertEqual(first.next_offset, 2)
            second = engine.search(Query(text, offset=first.next_offset, limit=2))
            self.assertIsNone(second.next_offset)
            self.assertEqual([h.document_id for h in first.hits + second.hits],
                             [rows[i-1]["doc_id"] for i in (10, 2, 1, 3)])
            self.assertEqual(engine.search(Query(text, sort="newest")).hits[0].document_id,
                             rows[0]["doc_id"])

    def test_exact_proof_and_anchor_intersection_reduce_reads(self):
        class Meter(MemoryStore):
            def __init__(self):
                super().__init__();self.doc_reads=0
            def get_many(self,keys):
                self.doc_reads+=sum(k.startswith("d_") for k in keys)
                return super().get_many(keys)
        rows=[dict(record(1),title="申请入口",content_text="图书馆阅读座位"),
              dict(record(2),title="校园通知",content_text="申请材料 转专业"),
              dict(record(3),title="转专报道",content_text="专业 其他"),
              dict(record(4),title="图书馆介绍",content_text="图书馆座位"),
              dict(record(5),title="课程",content_text="GPA绩点")]
        s=self.snapshot(rows);store=Meter()
        meta=publish(store,Run.new(verify_snapshot(s)),s,posting_rows(s))
        self.assertEqual(meta["inline_term_count"],meta["term_count"])
        self.assertFalse(any(k.startswith("t_") for k in store.rows))
        h=HBaseRetrieval(store,s.name)
        sq=SQLiteRetrieval(build_index(s,self.root/"indexes"),s.name)
        store.doc_reads=0
        self.assertEqual(h.search(Query("申请")).total,2)
        self.assertEqual(store.doc_reads,0)
        for q in (Query("转专业"),Query("图书馆座位"),Query('"图书馆座位"'),Query("GPA绩点"),Query('"转专业" 申请')):
            a,b=h.search(q),sq.search(q)
            self.assertEqual(a.total,b.total)
            self.assertEqual({x.document_id for x in a.hits},{x.document_id for x in b.hits})
        catalog=next(k for k in store.rows if k.startswith("tc_"))
        del store.rows[catalog]
        fresh=HBaseRetrieval(store,s.name)
        with self.assertRaises(ValueError):
            fresh.checked({catalog:fresh.meta["term_catalog"][catalog[3:]]})

    def test_compressed_documents_and_phrase_evidence(self):
        from ustc_know.pipeline.hbase import pack_document,unpack_document
        raw={"body":"培养方案 正文"*500,"document_id":"a"}
        packed=pack_document(raw)
        self.assertEqual(unpack_document(packed),raw)
        with self.assertRaises(ValueError):
            unpack_document(dict(packed,n=1))
        class Meter(MemoryStore):
            def __init__(self):
                super().__init__();self.doc_reads=0
            def get_many(self,keys):
                self.doc_reads+=sum(k.startswith("d_") for k in keys)
                return super().get_many(keys)
        rows=[dict(record(1),title="通知",content_text="培养方案 其他自定义长句"),
              dict(record(2),title="课程",content_text="培养 养方 方案"),
              dict(record(3),title="招生",content_text="推荐免试")]
        s=self.snapshot(rows);store=Meter()
        publish(store,Run.new(verify_snapshot(s)),s,posting_rows(s))
        h=HBaseRetrieval(store,s.name)
        sq=SQLiteRetrieval(build_index(s,self.root/"indexes"),s.name)
        store.doc_reads=0
        self.assertEqual(h.search(Query("培养方案")).total,1)
        self.assertEqual(h.search(Query("保研")).total,1)
        self.assertEqual(store.doc_reads,0)
        self.assertEqual(h.search(Query("其他自定义长句")).total,1)
        self.assertGreater(store.doc_reads,0)
        for q in (Query("培养方案"),Query("保研"),Query("其他自定义长句")):
            self.assertEqual(h.search(q).total,sq.search(q).total)
        self.assertEqual(h.document(rows[0]["doc_id"])["body"],rows[0]["content_text"])

    def test_release_gate_and_immutable_receipt(self):
        from dataclasses import asdict
        from ustc_know.pipeline.release import release_payload,publish_release
        from ustc_know.pipeline.batch import Receipt
        s=self.snapshot([record(1)])
        m=verify_snapshot(s);run=Run.new(m)
        store=MemoryStore()
        hb=publish(store,run,s,posting_rows(s))
        receipt=Receipt(1,m["corpus_sha256"])
        stats={"snapshot_id":s.name,"documents":1,"groups":1,"mr":True,"spark":True,"hive":True}
        sq={"snapshot_id":s.name,"document_count":1,"verified":True}
        parity={"snapshot_id":s.name,"complete_id_sets":True,"queries":1}
        good=release_payload(run,m,receipt,stats,hb,sq,parity)
        target=publish_release(self.root/"releases",good)
        self.assertEqual(json.loads(target.read_text()),good)
        with self.assertRaises(FileExistsError):
            publish_release(self.root/"releases",good)
        for bad in (dict(stats,hive=False),dict(stats,snapshot_id="wrong")):
            with self.assertRaises(ValueError):
                release_payload(run,m,receipt,bad,hb,sq,parity)
        with self.assertRaises(ValueError):
            release_payload(run,m,Receipt(1,"bad"),stats,hb,sq,parity)
        with self.assertRaises(ValueError):
            release_payload(run,m,receipt,stats,hb,sq,dict(parity,complete_id_sets=False))
        with self.assertRaises(ValueError):
            release_payload(Run.new(m),m,receipt,stats,hb,sq,parity)

    def test_wrong_high_df_cannot_publish(self):
        rows=[dict(record(i),title="needle") for i in range(1025)]
        s=self.snapshot(rows);m=verify_snapshot(s);store=MemoryStore()
        altered=[]
        for key,value in posting_rows(s):
            if key=="t_t6e6565646c65":
                value=dict(value,df=value["df"]+1)
            altered.append((key,value))
        with self.assertRaises(ValueError):
            publish(store,Run.new(m),s,altered)
        self.assertNotIn("commit",store.rows)

    def test_evaluation_fails_closed(self):
        from ustc_know.pipeline.evaluate import evaluate
        s=self.snapshot([record(1)])
        sq=SQLiteRetrieval(build_index(s,self.root/"indexes"),s.name)
        q=Query("Synthetic",limit=5)
        cases=[(q,{record(1)["doc_id"]})]
        self.assertEqual(evaluate(sq,s.name,"sqlite",cases)["hit_at_5"],1)
        with self.assertRaises(ValueError):
            evaluate(sq,s.name,"hbase",cases)
        with self.assertRaises(ValueError):
            evaluate(sq,"wrong","sqlite",cases)
        with self.assertRaises(ValueError):
            evaluate(sq,s.name,"sqlite",[(q,set())])
        failing=Mock()
        failing.context=sq.context
        failing.search.side_effect=RuntimeError("503")
        with self.assertRaises(RuntimeError):
            evaluate(failing,s.name,"sqlite",cases)

    def test_missing_document_is_not_silent(self):
        s=self.snapshot([record(1,"catalog"),record(2,"xgyth")])
        store=MemoryStore()
        publish(store,Run.new(verify_snapshot(s)),s,posting_rows(s))
        h=HBaseRetrieval(store,s.name)
        self.assertEqual(h.document(record(1)["doc_id"])["source_id"],"catalog")
        del store.rows["d_"+record(1)["doc_id"]]
        with self.assertRaises(ValueError):
            HBaseRetrieval(store,s.name).document(record(1)["doc_id"])


if __name__=="__main__":
    unittest.main()
