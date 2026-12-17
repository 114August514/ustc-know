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
from ustc_know.knowledge.parsing import parse_file,Budget,_ocr_pdf,_legacy_office,_parse_external_archive,Parsed
from ustc_know.knowledge.files import inventory,Files,build_inventory,load_inventory,run_isolated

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
        html='<nav><a href="/nav.pdf">导航附件</a></nav><a href="download.php?id=1">文件</a><iframe src="/a.pdf"></iframe><object data="/b.docx"></object><span data-file-url="/handler?id=3"></span><a onclick="go(\'/download/4\')">下载</a><a href="https://evil.test/file.pdf">x</a>'
        out=discover(html,parent,{"example.edu.cn"})
        self.assertEqual(len(out["links"]),5)
        self.assertNotIn("https://example.edu.cn/nav.pdf",[x.url for x in out["links"]])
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
        from ustc_know.knowledge.preview import PREVIEW_VERSION
        tools=("/usr/bin/soffice","/usr/bin/bwrap","/usr/bin/prlimit","synthetic version")
        with patch("ustc_know.knowledge.files.converter",return_value=None):
            self.assertIsNone(files.preview(r["doc_id"],self.root/"cache"))
        commands=[]
        def fake_run(args,timeout):
            commands.append(args)
            work=Path(args[args.index("--bind")+1])
            (work/"input.pdf").write_bytes(b"%PDF-1.4\nsynthetic")
        with patch("ustc_know.knowledge.files.converter",return_value=tools),patch("ustc_know.knowledge.files.run_isolated",side_effect=fake_run):
            with ThreadPoolExecutor(max_workers=4) as pool:
                paths=list(pool.map(lambda _:files.preview(r["doc_id"],self.root/"cache"),range(4)))
            self.assertEqual(len(set(paths)),1);self.assertTrue(paths[0].read_bytes().startswith(b"%PDF-"))
            self.assertIn(PREVIEW_VERSION,paths[0].parts)
            self.assertEqual(len(commands),1)
            command=commands[0]
            self.assertIn("--unshare-all",command)
            self.assertIn("--clearenv",command)
            self.assertIn("--data=1073741824",command)
            self.assertIn("--fsize=134217728",command)
            idx=command.index("/input")
            self.assertEqual(command[idx-2],"--ro-bind")
            self.assertNotIn("/home",command)
            self.assertNotIn("--share-net",command)
            paths[0].write_bytes(b"not pdf")
            with self.assertRaises(ValueError):files.preview(r["doc_id"],self.root/"cache")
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
                return httpx.Response(200,text='<html><h1>校园</h1><nav><a href="/nav-only.pdf">保研</a></nav><a href="/download-center">下载中心</a></html>',headers={"content-type":"text/html"})
            if req.url.path=="/nav-only.pdf":
                self.fail("navigation attachment must not consume crawler budget")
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

    def test_deadline_semantics_internal_and_dedup(self):
        student="报名截止时间为2026年12月20日18:00。"
        rows=[
            dict(record(1),title="硕士留学项目奖学金",content_text="截至2027年9月1日，申请者须未满30周岁。"),
            dict(record(2),title="本科留学项目奖学金",content_text="至2027年9月1日之前未满18周岁的申请者须提交材料。"),
            dict(record(3),title="优秀大学生夏令营报名人数",content_text="截至6月28日，夏令营报名网站共收到有效报名6400余人。"),
            dict(record(4),title="学校财务年终决算通知",content_text="各单位应认真清理款项，并于2026年12月20日前提交财务处进行账务结算处理。"),
            dict(record(5),title="学生先进班集体申报通知",content_text="申报材料由班主任上传后，学院审核截止时间为9月30日。"),
            dict(record(6),title="学生报名通知",content_text=student),
            dict(record(7),title="学生报名通知副本",content_text=student),
            dict(record(8),title="学生报名通知（无年份）",content_text="报名截止时间为12月20日。"),
        ]
        _,_,svc=self.service(rows)
        self.assertEqual(svc.document(rows[0]["doc_id"])[1]["deadlines"],[])
        self.assertEqual(svc.document(rows[1]["doc_id"])[1]["deadlines"],[])
        self.assertEqual(svc.document(rows[2]["doc_id"])[1]["deadlines"],[])
        events=svc.feed(date(2026,12,17))
        self.assertEqual(events["total"],1)
        self.assertEqual(events["items"][0]["document_id"],rows[5]["doc_id"])
        self.assertEqual(events["items"][0]["audience"],"general")
        self.assertEqual(svc.feed(date(2026,12,17),include_internal=True)["total"],2)
        unknown=svc.feed(date(2026,12,17),"undated_deadline")
        self.assertEqual(unknown["total"],1)
        self.assertEqual(unknown["items"][0]["certainty"],"year_unknown")

    def test_excel_column_budget_is_bounded_and_visible(self):
        from openpyxl import Workbook
        p=self.root/"wide.xlsx";book=Workbook();sheet=book.active
        sheet["A1"]="visible";sheet["XFD1"]="outside-budget";book.save(p)
        parsed=parse_file(p,"xlsx",Budget(columns=256))
        self.assertEqual(parsed.status,"partial")
        self.assertIn("column_budget",parsed.reasons)
        self.assertIn("visible",parsed.body)
        self.assertNotIn("outside-budget",parsed.body)

    def test_deadline_statistics_ranges_and_title_year_evidence(self):
        rows=[
            dict(record(1),title="多措并举，精准宣传，夏令营报名人数再创新高",content_text="截止7月13日，我校优秀大学生夏令营共收到来自全国百余所高校1.8万余人的申请，报名人数再创新高。"),
            dict(record(2),title="2026年秋季学期本科生选课通知",content_text="放弃课程修读开放申请时间为春季3-16周，秋季3-18周。课程最后一次课堂授课结束当天截止申请。"),
            dict(record(3),title="数学学科学位授予标准",content_text="博士生开题评议组由3-5名专家组成，最迟应于第四学期完成。"),
            dict(record(4),title="关于开展2027年寒假返家乡社会实践活动的通知",content_text="请于1月4日前报名，2月19日前提交总结材料。"),
            dict(record(5),title="国家同步辐射实验室2021年研究生复试公告",content_text="学生需要在3月23日前提交以下材料。"),
            dict(record(6),title="2025-2026学年研究生通知",content_text="报名截止时间为3月23日。"),
            dict(record(7),title="厦门市2027届选拔公告",content_text="报名截止时间为12月19日。"),
            dict(record(8),title="厦门市2027届优培生选拔公告",content_text="须在2027年12月31日前完成博士后出站。"),
        ]
        _,_,svc=self.service(rows)
        for r in rows[:3]+[rows[7]]:
            self.assertEqual(svc.document(r["doc_id"])[1]["deadlines"],[])
        inferred=svc.document(rows[3]["doc_id"])[1]["deadlines"]
        self.assertEqual([e["date"] for e in inferred],["2027-01-04","2027-02-19"])
        self.assertTrue(all(e["certainty"]=="inferred_title_year" and e["year_evidence"]=={"title":rows[3]["title"]} for e in inferred))
        self.assertEqual(svc.document(rows[4]["doc_id"])[1]["deadlines"][0]["date"],"2021-03-23")
        self.assertEqual(svc.document(rows[4]["doc_id"])[1]["deadlines"][0]["certainty"],"inferred_title_year")
        self.assertIsNone(svc.document(rows[5]["doc_id"])[1]["deadlines"][0]["date"])
        self.assertIsNone(svc.document(rows[6]["doc_id"])[1]["deadlines"][0]["date"])

    def test_attachment_deadline_uses_parent_title(self):
        parent=record(1);parent["title"]="2027年学生奖学金申请通知"
        child=dict(record(2),doc_type="pdf",title="附件下载",parent_page_url=parent["canonical_url"],
                   content_text="申请材料于2026年12月20日前提交。")
        _,_,svc=self.service([parent,child])
        item=svc.feed(date(2026,12,17))["items"][0]
        self.assertEqual(item["title"],parent["title"])
        self.assertEqual(item["document_title"],"附件下载")
        self.assertEqual(item["document_id"],child["doc_id"])

    def test_scanned_pdf_ocr_page_budget(self):
        import subprocess
        p=self.root/"scan.pdf";p.write_bytes(b"%PDF-1.4 synthetic")
        def which(name):return {"pdfinfo":"/pdfinfo","pdftoppm":"/pdftoppm","tesseract":"/tesseract"}.get(name)
        def run(args,**kwargs):
            if args[0]=="/pdfinfo":
                return subprocess.CompletedProcess(args,0,stdout="Pages:          2\n")
            if args[0]=="/pdftoppm":
                count=int(args[args.index("-l")+1]);prefix=Path(args[-1])
                for i in range(1,count+1):(prefix.parent/f"page-{i}.png").write_bytes(b"image")
                return subprocess.CompletedProcess(args,0,stdout="")
            if args[0]=="/tesseract":
                return subprocess.CompletedProcess(args,0,stdout="奖学金申请表\n")
            self.fail(f"unexpected command {args[0]}")
        with patch("ustc_know.knowledge.parsing.shutil.which",side_effect=which),patch("ustc_know.knowledge.parsing.subprocess.run",side_effect=run):
            full=_ocr_pdf(p,Budget(ocr_pages=2))
            partial=_ocr_pdf(p,Budget(ocr_pages=1))
        self.assertEqual(full.status,"complete")
        self.assertIn("ocr_applied",full.reasons)
        self.assertIn("奖学金申请表",full.body)
        self.assertEqual(partial.status,"partial")
        self.assertIn("ocr_page_budget",partial.reasons)

    def test_zip_safe_member_parsing_and_limits(self):
        import io,zipfile
        from openpyxl import Workbook
        book=Workbook();book.active["A1"]="压缩包内唯一课程关键词"
        stream=io.BytesIO();book.save(stream)
        p=self.root/"bundle.zip"
        with zipfile.ZipFile(p,"w") as archive:
            archive.writestr("forms/application.xlsx",stream.getvalue())
            archive.writestr("../../outside.txt","must not be extracted")
        parsed=parse_file(p,"zip")
        self.assertEqual(parsed.status,"partial")
        self.assertIn("压缩包内唯一课程关键词",parsed.body)
        self.assertIn("archive_unsupported_members",parsed.reasons)
        self.assertFalse((self.root.parent/"outside.txt").exists())
        limited=parse_file(p,"zip",Budget(archive_members=1))
        self.assertEqual(limited.status,"partial")
        self.assertIn("archive_member_budget",limited.reasons)

    def test_published_year_inference_is_nearby_and_not_recurring(self):
        rows=[
            dict(record(1),title="学生报名通知",published_at="2026-12-17",collected_at="2026-12-18T00:00:00Z",content_text="请于1月4日前报名。"),
            dict(record(2),title="学生报名通知",published_at="2026-01-02",content_text="请于12月22日前提交。"),
            dict(record(3),title="年度报名通知",published_at="2026-06-20",content_text="每年7月1日前报名。"),
        ]
        _,_,svc=self.service(rows)
        a=svc.document(rows[0]["doc_id"])[1]["deadlines"][0]
        b=svc.document(rows[1]["doc_id"])[1]["deadlines"][0]
        c=svc.document(rows[2]["doc_id"])[1]["deadlines"][0]
        self.assertEqual((a["date"],a["certainty"]),("2027-01-04","inferred_published_year"))
        self.assertEqual((b["date"],b["certainty"]),(None,"year_unknown"))
        self.assertEqual((c["date"],c["certainty"]),(None,"year_unknown"))
        short=dict(record(4),title="学生报名通知",content_text="报名截止日期为27年5月20日。")
        short_result=extract(import_record(short))["deadlines"][0]
        self.assertEqual((short_result["date"],short_result["certainty"]),("2027-05-20","explicit_short_year"))

    def test_shortest_period_not_submission_deadline_and_title_bracket_year(self):
        rows=[
            dict(record(1),title="毕业论文住宿申请通知",content_text="住宿时间最迟到27年5月20日。"),
            dict(record(2),title="学字〔2026〕23号先进毕业班通知",content_text="报送材料截止时间为5月27日。"),
            dict(record(3),title="关于报名参加大学生创新大赛（2026）的通知",content_text="报名截止时间为9月15日。"),
            dict(record(4),title="2015暑期补课通知 [2015-06-25]",content_text="报名截止日期为7月1日。"),
        ]
        _,_,svc=self.service(rows)
        self.assertEqual(svc.document(rows[0]["doc_id"])[1]["deadlines"],[])
        for r,expected in zip(rows[1:],("2026-05-27","2026-09-15","2015-07-01")):
            event=svc.document(r["doc_id"])[1]["deadlines"][0]
            self.assertEqual(event["date"],expected)
            self.assertEqual(event["certainty"],"inferred_title_year")

    def test_converter_timeout_kills_process_group(self):
        import subprocess,signal
        class Hanging:
            pid=43210
            returncode=None
            def __init__(self):self.calls=0
            def communicate(self,timeout=None):
                self.calls+=1
                if self.calls==1:raise subprocess.TimeoutExpired(["soffice"],timeout)
                self.returncode=-signal.SIGKILL
                return (b"",b"")
        process=Hanging()
        with patch("ustc_know.knowledge.files.subprocess.Popen",return_value=process),patch("ustc_know.knowledge.files.os.killpg") as killpg:
            with self.assertRaises(subprocess.TimeoutExpired):run_isolated(["soffice"],1)
        killpg.assert_called_once_with(process.pid,signal.SIGKILL)
        self.assertEqual(process.calls,2)

    def test_legacy_text_requires_sandbox_and_runs_network_isolated(self):
        import subprocess
        source=self.root/"legacy.doc";source.write_bytes(b"synthetic OLE")
        def which(name):return {"bwrap":"/usr/bin/bwrap","antiword":"/usr/bin/antiword"}.get(name)
        def convert(args,**kwargs):return subprocess.CompletedProcess(args,0,stdout="legacy text")
        with patch("ustc_know.knowledge.parsing.shutil.which",side_effect=which),patch("ustc_know.knowledge.parsing.subprocess.run",side_effect=convert) as run:
            result=_legacy_office(source,"doc",Budget())
        command=run.call_args.args[0]
        self.assertIn("--unshare-all",command)
        self.assertIn("--ro-bind",command)
        self.assertEqual(result.status,"partial")
        self.assertIn("legacy_text_extractor",result.reasons)
        with patch("ustc_know.knowledge.parsing.shutil.which",side_effect=lambda name:"/usr/bin/bwrap" if name=="bwrap" else None):
            unavailable=_legacy_office(source,"doc",Budget())
        self.assertEqual(unavailable.status,"metadata_only")
        self.assertIn("libreoffice_unavailable",unavailable.reasons)

    @unittest.skipUnless(__import__("shutil").which("libreoffice") and __import__("shutil").which("bwrap"),"sandboxed LibreOffice not installed")
    def test_real_sandboxed_legacy_doc_conversion(self):
        import subprocess
        from docx import Document
        docx=self.root/"synthetic.docx";doc=Document();doc.add_paragraph("旧版 Word 沙箱解析专用关键词");doc.save(docx)
        subprocess.run(["libreoffice","-env:UserInstallation="+(self.root/"profile").as_uri(),"--headless","--convert-to","doc","--outdir",str(self.root),str(docx)],check=True,timeout=30,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        parsed=parse_file(self.root/"synthetic.doc","doc",Budget(seconds=60))
        self.assertEqual(parsed.status,"partial")
        self.assertIn("legacy_sandbox_conversion",parsed.reasons)
        self.assertIn("旧版 Word 沙箱解析专用关键词",parsed.body)

    def test_review_export_redacts_contacts_and_identity_numbers(self):
        from scripts.export_knowledge_review import redact
        raw="name@example.edu.cn 13812345678 0551-63601234 340102199001011234"
        cleaned=redact(raw)
        self.assertNotIn("name@example.edu.cn",cleaned)
        self.assertNotIn("13812345678",cleaned)
        self.assertNotIn("0551-63601234",cleaned)
        self.assertNotIn("340102199001011234",cleaned)
        self.assertEqual(cleaned.count("[REDACTED]"),4)

    def test_deduplication_never_collapses_distinct_sources(self):
        content="姓名\n学号\n申请理由\n报名截止时间为2026年12月20日。"
        rows=[
            dict(record(1,"cs"),doc_type="docx",title="奖学金申请表",content_text=content),
            dict(record(2,"teach"),doc_type="docx",title="奖学金申请表",content_text=content),
        ]
        _,_,svc=self.service(rows)
        self.assertEqual(svc.feed(date(2026,12,17),"form")["total"],2)
        self.assertEqual(svc.feed(date(2026,12,17),"deadline")["total"],2)

    def test_ocr_empty_pages_are_not_falsely_complete(self):
        import subprocess
        p=self.root/"blank-scan.pdf";p.write_bytes(b"%PDF-1.4 synthetic")
        def which(name):return {"pdfinfo":"/pdfinfo","pdftoppm":"/pdftoppm","tesseract":"/tesseract"}.get(name)
        def run(args,**kwargs):
            if args[0]=="/pdfinfo":return subprocess.CompletedProcess(args,0,stdout="Pages: 2\n")
            if args[0]=="/pdftoppm":
                prefix=Path(args[-1])
                for i in (1,2):(prefix.parent/f"page-{i}.png").write_bytes(b"image")
                return subprocess.CompletedProcess(args,0,stdout="")
            return subprocess.CompletedProcess(args,0,stdout="")
        with patch("ustc_know.knowledge.parsing.shutil.which",side_effect=which),patch("ustc_know.knowledge.parsing.subprocess.run",side_effect=run):
            parsed=_ocr_pdf(p,Budget(ocr_pages=2))
        self.assertEqual(parsed.status,"unreadable_scan")
        self.assertIn("ocr_empty",parsed.reasons)

    def test_pdf_timeout_automatically_retries_small_ocr_budget(self):
        import json,subprocess
        p=self.root/"retry.pdf";p.write_bytes(b"%PDF-1.4 synthetic")
        class Fake:
            def __init__(self,pid,mode):self.pid=pid;self.mode=mode;self.returncode=0;self.calls=0
            def communicate(self,timeout=None):
                self.calls+=1
                if self.mode=="timeout" and timeout==60:raise subprocess.TimeoutExpired(["python"],timeout)
                if self.mode=="timeout":return (b"",b"")
                payload={"body":"first five pages","status":"partial","reasons":["ocr_applied","ocr_page_budget"],"units":5}
                return (json.dumps(payload).encode(),b"")
            def kill(self):self.returncode=-9
        first=Fake(43211,"timeout");second=Fake(43212,"success")
        with patch("ustc_know.knowledge.parsing.subprocess.Popen",side_effect=[first,second]) as popen,patch("ustc_know.knowledge.parsing.os.killpg") as killpg:
            parsed=parse_file(p,"pdf")
        self.assertEqual(parsed.status,"partial")
        self.assertIn("ocr_page_budget",parsed.reasons)
        self.assertEqual(popen.call_count,2)
        first_args=popen.call_args_list[0].args[0]
        second_args=popen.call_args_list[1].args[0]
        self.assertEqual(json.loads(first_args[5])["ocr_dpi"],100)
        fallback=json.loads(second_args[5])
        self.assertEqual((fallback["seconds"],fallback["ocr_pages"],fallback["ocr_dpi"]),(90,5,80))
        killpg.assert_called_once_with(first.pid,__import__("signal").SIGKILL)

    def test_rar_members_are_streamed_without_path_extraction(self):
        import io,subprocess
        archive=self.root/"legacy.rar";archive.write_bytes(b"Rar!\x1a\x07synthetic")
        def listing(args,**kwargs):
            return subprocess.CompletedProcess(args,0,stdout="forms/application.docx\n../../escape.txt\n")
        class Member:
            def __init__(self,*args,**kwargs):self.stdout=io.BytesIO(b"member bytes")
            def wait(self,timeout=None):return 0
            def kill(self):pass
        with patch("ustc_know.knowledge.parsing.shutil.which",return_value="/usr/bin/bsdtar"),patch("ustc_know.knowledge.parsing.subprocess.run",side_effect=listing),patch("ustc_know.knowledge.parsing.subprocess.Popen",side_effect=Member) as popen,patch("ustc_know.knowledge.parsing._parse_file",return_value=Parsed("申请表内容","complete",(),1)):
            parsed=_parse_external_archive(archive,Budget())
        self.assertEqual(parsed.status,"partial")
        self.assertIn("申请表内容",parsed.body)
        self.assertIn("archive_unsupported_members",parsed.reasons)
        self.assertEqual(popen.call_args.args[0][-2:],["--","forms/application.docx"])
        self.assertFalse((self.root.parent/"escape.txt").exists())

    def test_rar_archive_member_budget_and_missing_bsdtar(self):
        import io,subprocess
        archive=self.root/"many.rar";archive.write_bytes(b"Rar!\x1a\x07synthetic")
        names="".join(f"doc{i}.docx\n" for i in range(4))
        class Member:
            def __init__(self,*args,**kwargs):self.stdout=io.BytesIO(b"member bytes")
            def wait(self,timeout=None):return 0
            def kill(self):pass
        with patch("ustc_know.knowledge.parsing.shutil.which",return_value="/usr/bin/bsdtar"),patch("ustc_know.knowledge.parsing.subprocess.run",return_value=subprocess.CompletedProcess([],0,stdout=names)),patch("ustc_know.knowledge.parsing.subprocess.Popen",side_effect=Member) as popen,patch("ustc_know.knowledge.parsing._parse_file",return_value=Parsed("body","complete",(),1)):
            parsed=_parse_external_archive(archive,Budget(archive_members=2))
        self.assertIn("archive_member_budget",parsed.reasons)
        self.assertEqual(popen.call_count,2)
        with patch("ustc_know.knowledge.parsing.shutil.which",return_value=None):
            missing=_parse_external_archive(archive,Budget())
        self.assertEqual(missing.status,"metadata_only")
        self.assertIn("external_archive_tool_unavailable",missing.reasons)

    def test_collector_sniffs_rar_gzip_and_7z(self):
        from ustc_know.knowledge.crawler import format_of
        self.assertEqual(format_of("https://example.edu.cn/a.rar",{},b"Rar!\x1a\x07payload"),"zip")
        self.assertEqual(format_of("https://example.edu.cn/a.gz",{},b"\x1f\x8bpayload"),"zip")
        self.assertEqual(format_of("https://example.edu.cn/a.7z",{},b"7z\xbc\xaf\x27\x1cpayload"),"zip")

    def test_ole_legacy_word_mislabeled_docx_is_detected(self):
        from ustc_know.knowledge.parsing import _parse_file
        path=self.root/"legacy.docx";path.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1")+b"synthetic")
        with patch("ustc_know.knowledge.parsing._legacy_office",return_value=Parsed("legacy body","metadata_only",("legacy_text_extractor_unavailable",),0)) as convert:
            parsed=_parse_file(path,"docx",Budget())
        convert.assert_called_once_with(path,"doc",Budget(),False)
        self.assertEqual(parsed.status,"metadata_only")
        self.assertIn("format_signature_mismatch",parsed.reasons)

    def test_crawler_detects_ole_docx_as_legacy_doc(self):
        from ustc_know.knowledge.crawler import format_of
        raw=bytes.fromhex("d0cf11e0a1b11ae1")+b"legacy"
        self.assertEqual(format_of("https://example.edu.cn/download.docx",{"content-type":"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},raw),"doc")

    def test_mislabeled_legacy_conversion_timeout_is_structured(self):
        from ustc_know.knowledge.parsing import _parse_file
        import subprocess
        path=self.root/"legacy.docx";path.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1")+b"synthetic")
        with patch("ustc_know.knowledge.parsing._legacy_office",side_effect=subprocess.TimeoutExpired(["antiword"],60)):
            parsed=_parse_file(path,"docx",Budget())
        self.assertEqual(parsed.status,"failed")
        self.assertIn("parser_timeout",parsed.reasons)

    def test_textless_pdf_automatically_uses_ocr(self):
        import subprocess
        from ustc_know.knowledge.parsing import _parse_file
        path=self.root/"converted-scan.pdf";path.write_bytes(b"%PDF-1.4 synthetic")
        def which(name):return {"pdftotext":"/pdftotext","pdfinfo":"/pdfinfo","pdftoppm":"/pdftoppm","tesseract":"/tesseract"}.get(name)
        def run(args,**kwargs):
            if args[0]=="/pdftotext":
                Path(args[-1]).write_text("")
                return subprocess.CompletedProcess(args,0,stdout="")
            if args[0]=="/pdfinfo":return subprocess.CompletedProcess(args,0,stdout="Pages: 1\n")
            if args[0]=="/pdftoppm":
                Path(args[-1]+"-1.png").write_bytes(b"image")
                return subprocess.CompletedProcess(args,0,stdout="")
            return subprocess.CompletedProcess(args,0,stdout="扫描文档关键词")
        with patch("ustc_know.knowledge.parsing.shutil.which",side_effect=which),patch("ustc_know.knowledge.parsing.subprocess.run",side_effect=run):
            parsed=_parse_file(path,"pdf",Budget(ocr_pages=1))
        self.assertEqual(parsed.status,"complete")
        self.assertIn("扫描文档关键词",parsed.body)
        self.assertIn("ocr_applied",parsed.reasons)

    def test_legacy_office_timeout_also_retries_with_bounded_ocr(self):
        import json,subprocess
        p=self.root/"legacy.doc";p.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1")+b"synthetic")
        class Fake:
            def __init__(self,pid,mode):self.pid=pid;self.mode=mode;self.returncode=0
            def communicate(self,timeout=None):
                if self.mode=="timeout" and timeout==60:raise subprocess.TimeoutExpired(["python"],timeout)
                if self.mode=="timeout":return (b"",b"")
                payload={"body":"legacy first pages","status":"partial","reasons":["legacy_sandbox_conversion","ocr_page_budget"],"units":5}
                return (json.dumps(payload).encode(),b"")
            def kill(self):self.returncode=-9
        first=Fake(53211,"timeout");second=Fake(53212,"success")
        with patch("ustc_know.knowledge.parsing.subprocess.Popen",side_effect=[first,second]) as popen,patch("ustc_know.knowledge.parsing.os.killpg"):
            parsed=parse_file(p,"doc")
        self.assertEqual(parsed.status,"partial")
        self.assertEqual(popen.call_count,2)
        self.assertEqual(json.loads(popen.call_args_list[1].args[0][5])["ocr_pages"],5)
