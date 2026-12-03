"""Tests for the ustc-reach Agent CLI across offline index lookup, live URL parsing, fetch, and synthesis."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pymupdf as fitz

from ustc_search import reach_cli
from ustc_search.export_sqlite import export_sqlite_artifacts
from ustc_search.schema import make_doc_id, make_row_key
from ustc_search.search_engine import HybridSearchEngine


def _build_fixture_engine(tmp_path: Path) -> tuple[HybridSearchEngine, dict, dict]:
    files_root = tmp_path / "files"
    (files_root / "teach").mkdir(parents=True)

    url_form = "https://www.teach.ustc.edu.cn/uploads/2026/urp_form.pdf"
    did_form = make_doc_id(url_form)
    rec_form = {
        "doc_id": did_form,
        "row_key": make_row_key("teach", did_form),
        "url": url_form,
        "canonical_url": url_form,
        "parent_page_url": "https://www.teach.ustc.edu.cn/notice/2026.html",
        "site_id": "teach",
        "site_name": "中科大教务处",
        "dept_type": "admin",
        "section": "文档下载",
        "doc_type": "pdf",
        "title": "2026年大研计划申请表.pdf",
        "published_at": "2026-09-24",
        "collected_at": "2026-11-24T09:00:00Z",
        "content_text": "中国科学技术大学2026年大研计划申请表。请于2026年10月15日前提交导师签字版。",
        "summary": "大研计划申请表",
        "file_size": 128,
        "parse_status": "complete",
        "opportunity_relevant": True,
    }
    pdf_doc = fitz.open()
    page = pdf_doc.new_page()
    page.insert_text((72, 72), "USTC Research Application Form 2026")
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()
    (files_root / "teach" / f"{did_form}.pdf").write_bytes(pdf_bytes)

    url_notice = "https://www.teach.ustc.edu.cn/notice/2026.html"
    did_notice = make_doc_id(url_notice)
    rec_notice = {
        "doc_id": did_notice,
        "row_key": make_row_key("teach", did_notice),
        "url": url_notice,
        "canonical_url": url_notice,
        "parent_page_url": None,
        "site_id": "teach",
        "site_name": "中科大教务处",
        "dept_type": "admin",
        "section": "通知公告",
        "doc_type": "html",
        "title": "关于2026年大研计划报名的通知",
        "published_at": "2026-09-24",
        "collected_at": "2026-11-24T09:00:00Z",
        "content_text": "各位本科生：大研计划开始申报，截止2026年10月15日，咨询邮箱 urp@ustc.edu.cn。",
        "summary": "大研计划通知",
        "file_size": 512,
        "parse_status": "complete",
        "opportunity_relevant": True,
    }

    jsonl_path = tmp_path / "corpus.jsonl"
    jsonl_path.write_text(
        json.dumps(rec_form, ensure_ascii=False) + "\n" + json.dumps(rec_notice, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    curated_db = tmp_path / "curated.sqlite"
    full_db = tmp_path / "full.sqlite"
    summary_json = tmp_path / "summary.json"
    export_sqlite_artifacts(jsonl_path, curated_db, summary_json, full_sqlite_out=full_db, files_root=files_root)

    eng = HybridSearchEngine(
        hbase_rest_url="http://127.0.0.1:59999",
        sqlite_path=full_db,
        files_root=files_root,
        health_ttl_sec=60.0,
    )
    return eng, rec_form, rec_notice


def test_cli_search_read_fetch_answer_doctor(tmp_path: Path, capsys) -> None:
    eng, rec_form, rec_notice = _build_fixture_engine(tmp_path)

    # 1. search (compact JSON default)
    code = reach_cli.main(["search", "大研计划", "--kind", "form"], engine=eng)
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["backend"] == "sqlite"
    assert out["items"][0]["doc_id"] == rec_form["doc_id"]

    # 2. read indexed by doc_id
    code = reach_cli.main(["read", rec_notice["doc_id"], "--max-chars", "25"], engine=eng)
    assert code == 0
    read_out = json.loads(capsys.readouterr().out)
    assert read_out["items"][0]["truncated"] is True
    assert len(read_out["items"][0]["content_text"]) == 25
    assert len(read_out["items"][0]["child_attachments"]) == 1

    # 3. fetch cached local PDF into destination directory and check sha256
    dest_dir = tmp_path / "downloads"
    code = reach_cli.main(["fetch", rec_form["doc_id"], "-o", str(dest_dir)], engine=eng)
    assert code == 0
    fetch_out = json.loads(capsys.readouterr().out)
    saved = Path(fetch_out["items"][0]["saved_path"])
    assert saved.is_file()
    assert fetch_out["items"][0]["from_cache"] is True
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == fetch_out["items"][0]["sha256"]

    # 4. answer & sources & doctor (--text check too)
    code = reach_cli.main(["answer", "大研计划 截止", "--top-k", "4"], engine=eng)
    assert code == 0
    ans_out = json.loads(capsys.readouterr().out)
    assert ans_out["items"][0]["citations"]
    assert "[1]" in ans_out["items"][0]["answer_markdown"]

    code = reach_cli.main(["sources", "--site", "teach"], engine=eng)
    assert code == 0
    src_out = json.loads(capsys.readouterr().out)
    assert src_out["items"][0]["total_docs"] == 2

    code = reach_cli.main(["doctor", "--text"], engine=eng)
    assert code == 0
    assert "当前活跃后端: sqlite" in capsys.readouterr().out


def test_cli_live_url_guards_and_on_demand_read(tmp_path: Path, monkeypatch, capsys) -> None:
    eng, _, _ = _build_fixture_engine(tmp_path)

    # External host blocked cleanly
    code = reach_cli.main(["read", "https://example.com/notice.html"], engine=eng)
    assert code == 1
    err_ext = json.loads(capsys.readouterr().out)
    assert err_ext["ok"] is False and err_ext["error"]["code"] == "UNSUPPORTED_HOST"

    # Auth login host blocked cleanly
    code = reach_cli.main(["read", "https://passport.ustc.edu.cn/login"], engine=eng)
    assert code == 1
    err_auth = json.loads(capsys.readouterr().out)
    assert err_auth["error"]["code"] == "UNSUPPORTED_HOST"

    # Mocked live fetch for an unseen *.ustc.edu.cn PDF URL
    pdf_doc = fitz.open()
    page = pdf_doc.new_page()
    page.insert_text((72, 72), "USTC Live Library Guide 2026")
    live_pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    live_url = "https://lib.ustc.edu.cn/files/unseen_guide.pdf"

    def fake_fetch(url: str, **kwargs):
        req = httpx.Request("GET", url)
        resp = httpx.Response(
            200,
            request=req,
            headers={"content-type": "application/pdf"},
            content=live_pdf_bytes,
        )
        return resp, live_url, None, {
            "id": "lib",
            "name": "中国科大图书馆",
            "dept_type": "support",
            "opportunity_relevant": True,
        }

    monkeypatch.setattr(reach_cli, "_fetch_live_url", fake_fetch)
    code = reach_cli.main(["read", live_url], engine=eng)
    assert code == 0
    live_out = json.loads(capsys.readouterr().out)
    assert live_out["backend"] == "live_http"
    assert live_out["items"][0]["doc_type"] == "pdf"
    assert "Live Library Guide" in live_out["items"][0]["content_text"]
