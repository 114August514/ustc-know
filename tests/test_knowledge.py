import json,tempfile,unittest
from pathlib import Path
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from test_snapshot import record
from ustc_know.corpus.snapshot import build_snapshot,verify_snapshot,import_record
from ustc_know.retrieval.sqlite import build_index,SQLiteRetrieval
from ustc_know.knowledge.evidence import paragraphs,check_evidence,Evidence
from ustc_know.knowledge.extract import extract
from ustc_know.knowledge.index import build_knowledge,Knowledge
from ustc_know.knowledge.answer import analyze,ask,answer,summarize_selected
from ustc_know.knowledge.discovery import discover
from ustc_know.knowledge.parsing import parse_file,Budget
from ustc_know.knowledge.files import inventory,Files,build_inventory,load_inventory

class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
    def service(self,rows,kind="full"):
        raw=self.root/"input.jsonl";raw.write_text("".join(json.dumps(r)+"\n" for r in rows))
        s=build_snapshot(raw,self.root/"snapshots",kind)
        idx=build_index(s,self.root/"indexes");e=SQLiteRetrieval(idx,s.name)
        k=build_knowledge(s,self.root/"knowledge")
        return s,k,Knowledge(k,verify_snapshot(s),e)
    def test_exact_evidence_noise_short_lines_and_unicode(self):
        r=import_record(dict(record(),content_text="首页\r\n姓名\n\ue000学号\n😀 申请材料：成绩单\n联系邮箱：abc@example.edu.cn"))
        ps=paragraphs(r)
        self.assertEqual([p.paragraph for p in ps],[2,3,4,5])
        self.assertEqual(ps[1].quote,"\ue000学号")
        self.assertTrue(all(check_evidence(r,p) for p in ps))
        self.assertFalse(check_evidence(r,Evidence(r["document_id"],r["body_sha256"],1,0,1,"wrong")))
        out=answer(r,"申请材料有哪些？")
        self.assertEqual(out["status"],"evidence_found")
        self.assertTrue(all(check_evidence(r,Evidence(**e)) for e in out["evidence"]))
    def test_deadlines_no_guessed_year_no_past_teacher(self):
        rows=[dict(record(1),title="学生报名通知",content_text="请报名。报名截止时间：2026年12月20日。\n申请材料于12月22日前提交。\n报名2026年12月1日至2026年12月19日。"),
              dict(record(2),title="教师招聘",content_text="报名截止时间：2026年12月21日。"),
              dict(record(3),title="学生报名",content_text="报名截止日期：2025年12月20日。"),
              dict(record(4),title="评审通知",content_text="评审专家报名截止时间：2026年12月20日。")]
        s,k,svc=self.service(rows)
        r=svc.document(rows[0]["doc_id"])[1]
        self.assertEqual([(x["date"],x["certainty"]) for x in r["deadlines"]],[("2026-12-20","explicit"),(None,"year_unknown")])
        out=svc.feed(date(2026,12,17))
        self.assertEqual(out["total"],1);self.assertEqual(out["items"][0]["date"],"2026-12-20")
    def test_forms_and_versions_conservative(self):
        rows=[dict(record(1),doc_type="xlsx",title="报名名单",content_text="姓名 学号"),
              dict(record(2),doc_type="docx",title="奖学金申请表",content_text="姓名\n学号\n申请理由"),
              dict(record(3),title="管理办法",published_at="2025-01-01",content_text="第一条"),
              dict(record(4),title="管理办法（修订版）",published_at="2026-01-01",content_text="第二条"),
              dict(record(5,"teach"),title="管理办法（修订版）",content_text="另一个信源"),
              dict(record(6),title="管理办法（更新版）",published_at="2027-01-01",content_text="未来日期")]
        _,_,svc=self.service(rows)
        self.assertEqual(svc.feed(date.today(),"form")["total"],1)
        self.assertEqual(svc.document(rows[2]["doc_id"])[1]["newer_versions"],[rows[3]["doc_id"]])
    def test_attachments_pagination_parent_and_wrong_context(self):
        parent=record(0);rows=[parent]+[dict(record(i),doc_type="pdf",title=f"附件{i}",parent_page_url=parent["canonical_url"]) for i in reversed(range(1,24))]
        orphan=dict(record(24),doc_type="pdf",parent_page_url="https://example.edu.cn/missing");rows.append(orphan)
        s,k,svc=self.service(rows)
        a=svc.attachments(parent["doc_id"]);b=svc.attachments(parent["doc_id"],a["next_offset"])
        self.assertEqual(a["total"],23);self.assertEqual([i["title"] for i in a["items"]+b["items"]],[f"附件{i}" for i in range(1,24)])
        self.assertIsNone(svc.document(orphan["doc_id"])[1]["parent_id"])
        self.assertEqual(svc.document(orphan["doc_id"])[1]["parent_url"],orphan["parent_page_url"])
        with self.assertRaises(ValueError):Knowledge(k,dict(verify_snapshot(s),snapshot_id="wrong"),svc.engine)
        k.write_text("{}")
        with self.assertRaises((ValueError,KeyError)):Knowledge(k,verify_snapshot(s),svc.engine)
    def test_model_selection_validation_and_bounded_input(self):
        row=dict(record(),content_text="报名条件：本科生。\n申请材料：成绩单。\n"+"申请材料 "*2000)
        _,_,svc=self.service([row]);key=row["doc_id"]
        self.assertIn("需要提交哪些材料？",analyze(svc,key)["questions"])
        def good(payload):
            self.assertLessEqual(sum(len(e["quote"]) for e in payload["evidence"]),6000)
            self.assertLessEqual(len(payload["evidence"]),8)
            return '{"evidence_ids":[0]}'
        self.assertEqual(ask(svc,key,"申请材料有哪些？",good)["mode"],"model_selected_extractive")
        for invalid in ("not JSON",'{"evidence_ids":[999]}','{"evidence_ids":[true]}','{"evidence_ids":[0],"answer":"made up"}'):
            out=ask(svc,key,"申请材料有哪些？",lambda _:invalid)
            self.assertEqual(out["mode"],"extractive_fallback")
        self.assertEqual(ask(svc,key,"什么？")["status"],"insufficient_evidence")
    def test_discovery_dynamic_parent_quota_and_scope(self):
        parent="https://example.edu.cn/list"
        html='<a href="download.php?id=1">文件</a><iframe src="/a.pdf"></iframe><object data="/b.docx"></object><span data-file-url="/handler?id=3"></span><a onclick="go(\'/download/4\')">下载</a><a href="https://evil.test/file.pdf">x</a>'
        out=discover(html,parent,{"example.edu.cn"})
        self.assertEqual(len(out["links"]),5)
        self.assertTrue(all(x.parent_url==parent for x in out["links"]))
        self.assertTrue(discover(html,parent,{"example.edu.cn"},2)["truncated"])
        self.assertEqual(len(discover('<a href="/ordinary">x</a>',parent,{"example.edu.cn"})["links"]),0)
    def test_excel_boundaries(self):
        from openpyxl import Workbook
        p=self.root/"sample.xlsx";book=Workbook(write_only=True)
        for i in range(11):
            s=book.create_sheet(str(i+1))
            for j in range(1501 if i==10 else 1):s.append([f"sheet{i+1}row{j+1}"])
        book.save(p)
        all_=parse_file(p,"xlsx")
        self.assertEqual(all_.status,"complete");self.assertIn("sheet11row1501",all_.body)
        ten=parse_file(p,"xlsx",Budget(sheets=10))
        self.assertEqual(ten.status,"partial");self.assertIn("sheet_budget",ten.reasons);self.assertNotIn("sheet11row1",ten.body)
        partial=parse_file(p,"xlsx",Budget(rows_per_sheet=1500))
        self.assertEqual(partial.status,"partial");self.assertIn("row_budget",partial.reasons)
        self.assertIn("sheet11row1500",partial.body);self.assertNotIn("sheet11row1501",partial.body)
        self.assertEqual(parse_file(p,"xlsx",Budget(expanded_bytes=1)).status,"failed")
    def test_file_inventory_and_preview_race(self):
        raw=b"synthetic office file";r=dict(record(),doc_type="docx",file_size=len(raw))
        s,_,svc=self.service([r]);root=self.root/"files";(root/"cs").mkdir(parents=True)
        p=root/"cs"/(r["doc_id"]+".docx");p.write_bytes(raw)
        meta=inventory(s,root);files=Files(svc,root,meta)
        self.assertEqual(files.locate(r["doc_id"]),p)
        with self.assertRaises(ValueError):files.preview(r["doc_id"],self.root/"cache")
        def convert(args,**kw):
            dest=Path(args[args.index("--outdir")+1]);(dest/"input.pdf").write_bytes(b"%PDF-1.4\nsynthetic")
        with patch("ustc_know.knowledge.files.shutil.which",return_value="/mock/soffice"),patch("ustc_know.knowledge.files.subprocess.run",side_effect=convert):
            with ThreadPoolExecutor(max_workers=4) as pool:
                paths=list(pool.map(lambda _:files.preview(r["doc_id"],self.root/"cache",trusted_local=True),range(4)))
            self.assertEqual(len(set(paths)),1);self.assertTrue(paths[0].read_bytes().startswith(b"%PDF-"))
        p.write_bytes(b"x"*len(raw))
        with self.assertRaises(ValueError):files.locate(r["doc_id"])

    def test_time_and_blank_line_offsets(self):
        r=import_record(dict(record(),title="学生申请通知",content_text="首页\n\n申请材料于2026年12月20日17:30前提交。\r\n申请材料于12月22日9时前提交。"))
        result=extract(r)
        self.assertEqual([(x["date"],x["time"]) for x in result["deadlines"]],[("2026-12-20","17:30"),(None,"09:00")])
        self.assertEqual([x["evidence"]["paragraph"] for x in result["deadlines"]],[3,4])
        self.assertTrue(all(check_evidence(r,Evidence(**x["evidence"])) for x in result["deadlines"]))

    def test_selected_exact_ids_restricted_selector(self):
        rows=[dict(record(i,"i_ustc" if i==1 else "cs"),title="申请材料",content_text="申请材料：成绩单") for i in range(1,14)]
        _,_,svc=self.service(rows)
        keys=[rows[i]["doc_id"] for i in (4,2,0)]
        out=summarize_selected(svc,keys)
        self.assertEqual(out["selected_ids"],keys)
        self.assertEqual([x["document_id"] for x in out["items"]],keys)
        with self.assertRaises(ValueError):summarize_selected(svc,[r["doc_id"] for r in rows])
        with self.assertRaises(ValueError):summarize_selected(svc,[keys[0],"missing"])
        def forbidden(_):self.fail("restricted document must not reach selector")
        self.assertEqual(ask(svc,rows[0]["doc_id"],"申请材料有哪些",forbidden)["mode"],"extractive_restricted")

    def test_inventory_is_immutable(self):
        raw=b"synthetic";r=dict(record(),doc_type="pdf",file_size=len(raw))
        s,_,svc=self.service([r]);root=self.root/"files";(root/"cs").mkdir(parents=True)
        p=root/"cs"/(r["doc_id"]+".pdf");p.write_bytes(raw)
        target=build_inventory(s,root,self.root/"inventory")
        meta=load_inventory(target,verify_snapshot(s))
        self.assertEqual(Files(svc,root,meta).locate(r["doc_id"]),p)
        self.assertEqual(build_inventory(s,root,self.root/"inventory"),target)
        p.write_bytes(b"x"*len(raw))
        with self.assertRaises(ValueError):build_inventory(s,root,self.root/"inventory")

    def test_formula_and_docx_table(self):
        from openpyxl import Workbook
        from docx import Document
        p=self.root/"formula.xlsx";b=Workbook();b.active.append(["姓名","=1+1"]);b.save(p)
        parsed=parse_file(p,"xlsx")
        self.assertIn("=1+1",parsed.body);self.assertEqual(parsed.status,"partial")
        self.assertIn("formula_not_evaluated",parsed.reasons)
        doc=Document();doc.add_paragraph("申请材料");table=doc.add_table(rows=1,cols=2)
        table.cell(0,0).text="姓名";table.cell(0,1).text="学号";p=self.root/"table.docx";doc.save(p)
        parsed=parse_file(p,"docx");self.assertEqual(parsed.status,"complete")
        self.assertIn("姓名\t学号",parsed.body)

    def test_crawl_page_quota_dynamic_download_and_search(self):
        import io,httpx
        from openpyxl import Workbook
        from ustc_know.knowledge.crawler import collect_site,CrawlBudget
        from ustc_know.retrieval.contract import Query
        book=Workbook()
        for i in range(10):book.create_sheet(str(i))
        book.worksheets[-1]["A1"]="跨院系助学金"
        b=io.BytesIO();book.save(b);file=b.getvalue()
        def handler(req):
            if req.url.path=="/":
                return httpx.Response(200,text='<html><h1>校园</h1><nav>保研</nav><a href="/download-center">下载中心</a></html>',headers={"content-type":"text/html"})
            if req.url.path=="/download-center":
                return httpx.Response(200,text='<h1>下载中心</h1><a href="/guide.xlsx">指南</a><a href="/FileDownload.php?id=1">动态下载</a><a href="/download/invalid">失效</a>',headers={"content-type":"text/html"})
            if req.url.path in ("/guide.xlsx","/FileDownload.php"):
                return httpx.Response(200,content=file,headers={"content-type":"application/octet-stream","content-disposition":"attachment; filename=guide.xlsx"})
            if req.url.path=="/download/invalid":
                return httpx.Response(302,headers={"location":"https://evil.test/forbidden"})
            self.fail("out-of-scope request")
        for limit in (1,2):
            with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                rows,diag=collect_site(client,["https://example.edu.cn/"],{"example.edu.cn"},("cs","Synthetic","college"),self.root/f"files-{limit}",CrawlBudget(pages=limit,discovery_pages=2,attachments=3))
            self.assertEqual(diag["attachments_saved"],2)
            self.assertEqual(diag["attachments_with_parent_url"],2)
            self.assertEqual(diag["attachments_with_indexed_parent"],0 if limit==1 else 2)
            self.assertEqual(diag["fetch_failed"],1)
            self.assertTrue(all(r["parse_status"]=="complete" and "跨院系助学金" in r["content_text"] for r in rows if r["doc_type"]=="xlsx"))
            snap,_,svc=self.service(rows)
            # Same source/title/body are intentionally deduplicated by search;
            # direct lookups for both files remain present.
            self.assertEqual(svc.engine.search(Query("跨院系助学金")).total,1)
            self.assertEqual(svc.engine.search(Query("保研")).total,0)
            self.assertEqual(verify_snapshot(snap)["format_counts"]["xlsx"],2)

    def test_empty_sheet_and_ten_sheet_boundary(self):
        from openpyxl import Workbook
        from ustc_know.retrieval.contract import Query
        for n in (10,11):
            b=Workbook();b.active.title="empty"
            for i in range(n-1):b.create_sheet(str(i))
            b.worksheets[-1]["A1"]="跨院系助学金";p=self.root/f"{n}.xlsx";b.save(p)
            parsed=parse_file(p,"xlsx")
            self.assertEqual(parsed.status,"complete");self.assertEqual(parsed.units,n)
            s,_,svc=self.service([dict(record(n),doc_type="xlsx",content_text=parsed.body,parse_status=parsed.status)])
            self.assertEqual(svc.engine.search(Query("跨院系助学金")).total,1)
            self.assertEqual(verify_snapshot(s)["parse_status_counts"],{"complete":1})

    def test_source_suffix_version_and_contact_formats(self):
        rows=[dict(record(1),title="学籍管理办法: Synthetic source",published_at="2025-01-01",content_text="第一条"),
              dict(record(2),title="学籍管理办法",published_at="2026-01-01",content_text="第二条"),
              dict(record(3),title="咨询",content_text="联系电话：13812345678；苏州 0512-12345678；上海 021-12345678")]
        _,_,svc=self.service(rows)
        self.assertEqual(svc.document(rows[0]["doc_id"])[1]["newer_versions"],[rows[1]["doc_id"]])
        self.assertEqual(len(svc.document(rows[2]["doc_id"])[1]["contacts"]),3)

    def test_empty_workbook_is_metadata(self):
        from openpyxl import Workbook
        p=self.root/"empty.xlsx";Workbook().save(p)
        parsed=parse_file(p,"xlsx")
        self.assertEqual(parsed.status,"metadata_only")
        self.assertIn("empty_workbook",parsed.reasons)

    def test_knowledge_uses_same_backend_context(self):
        from test_pipeline import MemoryStore,posting_rows
        from ustc_know.pipeline.hbase import publish
        from ustc_know.pipeline.batch import Run
        from ustc_know.retrieval.hbase import HBaseRetrieval
        rows=[dict(record(1),title="报名",content_text="申请材料于2026年12月20日前提交。"),dict(record(2),title="附件1",doc_type="pdf",parent_page_url=record(1)["canonical_url"])]
        snap,k,sq=self.service(rows)
        m=verify_snapshot(snap);store=MemoryStore();publish(store,Run.new(m),snap,posting_rows(snap))
        hb=Knowledge(k,m,HBaseRetrieval(store,snap.name))
        self.assertEqual(hb.feed(date(2026,12,17))["items"],sq.feed(date(2026,12,17))["items"])
        self.assertEqual(hb.attachments(rows[0]["doc_id"])["items"],sq.attachments(rows[0]["doc_id"])["items"])
        self.assertEqual(ask(hb,rows[0]["doc_id"],"申请材料")["context"]["backend"],"hbase")
