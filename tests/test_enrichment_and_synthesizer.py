"""Tests for document enrichment, Kotaemon-aligned synthesizer, SQLite/Hybrid fallback, and FastAPI endpoints."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from ustc_search import api as api_mod
from ustc_search.enrichment import (
    build_parent_attachment_graph,
    build_term_weights_from_docs,
    classify_doc_kind,
    compute_related_and_newer_docs,
    extract_doc_year,
    resolve_local_file,
)
from ustc_search.export_sqlite import export_sqlite_artifacts
from ustc_search.schema import make_doc_id, make_row_key
from ustc_search.search_engine import HybridSearchEngine, SQLiteSearchEngine
from ustc_search.synthesizer import synthesize_answer


def _make_rec(
    *,
    site_id: str,
    site_name: str,
    url: str,
    title: str,
    doc_type: str = "html",
    published_at: str | None = "2026-10-01",
    parent_page_url: str | None = None,
    content_text: str = "",
    parse_status: str = "complete",
    opportunity_relevant: bool = True,
    file_size: int = 1024,
) -> dict:
    did = make_doc_id(url)
    return {
        "doc_id": did,
        "row_key": make_row_key(site_id, did),
        "url": url,
        "canonical_url": url,
        "parent_page_url": parent_page_url,
        "site_id": site_id,
        "site_name": site_name,
        "dept_type": "admin" if site_id in ("teach", "finance") else "college",
        "section": "通知公告",
        "doc_type": doc_type,
        "title": title,
        "published_at": published_at,
        "collected_at": "2026-11-24T09:00:00Z",
        "content_text": content_text,
        "summary": content_text[:100],
        "file_size": file_size,
        "parse_status": parse_status,
        "parse_note": "扫描件无可提取文本" if parse_status == "unreadable_scan" else None,
        "opportunity_relevant": opportunity_relevant,
    }


def test_classification_year_and_safe_local_file(tmp_path: Path) -> None:
    assert classify_doc_kind("附件1：大研计划申请表.docx", "https://teach.ustc.edu.cn/a.docx", "docx") == "form"
    assert classify_doc_kind("中国科大本科生学籍管理办法", "https://teach.ustc.edu.cn/p.html", "html") == "policy"
    assert classify_doc_kind("2026级软件工程培养方案", "https://sse.ustc.edu.cn/c.html", "html") == "curriculum"
    assert classify_doc_kind("超算中心用户入门指南.pdf", "https://scc.ustc.edu.cn/g.pdf", "pdf") == "guide"
    assert classify_doc_kind("关于开展2026年大研计划报名的通知", "https://teach.ustc.edu.cn/n.html", "html") == "notice"
    # Download directory pages stay guides rather than fillable forms
    assert classify_doc_kind("文档下载", "https://www.teach.ustc.edu.cn/download/all", "html") == "guide"

    assert extract_doc_year("2025-11-12", "旧通知", "https://cs.ustc.edu.cn/a.htm") == 2025
    assert extract_doc_year(None, "2026年度大研计划申报", "https://teach.ustc.edu.cn/a.html") == 2026
    assert extract_doc_year(None, "指南", "https://saids.ustc.edu.cn/2024/0310/c1/page.htm") == 2024
    assert extract_doc_year(None, "通用页面", "https://cs.ustc.edu.cn/main.htm") is None

    did = "0123456789abcdef"
    good_dir = tmp_path / "teach"
    good_dir.mkdir(parents=True)
    pdf_file = good_dir / f"{did}.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\ntest\n")

    assert resolve_local_file("teach", did, "pdf", files_root=tmp_path) == pdf_file
    assert resolve_local_file("teach", did, "html", files_root=tmp_path) is None
    assert resolve_local_file("../etc", did, "pdf", files_root=tmp_path) is None
    assert resolve_local_file("teach", "not_hex_id", "pdf", files_root=tmp_path) is None


def test_parent_bundle_related_newer_and_synthesizer(tmp_path: Path, monkeypatch) -> None:
    parent_url = "https://www.teach.ustc.edu.cn/notice/2026.html"
    parent_old_url = "https://www.teach.ustc.edu.cn/notice/2022.html"

    notice_new = _make_rec(
        site_id="teach",
        site_name="中科大教务处",
        url=parent_url,
        title="关于2026年本科生大研计划申请的通知",
        published_at="2026-09-20",
        content_text=(
            "中国科学技术大学2026年大学生研究计划即日起开始报名。\n"
            "申请条件：大二、大三本科生可联系校内导师申报，每人限报一项。\n"
            "请于2026年10月15日17:00前提交附件申请表，教务处联系邮箱 research@ustc.edu.cn 或致电 0551-63601234。"
        ),
    )
    notice_old = _make_rec(
        site_id="teach",
        site_name="中科大教务处",
        url=parent_old_url,
        title="关于2022年本科生大研计划申请的通知",
        published_at="2022-09-18",
        content_text=(
            "中国科学技术大学2022年大学生研究计划启动报名，本科生可联系导师申报，截止2022年10月10日前提交申请表。"
        ),
    )
    form_doc = _make_rec(
        site_id="teach",
        site_name="中科大教务处",
        url="https://www.teach.ustc.edu.cn/files/ustc_urp_form.docx",
        parent_page_url="http://www.teach.ustc.edu.cn/notice/2026.html",
        title="附件1：中国科大2026年大研计划申请表.docx",
        doc_type="docx",
        published_at="2026-09-20",
        content_text="大学生研究计划申请表 导师意见 学院审核",
    )
    scan_guide = _make_rec(
        site_id="teach",
        site_name="中科大教务处",
        url="https://www.teach.ustc.edu.cn/files/scan_rules.pdf",
        parent_page_url=parent_url,
        title="附件2：大研计划经费报销红头文件扫描件.pdf",
        doc_type="pdf",
        published_at="2026-09-20",
        content_text="",
        parse_status="unreadable_scan",
    )

    # Create cached local PDF bytes for form_doc & scan_guide
    teach_files = tmp_path / "files" / "teach"
    teach_files.mkdir(parents=True)
    (teach_files / f"{form_doc['doc_id']}.docx").write_bytes(b"PK\x03\x04fake-docx")
    (teach_files / f"{scan_guide['doc_id']}.pdf").write_bytes(b"%PDF-1.4\n%fake-scan\n")

    docs = [notice_old, notice_new, form_doc, scan_guide]
    for d in docs:
        d["doc_kind"] = classify_doc_kind(d["title"], d["url"], d["doc_type"], d["content_text"])
        d["doc_year"] = extract_doc_year(d["published_at"], d["title"], d["url"])

    bundle = build_parent_attachment_graph(docs, files_root=tmp_path / "files")
    assert len(bundle[notice_new["doc_id"]]["child_attachments"]) == 2
    assert bundle[form_doc["doc_id"]]["parent_doc"]["doc_id"] == notice_new["doc_id"]
    assert len(bundle[form_doc["doc_id"]]["sibling_attachments"]) == 1
    assert bundle[form_doc["doc_id"]]["has_local_file"] is True

    weights = build_term_weights_from_docs(docs)
    rel = compute_related_and_newer_docs(docs, weights)
    old_rel = rel[notice_old["doc_id"]]
    assert old_rel["newer_version"] is not None
    assert old_rel["newer_version"]["doc_id"] == notice_new["doc_id"]
    assert old_rel["newer_version"]["is_newer"] is True

    # Attach enrichments to test synthesizer end-to-end
    notice_old_full = {**notice_old, **bundle[notice_old["doc_id"]], **old_rel}
    notice_new_full = {**notice_new, **bundle[notice_new["doc_id"]], **rel[notice_new["doc_id"]]}
    scan_full = {**scan_guide, **bundle[scan_guide["doc_id"]]}

    monkeypatch.delenv("USTC_LLM_API_KEY", raising=False)
    res = synthesize_answer("大研计划 申请 截止", [notice_old_full, notice_new_full, scan_full], mode="llm")
    assert res["mode_used"] == "extractive_fallback"
    assert "USTC_LLM_API_KEY" in (res["fallback_reason"] or "")
    assert len(res["citations"]) >= 1
    assert "[1]" in res["answer_markdown"]
    assert res["highlights"]["deadlines"]
    assert any(c["text"] == "research@ustc.edu.cn" for c in res["highlights"]["contacts"])
    assert any(f["doc_id"] == form_doc["doc_id"] for f in res["related_forms"])
    assert res["newer_version_alerts"]
    assert "unreadable_scan" in (res["low_relevance_warning"] or "")


def test_sqlite_hybrid_fallback_and_fastapi_routes(tmp_path: Path, monkeypatch) -> None:
    files_root = tmp_path / "files"
    scc_dir = files_root / "scc"
    scc_dir.mkdir(parents=True)

    guide_pdf = _make_rec(
        site_id="scc",
        site_name="中国科大超级计算中心",
        url="https://scc.ustc.edu.cn/guide2026.pdf",
        parent_page_url="https://scc.ustc.edu.cn/main.htm",
        title="超算中心用户入门指南2026.pdf",
        doc_type="pdf",
        published_at="2026-03-01",
        content_text="校内师生可申请开通超算账号，提交导师签字的超算账号申请表后两个工作日内审批开通。咨询邮箱 scc@ustc.edu.cn。",
    )
    guide_old = _make_rec(
        site_id="scc",
        site_name="中国科大超级计算中心",
        url="https://scc.ustc.edu.cn/guide2022.pdf",
        parent_page_url="https://scc.ustc.edu.cn/main.htm",
        title="超算中心用户入门指南2022.pdf",
        doc_type="pdf",
        published_at="2022-03-01",
        content_text="2022版超算账号开通与 Slurm 作业提交说明，校内师生提交申请表办理超算账号。",
    )
    finance_noise = _make_rec(
        site_id="finance",
        site_name="中科大财务处",
        url="https://finance.ustc.edu.cn/reimburse.html",
        title="超算费与设备报销管理办法",
        published_at="2026-05-01",
        content_text="超算机时费报销需提供发票与结算清单。",
        opportunity_relevant=False,
    )
    (scc_dir / f"{guide_pdf['doc_id']}.pdf").write_bytes(b"%PDF-1.4\n%USTC SCC 2026\n")

    corpus_jsonl = tmp_path / "corpus.jsonl"
    corpus_jsonl.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in (guide_pdf, guide_old, finance_noise)) + "\n",
        encoding="utf-8",
    )

    curated_db = tmp_path / "curated.sqlite"
    full_db = tmp_path / "full.sqlite"
    summary_json = tmp_path / "summary.json"
    export_res = export_sqlite_artifacts(
        corpus_jsonl,
        curated_db,
        summary_json,
        full_sqlite_out=full_db,
        files_root=files_root,
    )
    assert export_res["total_docs"] == 2
    assert export_res["full_total_docs"] == 3

    sqlite_engine = SQLiteSearchEngine(full_db, files_root=files_root)
    assert sqlite_engine.health() is True
    r_opp = sqlite_engine.search("超算", opportunity_only=True, attachments_only=True)
    assert [h["doc_id"] for h in r_opp["hits"]] == [guide_pdf["doc_id"], guide_old["doc_id"]]

    r_newest = sqlite_engine.search("超算", doc_kind="guide", year=2026)
    assert len(r_newest["hits"]) >= 1
    assert r_newest["hits"][0]["doc_id"] == guide_pdf["doc_id"]

    # Point HybridSearchEngine at an unused local port to prove clean offline fallback to SQLite
    hybrid = HybridSearchEngine(
        hbase_rest_url="http://127.0.0.1:59999",
        sqlite_path=full_db,
        files_root=files_root,
        health_ttl_sec=60.0,
    )
    api_mod.get_engine.cache_clear()
    monkeypatch.setattr(api_mod, "get_engine", lambda: hybrid)

    client = TestClient(api_mod.app)
    h_resp = client.get("/api/health").json()
    assert h_resp["ok"] is True
    assert h_resp["active_backend"] == "sqlite"
    assert h_resp["hbase_online"] is False
    assert h_resp["sqlite_available"] is True

    s_resp = client.get("/api/stats").json()
    assert s_resp["backend"] == "sqlite"
    assert s_resp["doc_count"] == 3

    src_resp = client.get("/api/sources").json()
    assert src_resp["active_backend"] == "sqlite"
    scc_entry = next(x for x in src_resp["sources"] if x["site_id"] == "scc")
    assert scc_entry["total_docs"] == 2
    assert scc_entry["attachment_docs"] == 2

    q_resp = client.get("/api/search", params={"q": "超算 账号", "doc_kind": "guide"}).json()
    assert q_resp["backend"] == "sqlite"
    assert q_resp["hits"][0]["file_preview_url"] == f"/api/files/{guide_pdf['doc_id']}"

    d_resp = client.get(f"/api/doc/{guide_pdf['doc_id']}").json()
    assert d_resp["has_local_file"] is True
    assert "超算账号" in d_resp["content_text"]

    f_inline = client.get(f"/api/files/{guide_pdf['doc_id']}")
    assert f_inline.status_code == 200
    assert f_inline.headers["content-type"].startswith("application/pdf")
    assert f_inline.headers["content-disposition"].startswith("inline;")

    f_dl = client.get(f"/api/files/{guide_pdf['doc_id']}?download=1")
    assert f_dl.status_code == 200
    assert f_dl.headers["content-disposition"].startswith("attachment;")

    syn_resp = client.post(
        "/api/synthesize",
        json={"query": "超算账号 申请", "mode": "extractive", "opportunity_only": True, "top_k": 4},
    )
    assert syn_resp.status_code == 200
    syn_data = syn_resp.json()
    assert syn_data["backend"] == "sqlite"
    assert syn_data["mode_used"] == "extractive"
    assert len(syn_data["citations"]) >= 1
    assert any(c["text"] == "scc@ustc.edu.cn" for c in syn_data["highlights"]["contacts"])
