"""Unit tests for URL normalization, multi-format parsing, BM25 ranking, and SQLite export."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pymupdf as fitz
from docx import Document as DocxDocument
from openpyxl import Workbook
from pptx import Presentation

from ustc_search.export_sqlite import export_sqlite_artifacts, search_sqlite_fts
from ustc_search.parser import (
    canonicalize_url,
    detect_doc_type,
    extract_publish_date,
    parse_binary_document,
    parse_html,
)
from ustc_search.schema import make_doc_id, make_row_key
from ustc_search.search_engine import score_candidates

SAMPLE_SITE = {
    "id": "teach",
    "name": "中科大教务处",
    "dept_type": "admin",
    "opportunity_relevant": True,
}


def test_canonicalize_url_strips_fragment_and_blocks_credentials() -> None:
    assert canonicalize_url("https://www.teach.ustc.edu.cn/download/all#top") == "https://www.teach.ustc.edu.cn/download/all"
    assert canonicalize_url("https://cs.ustc.edu.cn/20158/list.htm?utm_source=x&page=2") == "https://cs.ustc.edu.cn/20158/list.htm?page=2"
    assert canonicalize_url("https://cs.ustc.edu.cn/?token=secret123") is None
    assert canonicalize_url("https://cs.ustc.edu.cn/?JSESSIONID=abc") is None
    assert canonicalize_url("https://user:pass@cs.ustc.edu.cn/") is None
    assert canonicalize_url("javascript:void(0)") is None


def test_deterministic_ids_and_salted_row_key() -> None:
    d1 = make_doc_id("https://cs.ustc.edu.cn/20158/list.htm")
    d2 = make_doc_id("https://cs.ustc.edu.cn/20158/list.htm")
    assert d1 == d2 and len(d1) == 16
    rk = make_row_key("cs", d1)
    parts = rk.split("_")
    assert len(parts) == 3 and len(parts[0]) == 2 and parts[1] == "cs" and parts[2] == d1


def test_extract_publish_date() -> None:
    assert extract_publish_date("", "https://saids.ustc.edu.cn/2026/0409/c15436a726133/page.htm") == "2026-04-09"
    assert extract_publish_date("发布时间：2026-10-15\n正文内容", "https://www.teach.ustc.edu.cn/notice/1.html") == "2026-10-15"
    assert extract_publish_date("2025年12月19日截止", "https://www.teach.ustc.edu.cn/a.html") == "2025-12-19"


def test_parse_html_links_priority_and_js_shell() -> None:
    html = """
    <html>
      <head><title>教务处通知</title></head>
      <body>
        <nav><a href="/about">关于</a></nav>
        <h1>2026年大研计划通知</h1>
        <p>发布日期：2026-09-24。请下载附件查看细则。</p>
        <a href="/wp-content/uploads/2026/09/guide.pdf">申报指南PDF</a>
        <a href="/download/all">文档下载中心</a>
        <span sudyfile-attr="{'url':'/_upload/article/files/test.docx'}">申请表</span>
        <a href="/category/notice/feed">RSS订阅</a>
        <a href="/sitemap.xml">站点地图</a>
        <a href="/column/182">硕士招生简章</a>
        <script>console.log("ignore me");</script>
      </body>
    </html>
    """.encode("utf-8")

    rec, links = parse_html("https://www.teach.ustc.edu.cn/notice/19630.html", html, SAMPLE_SITE)
    assert rec.title == "教务处通知"
    assert rec.published_at == "2026-09-24"
    assert rec.parse_status == "complete"
    assert "ignore me" not in rec.content_text
    assert "2026年大研计划通知" in rec.content_text

    by_url = {link.url: link for link in links}
    assert "https://www.teach.ustc.edu.cn/category/notice/feed" not in by_url
    assert "https://www.teach.ustc.edu.cn/sitemap.xml" not in by_url
    pdf_link = by_url["https://www.teach.ustc.edu.cn/wp-content/uploads/2026/09/guide.pdf"]
    docx_link = by_url["https://www.teach.ustc.edu.cn/_upload/article/files/test.docx"]
    dl_link = by_url["https://www.teach.ustc.edu.cn/download/all"]
    col_link = by_url["https://www.teach.ustc.edu.cn/column/182"]
    about_link = by_url["https://www.teach.ustc.edu.cn/about"]

    assert pdf_link.is_file_hint and pdf_link.priority > dl_link.priority > about_link.priority
    assert col_link.priority > about_link.priority
    assert docx_link.is_file_hint

    js_shell = b'<html><head><title>Global</title></head><body><div id="app"></div><script src="/app.js"></script></body></html>'
    js_rec, _ = parse_html("https://vista.ustc.edu.cn/", js_shell, SAMPLE_SITE)
    assert js_rec.parse_status == "js_only"


def test_parse_pdf_text_and_scan_detection() -> None:
    # Text PDF
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "USTC Undergraduate Research Program Guide 2026")
    pdf_bytes = doc.tobytes()
    doc.close()

    rec = parse_binary_document(
        url="https://www.teach.ustc.edu.cn/uploads/guide.pdf",
        data=pdf_bytes,
        doc_type="pdf",
        site_cfg=SAMPLE_SITE,
        parent_page_url="https://www.teach.ustc.edu.cn/notice/1.html",
        link_text="大研计划指南",
    )
    assert rec.parse_status == "complete"
    assert "Undergraduate Research Program" in rec.content_text
    assert rec.parent_page_url == "https://www.teach.ustc.edu.cn/notice/1.html"

    # Blank / image-only PDF -> unreadable_scan
    scan_doc = fitz.open()
    scan_doc.new_page()
    scan_bytes = scan_doc.tobytes()
    scan_doc.close()

    scan_rec = parse_binary_document(
        url="https://www.teach.ustc.edu.cn/uploads/scan.pdf",
        data=scan_bytes,
        doc_type="pdf",
        site_cfg=SAMPLE_SITE,
        link_text="红头文件扫描件",
    )
    assert scan_rec.parse_status == "unreadable_scan"
    assert "扫描件" in (scan_rec.parse_note or "")


def test_parse_office_formats_and_legacy_metadata() -> None:
    # DOCX
    d = DocxDocument()
    d.add_paragraph("中国科大创新学分认定表")
    buf = io.BytesIO()
    d.save(buf)
    docx_rec = parse_binary_document(
        "https://cs.ustc.edu.cn/files/credit.docx",
        buf.getvalue(),
        "docx",
        SAMPLE_SITE,
        link_text="创新学分认定表",
    )
    assert docx_rec.parse_status == "complete"
    assert "创新学分认定表" in docx_rec.content_text

    # XLSX
    wb = Workbook()
    ws = wb.active
    ws.title = "竞赛目录"
    ws.append(["竞赛名称", "认定等级"])
    ws.append(["USTCPC 程序设计竞赛", "校级"])
    xbuf = io.BytesIO()
    wb.save(xbuf)
    xlsx_rec = parse_binary_document(
        "https://www.teach.ustc.edu.cn/?attachment_id=18790",
        xbuf.getvalue(),
        detect_doc_type("https://www.teach.ustc.edu.cn/?attachment_id=18790", content_disposition='attachment; filename="list.xlsx"'),
        SAMPLE_SITE,
        link_text="学科竞赛认定表",
    )
    assert xlsx_rec.doc_type == "xlsx"
    assert xlsx_rec.parse_status == "complete"
    assert "USTCPC" in xlsx_rec.content_text

    # PPTX
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "计算机学院科研宣讲"
    pbuf = io.BytesIO()
    prs.save(pbuf)
    pptx_rec = parse_binary_document("https://cs.ustc.edu.cn/talk.pptx", pbuf.getvalue(), "pptx", SAMPLE_SITE)
    assert pptx_rec.parse_status == "complete"
    assert "科研宣讲" in pptx_rec.content_text

    # Legacy .doc corrupt binary -> safe fallback to metadata_only
    doc_rec = parse_binary_document("https://cs.ustc.edu.cn/old.doc", b"\x00\x01\x02\xff\xfe\x00", "doc", SAMPLE_SITE, link_text="旧版表格")
    assert doc_rec.parse_status == "metadata_only"

    # Legacy .xls saved as HTML table -> extracted cleanly; corrupt bytes -> failed
    xls_html_rec = parse_binary_document(
        "https://cs.ustc.edu.cn/table.xls",
        "<html><body><table><tr><td>中科大竞赛</td><td>一等奖</td></tr></table></body></html>".encode("utf-8"),
        "xls",
        SAMPLE_SITE,
        link_text="获奖名单",
    )
    assert xls_html_rec.parse_status == "complete"
    assert "中科大竞赛" in xls_html_rec.content_text

    xls_rec = parse_binary_document("https://cs.ustc.edu.cn/old.xls", b"not-xls", "xls", SAMPLE_SITE, link_text="旧版表格XLS")
    assert xls_rec.parse_status in {"failed", "metadata_only"}


def test_bm25_candidate_ranking_and_sqlite_export(tmp_path: Path) -> None:
    inverted = {
        "竞赛": {
            "p:rk_strong": json.dumps({"tf": 3, "ttf": 1, "dl": 100, "s": 4.2}),
            "p:rk_weak": json.dumps({"tf": 1, "ttf": 0, "dl": 300, "s": 1.1}),
        },
        "认定": {
            "p:rk_strong": json.dumps({"tf": 2, "ttf": 1, "dl": 100, "s": 3.5}),
        },
    }
    ranked = score_candidates(["竞赛", "认定"], inverted)
    assert [r["row_key"] for r in ranked] == ["rk_strong", "rk_weak"]
    assert ranked[0]["score"] > ranked[1]["score"]

    jsonl_path = tmp_path / "corpus.jsonl"
    records = [
        {
            "doc_id": "1111111111111111",
            "row_key": "ab_teach_1111111111111111",
            "url": "https://www.teach.ustc.edu.cn/notice/1.html",
            "canonical_url": "https://www.teach.ustc.edu.cn/notice/1.html",
            "parent_page_url": None,
            "site_id": "teach",
            "site_name": "中科大教务处",
            "dept_type": "admin",
            "section": "规章制度",
            "doc_type": "html",
            "title": "本科生学科竞赛管理办法",
            "published_at": "2026-09-25",
            "collected_at": "2026-11-24T08:00:00Z",
            "content_text": "包含学科竞赛认定表和申报流程说明。",
            "summary": "包含学科竞赛认定表和申报流程说明。",
            "file_size": 1024,
            "parse_status": "complete",
            "opportunity_relevant": True,
        },
        {
            "doc_id": "2222222222222222",
            "row_key": "cd_finance_2222222222222222",
            "url": "https://finance.ustc.edu.cn/1.html",
            "canonical_url": "https://finance.ustc.edu.cn/1.html",
            "parent_page_url": None,
            "site_id": "finance",
            "site_name": "中科大财务处",
            "dept_type": "admin",
            "section": "通知公告",
            "doc_type": "html",
            "title": "年度报销截止通知",
            "published_at": "2026-11-01",
            "collected_at": "2026-11-24T08:00:00Z",
            "content_text": "校内财务报销与竞赛无关的杂项。",
            "summary": "校内财务报销",
            "file_size": 512,
            "parse_status": "complete",
            "opportunity_relevant": False,
        },
    ]
    jsonl_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")

    db_path = tmp_path / "curated.sqlite"
    summary_path = tmp_path / "summary.json"
    res = export_sqlite_artifacts(jsonl_path, db_path, summary_path)
    assert res["total_docs"] == 1

    hits = search_sqlite_fts(db_path, "学科竞赛认定")
    assert len(hits) == 1
    assert hits[0]["title"] == "本科生学科竞赛管理办法"
