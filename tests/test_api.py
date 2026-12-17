import json
from contextlib import redirect_stdout
from io import StringIO
import tempfile
import unittest
from pathlib import Path
import asyncio
import httpx

class TestClient:
    """Synchronous facade over httpx ASGITransport; avoids deprecated Starlette test client."""
    def __init__(self,app,client=("127.0.0.1",12345)):
        self.app=app
        self.client=client
    def request(self,method,url,**kwargs):
        async def send():
            transport=httpx.ASGITransport(app=self.app,client=self.client)
            async with httpx.AsyncClient(transport=transport,base_url="http://testserver") as client:
                return await client.request(method,url,**kwargs)
        return asyncio.run(send())
    def get(self,url,**kwargs):
        return self.request("GET",url,**kwargs)
    def post(self,url,**kwargs):
        return self.request("POST",url,**kwargs)
from test_snapshot import record
from ustc_know.corpus.snapshot import build_snapshot,verify_snapshot,digest,encoded
from ustc_know.corpus.publication import build_publication_candidate,VERSION
from ustc_know.retrieval.sqlite import build_index,SQLiteRetrieval
from ustc_know.knowledge.index import build_knowledge,Knowledge
from ustc_know.api.app import create_app

class ApiTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        sources=["cs","catalog","rstar","xgyth","i_ustc","teach"]
        rows=[]
        for i,source_id in enumerate(sources,1):
            rows.append(dict(record(i,source_id),title=f"公开申请办法 {source_id}",
                content_text=f"公开材料包括成绩单。{source_id} 报名截止时间为2026年12月20日。"))
        source=self.root/"input.jsonl"
        source.write_text("".join(json.dumps(x,ensure_ascii=False)+"\n" for x in rows))
        self.source_snapshot=build_snapshot(source,self.root/"source","full")
        m=verify_snapshot(self.source_snapshot)
        self.approval=self.root/"approval.json"
        entries=[]
        for r in rows[:5]:
            restricted=r["site_id"] in {"xgyth","i_ustc"}
            entries.append(dict(document_id=r["doc_id"],
                scope="metadata" if restricted else "body",
                requires_authentication=restricted,allow_external_model=False))
        self.approval.write_text(json.dumps(dict(version=VERSION,snapshot_id=m["snapshot_id"],approvals=entries)))
        result=build_publication_candidate(self.source_snapshot,self.approval,self.root/"projection")
        self.snapshot=Path(result["snapshot"]);self.manifest=verify_snapshot(self.snapshot)
        self.index=build_index(self.snapshot,self.root/"indexes")
        self.knowledge_path=build_knowledge(self.snapshot,self.root/"knowledge")
        self.engine=SQLiteRetrieval(self.index,self.snapshot.name)
        self.knowledge=Knowledge(self.knowledge_path,self.manifest,self.engine)
        self.receipt=json.loads(Path(result["receipt"]).read_text())
        self.source_rows=rows
    def params(self,**extra):
        return {"backend":"sqlite","snapshot_id":self.snapshot.name,**extra}
    def approved_receipt(self):
        # Test-only stand-in for a separately reviewed release authorization.
        self.receipt["payload"]["public_serving_approved"]=True
        self.receipt["sha256"]=digest(encoded(self.receipt["payload"]))
        return self.receipt
    def test_api_cli_exposes_deep_verification_flag(self):
        from ustc_know.cli import main
        output=StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as raised:
            main(["api-serve","--help"])
        self.assertEqual(raised.exception.code,0)
        self.assertIn("--verify-deep",output.getvalue())

    def test_fail_closed_until_publication_is_approved(self):
        with self.assertRaises(ValueError):create_app(self.engine,self.knowledge,self.receipt)
        bad=self.approved_receipt()
        bad["payload"]["approval_sha256"]="0"*64
        bad["sha256"]=digest(encoded(bad["payload"]))
        with self.assertRaises(ValueError):create_app(self.engine,self.knowledge,bad)
    def test_receipt_integrity_and_snapshot_binding(self):
        tampered=json.loads(json.dumps(self.receipt))
        tampered["payload"]["corpus_sha256"]="0"*64
        with self.assertRaises(ValueError):create_app(self.engine,self.knowledge,tampered)
        stale=json.loads(json.dumps(self.approved_receipt()))
        stale["payload"]["snapshot_id"]="0"*64
        stale["sha256"]=digest(encoded(stale["payload"]))
        with self.assertRaises(ValueError):create_app(self.engine,self.knowledge,stale)
    def test_openapi_and_search_contract(self):
        app=create_app(self.engine,self.knowledge,self.approved_receipt())
        client=TestClient(app)
        schema=client.get("/openapi.json").json()
        self.assertIn("/api/v2/search",schema["paths"])
        self.assertIn("/api/v2/documents/{document_id}/questions",schema["paths"])
        response=client.get("/api/v2/search",params=self.params(q="成绩单",limit=5))
        self.assertEqual(response.status_code,200,response.text)
        data=response.json()
        self.assertEqual(data["snapshot_id"],self.snapshot.name)
        self.assertEqual(data["backend"],"sqlite")
        self.assertEqual(data["total"],3)
        self.assertEqual({x["source_id"] for x in data["items"]},{"cs","catalog","rstar"})
        self.assertIn("next_offset",data)
        self.assertTrue(response.headers.get("X-Request-ID"))
        self.assertEqual(client.get("/healthz").json()["status"],"ok")
        stale=client.get("/api/v2/search",params=self.params(q="成绩单",backend="hbase"))
        self.assertEqual(stale.status_code,409)
        missing_context=client.get("/api/v2/search",params={"q":"成绩单"})
        self.assertEqual(missing_context.status_code,422)
        self.assertEqual(client.get("/api/v2/search",params=self.params(q="未批准秘密词")).json()["total"],0)
    def test_document_question_and_sources(self):
        client=TestClient(create_app(self.engine,self.knowledge,self.approved_receipt()))
        for row in self.source_rows[:5]:
            doc_id=row["doc_id"]
            doc=client.get(f"/api/v2/documents/{doc_id}",params=self.params())
            self.assertEqual(doc.status_code,200,doc.text)
            restricted=row["site_id"] in {"xgyth","i_ustc"}
            self.assertEqual(doc.json()["body"],"" if restricted else row["content_text"])
            self.assertEqual(doc.json()["access_note"],"requires_authentication" if restricted else None)
            q=client.post(f"/api/v2/documents/{doc_id}/questions",params=self.params(),
                          json={"question":"截止时间是什么？"})
            self.assertEqual(q.status_code,200,q.text)
            self.assertEqual(q.json()["snapshot_id"],self.snapshot.name)
            self.assertEqual(bool(q.json()["evidence"]),not restricted)
        self.assertEqual(client.get("/api/v2/sources",params=self.params()).status_code,200)
        self.assertEqual(client.get(f"/api/v2/documents/{self.source_rows[5]['doc_id']}",params=self.params()).status_code,404)

    def test_hbase_document_ids_and_exact_selected_order(self):
        from test_pipeline import MemoryStore,posting_rows
        from ustc_know.pipeline.batch import Run
        from ustc_know.pipeline.hbase import publish
        from ustc_know.retrieval.hbase import HBaseRetrieval
        store=MemoryStore()
        publish(store,Run.new(self.manifest),self.snapshot,posting_rows(self.snapshot))
        engine=HBaseRetrieval(store,self.snapshot.name)
        knowledge=Knowledge(self.knowledge_path,self.manifest,engine)
        client=TestClient(create_app(engine,knowledge,self.approved_receipt()))
        params={"backend":"hbase","snapshot_id":self.snapshot.name}
        result=client.get("/api/v2/search",params={**params,"q":"成绩单","limit":10})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()["total"],3)
        for row in self.source_rows[:5]:
            opened=client.get(f"/api/v2/documents/{row['doc_id']}",params=params)
            self.assertEqual(opened.status_code,200,opened.text)
            self.assertEqual(opened.json()["document_id"],row["doc_id"])
        selected_ids=[self.source_rows[i]["doc_id"] for i in (4,1,3,0)]
        selected=client.post("/api/v2/selection/summary",params=params,
            json={"document_ids":selected_ids})
        self.assertEqual(selected.status_code,200,selected.text)
        self.assertEqual(selected.json()["selected_ids"],selected_ids)

    def test_backend_failure_is_not_a_silent_fallback(self):
        from unittest.mock import patch
        client=TestClient(create_app(self.engine,self.knowledge,self.approved_receipt()))
        with self.assertLogs("ustc_know.api.app",level="ERROR"):
            with patch.object(self.engine,"search",side_effect=RuntimeError("synthetic backend down")):
                response=client.get("/api/v2/search",params=self.params(q="成绩单"))
        self.assertEqual(response.status_code,503)
        self.assertEqual(response.json()["error"]["code"],"backend_unavailable")
        self.assertTrue(response.headers.get("X-Request-ID"))

    def test_loopback_only(self):
        app=create_app(self.engine,self.knowledge,self.approved_receipt())
        remote=TestClient(app,client=("203.0.113.7",12345))
        response=remote.get("/healthz")
        self.assertEqual(response.status_code,403)
        self.assertEqual(response.json()["error"]["code"],"loopback_only")
        self.assertTrue(response.headers.get("X-Request-ID"))

    def test_validation_and_uniform_errors(self):
        client=TestClient(create_app(self.engine,self.knowledge,self.approved_receipt()))
        for params in ({"limit":0},{"offset":-1},{"q":"x"*301},{"sort":"random"}):
            r=client.get("/api/v2/search",params=self.params(**params))
            self.assertEqual(r.status_code,422)
            self.assertEqual(set(r.json()),{"error","request_id"})
            self.assertIn("code",r.json()["error"])
        r=client.get("/api/v2/documents/not-an-id",params=self.params())
        self.assertEqual(r.status_code,422)
        r=client.get("/api/v2/not-found")
        self.assertEqual(r.status_code,404)
        self.assertEqual(r.json()["error"]["code"],"not_found")
    def test_selection_is_exact_and_no_silent_truncation(self):
        client=TestClient(create_app(self.engine,self.knowledge,self.approved_receipt()))
        doc_id=next(iter(self.knowledge.rows))
        good=client.post("/api/v2/selection/summary",params=self.params(),json={"document_ids":[doc_id]})
        self.assertEqual(good.status_code,200,good.text)
        self.assertEqual(good.json()["selected_ids"],[doc_id])
        bad=client.post("/api/v2/selection/summary",params=self.params(),json={"document_ids":[doc_id,doc_id]})
        self.assertEqual(bad.status_code,422)

if __name__=="__main__":unittest.main()
