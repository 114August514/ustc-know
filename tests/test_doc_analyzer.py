from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from ustc_search import api as api_module
from ustc_search.doc_analyzer import analyze_document, ask_document
from ustc_search.export_sqlite import export_sqlite_artifacts
from ustc_search.schema import make_row_key
from ustc_search.search_engine import HybridSearchEngine
from ustc_search.tokenizer import tokenize_text


def _make_sample_notice() -> dict:
    body = (
        "关于开展2026年大学生研究计划项目申报的通知\r\n"
        "面向对象：全校全日制本科生（二、三年级学生优先），需具备良好学业成绩与科研兴趣。\r\n"
        "资助标准：每个重点项目资助经费额度不超过 5000 元，结题考核优秀者优先推荐参评优秀论文。\r\n"
        "请各院系于2026年10月28日17:00前提交汇总表，申请人需通过教务系统在线报送申请材料并由导师签字审批。\r\n"
        "注意事项：逾期未提交材料者视为自动放弃，本次申报不得与其他校级立项重复资助。\r\n"
        "联系人：张老师  电话：0551-63601234  邮箱：urp@ustc.edu.cn"
    )
    return {
        "doc_id": "aaaa1111bbbb2222",
        "row_key": make_row_key("teach", "aaaa1111bbbb2222"),
        "site_id": "teach",
        "site_name": "教务处",
        "dept_type": "admin",
        "section": "通知公告",
        "doc_type": "html",
        "doc_kind": "notice",
        "url": "https://www.teach.ustc.edu.cn/notice/2026urp.html",
        "canonical_url": "https://www.teach.ustc.edu.cn/notice/2026urp.html",
        "parent_page_url": None,
        "title": "关于开展2026年大学生研究计划项目申报的通知",
        "published_at": "2026-10-10",
        "collected_at": "2026-11-20T09:00:00Z",
        "file_size": len(body.encode("utf-8")),
        "parse_status": "complete",
        "parse_note": None,
        "has_local_file": False,
        "opportunity_relevant": True,
        "access_note": "public",
        "keywords": ["大学生研究计划", "申报"],
        "tokens": tokenize_text(body),
        "newer_version": {
            "doc_id": "ffff9999eeee8888",
            "row_key": make_row_key("teach", "ffff9999eeee8888"),
            "title": "关于开展2027年大学生研究计划项目申报的通知",
            "site_id": "teach",
            "site_name": "教务处",
            "doc_type": "html",
            "doc_kind": "notice",
            "published_at": "2027-10-08",
            "doc_year": 2027,
            "similarity": 0.91,
            "is_newer": True,
        },
        "child_attachments": [
            {
                "doc_id": "cccc3333dddd4444",
                "row_key": make_row_key("teach", "cccc3333dddd4444"),
                "title": "附件1：大学生研究计划申请表.docx",
                "url": "https://www.teach.ustc.edu.cn/notice/urp-form.docx",
                "doc_type": "docx",
                "doc_kind": "form",
                "published_at": "2026-10-10",
                "has_local_file": True,
            }
        ],
        "sibling_attachments": [],
        "content_text": body,
    }


def _make_scan_pdf() -> dict:
    return {
        "doc_id": "5555666677778888",
        "row_key": make_row_key("grad", "5555666677778888"),
        "site_id": "grad",
        "site_name": "研究生院",
        "dept_type": "admin",
        "section": "培养工作",
        "doc_type": "pdf",
        "doc_kind": "curriculum",
        "url": "https://gradschool.ustc.edu.cn/scan.pdf",
        "canonical_url": "https://gradschool.ustc.edu.cn/scan.pdf",
        "parent_page_url": None,
        "title": "2025级硕士研究生培养方案（扫描版）.pdf",
        "published_at": "2025-09-01",
        "collected_at": "2026-11-20T09:00:00Z",
        "file_size": 1024,
        "parse_status": "unreadable_scan",
        "parse_note": "PDF text layer empty",
        "has_local_file": True,
        "opportunity_relevant": True,
        "access_note": "public",
        "keywords": ["培养方案"],
        "tokens": [],
        "newer_version": None,
        "child_attachments": [],
        "sibling_attachments": [],
        "content_text": "",
    }


def test_analyze_document_extracts_verified_clauses_deadlines_contacts_forms():
    doc = _make_sample_notice()
    body = doc["content_text"].replace("\r\n", "\n")
    res = analyze_document(doc)

    assert res["doc_id"] == doc["doc_id"]
    assert res["doc_kind"] == "notice"
    assert res["status_note"] is None
    assert res["newer_version"]["doc_id"] == "ffff9999eeee8888"
    assert "教务处" in res["overview"]
    assert 3 <= len(res["key_clauses"]) <= 5

    for clause in res["key_clauses"]:
        assert body[clause["char_start"] : clause["char_end"]] == clause["quote"]
        assert body[: clause["char_start"]].count("\n") == clause["paragraph_index"]

    assert len(res["deadlines"]) >= 1
    dl = res["deadlines"][0]
    assert "2026年10月28日" in dl["text"]
    assert body[dl["char_start"] : dl["char_end"]] == dl["quote"]

    contact_texts = {c["text"]: c["kind"] for c in res["contacts"]}
    assert contact_texts["urp@ustc.edu.cn"] == "email"
    assert contact_texts["0551-63601234"] == "phone"

    assert len(res["forms"]) == 1
    assert res["forms"][0]["doc_id"] == "cccc3333dddd4444"
    assert len(res["suggested_questions"]) == 3


