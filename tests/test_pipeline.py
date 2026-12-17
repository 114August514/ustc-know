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
from ustc_know.pipeline.hbase import publish
from ustc_know.pipeline.postings import contributions,pack_shard,pack_term,shard_key,term_key
from ustc_know.pipeline.mr_stats import mapper,reducer
from ustc_know.retrieval.contract import Query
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
    refs=defaultdict(list)
    for (term,shard),entries in groups.items():
        packed=[list(x) for x in pack_shard(entries)]
        refs[term].append((shard,packed))
        yield shard_key(term,shard),packed
    for term,shards in refs.items():
        yield term_key(term),pack_term(shards)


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
        rows=[dict(record(i),title=f"needle {i}") for i in range(2000)]
        rows.append(dict(record(2000,"teach"),title="needle",doc_type="pdf",published_at="2026-01-02"))
        s=self.snapshot(rows)
        m=verify_snapshot(s)
        store=MemoryStore()
        meta=publish(store,Run.new(m),s,posting_rows(s))
        self.assertGreater(meta["posting_count"],2001)
        h=HBaseRetrieval(store,s.name)
        sq=SQLiteRetrieval(build_index(s,self.root/"indexes"),s.name)
        for q in [Query("needle",source_id="teach",attachments_only=True),
                  Query("needle",sort="newest",limit=1),Query("needle",limit=100),
                  Query("needle",source_id="unknown")]:
            a,b=h.search(q),sq.search(q)
            self.assertEqual(a.total,b.total)
            if q.limit==1 or q.source_id:
                self.assertEqual([x.document_id for x in a.hits],[x.document_id for x in b.hits])
        self.assertEqual(h.search(Query("needle")).total,2001)
        self.assertEqual(h.sources(),sq.sources())
        term=next(k for k in store.rows if k.startswith("p_t6e6565646c65_"))
        del store.rows[term]
        with self.assertRaises(ValueError):
            h.search(Query("needle"))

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
            h.document(record(1)["doc_id"])


if __name__=="__main__":
    unittest.main()
