import json
import tempfile
import unittest
from pathlib import Path
from datetime import date
from test_snapshot import record
from ustc_know.corpus.snapshot import build_snapshot,verify_snapshot
from ustc_know.corpus.publication import build_publication_candidate,VERSION
from ustc_know.retrieval.sqlite import build_index,SQLiteRetrieval
from ustc_know.retrieval.contract import Query
from ustc_know.knowledge.index import build_knowledge,Knowledge
from ustc_know.knowledge.answer import ask

class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.records=[
            dict(record(1),title="公开申请办法",content_text="公开材料：成绩单。",file_size=101),
            dict(record(2,"xgyth"),title="公开事项入口",content_text="密文专属关键词 报名截止时间：2026年12月20日。",access_note="私有访问记录",section="私有栏目",doc_type="pdf",file_size=202),
            dict(record(3),title="尚未审查标题",content_text="禁止索引关键词",file_size=303),
        ]
        raw=self.root/"input.jsonl";raw.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in self.records))
        self.snapshot=build_snapshot(raw,self.root/"source","full")
        self.approvals=self.root/"approvals.json"
        self.output=self.root/"publication"
    def entry(self,i,scope="body",auth=False,model=False):
        return dict(document_id=self.records[i]["doc_id"],scope=scope,requires_authentication=auth,allow_external_model=model)
    def build(self,entries,snapshot_id=None):
        self.approvals.write_text(json.dumps(dict(version=VERSION,snapshot_id=snapshot_id or self.snapshot.name,approvals=entries)))
        return build_publication_candidate(self.snapshot,self.approvals,self.output)
    def test_project_before_search_and_knowledge(self):
        source_before=(self.snapshot/"documents.jsonl").read_bytes()
        entries=[self.entry(0,model=True),self.entry(1,"metadata",True)]
        result=self.build(entries)
        self.assertEqual(result,self.build(list(reversed(entries))))
        self.assertFalse(result["public_serving_approved"])
        self.assertEqual(result["approved_documents"],2)
        self.assertEqual(result["metadata_only"],1)
        path=Path(result["snapshot"]);m=verify_snapshot(path)
        self.assertEqual(m["distribution"],"local_only_pending_privacy_review")
        e=SQLiteRetrieval(build_index(path,self.root/"indexes"),path.name)
        self.assertEqual(e.search(Query("公开事项入口")).total,1)
        self.assertEqual(e.search(Query("密文专属关键词")).total,0)
        self.assertEqual(e.search(Query("禁止索引关键词")).total,0)
        self.assertEqual(e.search(Query("尚未审查标题")).total,0)
        self.assertEqual(e.search(Query("")).total,2)
        restricted=e.document(self.records[1]["doc_id"])
        self.assertEqual(restricted["body"],"")
        self.assertIsNone(restricted["section"])
        self.assertEqual(restricted["access_note"],"requires_authentication")
        self.assertEqual(restricted["file_size"],0)
        self.assertEqual(e.document(self.records[0]["doc_id"])["file_size"],0)
        self.assertIsNone(e.document(self.records[2]["doc_id"]))
        k=Knowledge(build_knowledge(path,self.root/"knowledge"),m,e)
        self.assertEqual(k.feed(date(2026,12,17))["total"],0)
        self.assertEqual(ask(k,restricted["document_id"],"报名截止时间是什么？")["evidence"],[])
        receipt=json.loads(Path(result["receipt"]).read_text())["payload"]
        self.assertEqual(receipt["file_grants"],[])
        self.assertEqual(receipt["source_snapshot_id"],self.snapshot.name)
        self.assertEqual((self.snapshot/"documents.jsonl").read_bytes(),source_before)
    def test_restricted_body_and_auth_unsafe_grants_rejected(self):
        for e in (self.entry(1),self.entry(1,"metadata"),self.entry(1,"metadata",True,True),self.entry(0,"body",True)):
            with self.assertRaises(ValueError):self.build([e])
        self.assertFalse(self.output.exists())
    def test_empty_unknown_duplicate_wrong_snapshot_fail_closed(self):
        missing=dict(self.entry(0),document_id="0"*16)
        for entries in ([],[missing],[self.entry(0),self.entry(0)]):
            with self.assertRaises(ValueError):self.build(entries)
        with self.assertRaises(ValueError):self.build([self.entry(0)],"0"*64)
        self.assertFalse(self.output.exists())
    def test_boolean_and_extra_fields_rejected(self):
        for e in (dict(self.entry(0),allow_external_model="true"),dict(self.entry(0),extra=True)):
            with self.assertRaises(ValueError):self.build([e])
        self.assertFalse(self.output.exists())
    def test_policy_change_without_body_change_has_distinct_receipt(self):
        no=self.build([self.entry(0)])
        yes=self.build([self.entry(0,model=True)])
        self.assertEqual(no["snapshot"],yes["snapshot"])
        self.assertNotEqual(no["receipt"],yes["receipt"])