def test_analyze_document_degrades_honestly_for_scan_pdf():
    scan = _make_scan_pdf()
    res = analyze_document(scan)

    assert res["key_clauses"] == []
    assert res["deadlines"] == []
    assert res["contacts"] == []
    assert res["status_note"] and "扫描" in res["status_note"]
    assert "扫描" in res["overview"]
    assert len(res["suggested_questions"]) == 3
    assert any("学分" in q or "课程" in q for q in res["suggested_questions"])


def test_ask_document_strictly_scoped_and_exact_offsets(monkeypatch):
    doc = _make_sample_notice()
    body = doc["content_text"].replace("\r\n", "\n")

    ans = ask_document(doc, "报名截止时间和提交方式是什么？", mode="extractive")
    assert ans["doc_id"] == doc["doc_id"]
    assert ans["mode_used"] == "extractive"
    assert len(ans["citations"]) >= 1
    for cit in ans["citations"]:
        assert cit["doc_id"] == doc["doc_id"]
        assert body[cit["char_start"] : cit["char_end"]] == cit["quote"]
    assert any("2026年10月28日" in c["quote"] for c in ans["citations"])

    miss = ask_document(doc, "量子计算量子密钥分发量子比特", mode="extractive")
    assert miss["citations"] == []
    assert miss["low_relevance_warning"] is not None

    monkeypatch.delenv("USTC_LLM_API_KEY", raising=False)
    llm_fb = ask_document(doc, "资助额度标准是多少？", mode="llm")
    assert llm_fb["mode_requested"] == "llm"
    assert llm_fb["mode_used"] == "extractive_fallback"
    assert llm_fb["fallback_reason"] and "USTC_LLM_API_KEY" in llm_fb["fallback_reason"]

    scan_ans = ask_document(_make_scan_pdf(), "总学分要求是什么？", mode="extractive")
    assert scan_ans["citations"] == []
    assert scan_ans["status_note"] and "扫描" in scan_ans["status_note"]


def test_api_doc_analyze_and_ask_endpoints(tmp_path: Path, monkeypatch):
    files_root = tmp_path / "files"
    files_root.mkdir(parents=True)
    notice = _make_sample_notice()
    scan = _make_scan_pdf()
    other_body = "计算机学院国家奖学金特别名额为 8000 元，仅面向博士生。"
    other_doc = {
        "doc_id": "9999000011112222",
        "row_key": make_row_key("cs", "9999000011112222"),
        "site_id": "cs",
        "site_name": "计算机科学与技术学院",
        "dept_type": "college",
        "section": "通知公告",
        "doc_type": "html",
        "doc_kind": "notice",
        "url": "https://cs.ustc.edu.cn/scholarship.html",
        "canonical_url": "https://cs.ustc.edu.cn/scholarship.html",
        "parent_page_url": None,
        "title": "国家奖学金特别名额通知",
        "published_at": "2026-10-01",
        "collected_at": "2026-11-20T09:00:00Z",
        "file_size": len(other_body.encode("utf-8")),
        "parse_status": "complete",
        "parse_note": None,
        "opportunity_relevant": True,
        "access_note": "public",
        "keywords": ["国家奖学金"],
        "tokens": tokenize_text(other_body),
        "content_text": other_body,
    }
    corpus_jsonl = tmp_path / "corpus.jsonl"
    corpus_jsonl.write_text(
        "\n".join(json.dumps(d, ensure_ascii=False) for d in [notice, scan, other_doc]) + "\n",
        encoding="utf-8",
    )
    curated_db = tmp_path / "curated.sqlite"
    full_db = tmp_path / "full.sqlite"
    export_sqlite_artifacts(
        corpus_jsonl, curated_db, tmp_path / "summary.json", full_sqlite_out=full_db, files_root=files_root
    )

    engine = HybridSearchEngine(
        hbase_rest_url="http://127.0.0.1:19999",
        sqlite_path=full_db,
        files_root=files_root,
    )
    engine._hbase_online = False
    engine._last_hbase_check = 1e12
    monkeypatch.setattr(api_module, "get_engine", lambda: engine)

    client = TestClient(api_module.app)

    r_analyze = client.get(f"/api/doc/{notice['doc_id']}/analyze?backend=sqlite")
    assert r_analyze.status_code == 200
    data = r_analyze.json()
    assert data["backend"] == "sqlite"
    assert data["doc_id"] == notice["doc_id"]
    assert len(data["key_clauses"]) >= 3

    r_ask = client.post(
        f"/api/doc/{notice['doc_id']}/ask",
        json={"question": "国家奖学金名额有多少", "mode": "extractive", "backend": "sqlite"},
    )
    assert r_ask.status_code == 200
    ask_data = r_ask.json()
    assert ask_data["doc_id"] == notice["doc_id"]
    # Must never leak content from other_doc
    assert all(c["doc_id"] == notice["doc_id"] for c in ask_data["citations"])
    assert "8000" not in ask_data["answer_markdown"]

    assert client.get("/api/doc/nonexistent-key/analyze?backend=sqlite").status_code == 404
    assert (
        client.post(
            "/api/doc/nonexistent-key/ask",
            json={"question": "截止日期", "mode": "extractive", "backend": "sqlite"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/doc/{notice['doc_id']}/ask",
            json={"question": "   ", "mode": "extractive", "backend": "sqlite"},
        ).status_code
        == 422
    )
