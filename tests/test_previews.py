"""Tests for pre-rendered Office-to-PDF lookup and FastAPI preview route."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from ustc_search import api as api_module
from ustc_search.export_sqlite import export_sqlite_artifacts
from ustc_search.previews import resolve_preview_pdf
from ustc_search.schema import make_doc_id, make_row_key
from ustc_search.search_engine import HybridSearchEngine


def test_resolve_preview_pdf_rejects_traversal_and_finds_cached(tmp_path: Path) -> None:
    files_root = tmp_path / "files"
    previews_root = tmp_path / "previews"
    valid_id = "0123456789abcdef"
    cached = previews_root / "teach" / f"{valid_id}.pdf"
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(b"%PDF-1.4 cached")

    assert resolve_preview_pdf("teach", valid_id, files_root=files_root) == cached
    assert resolve_preview_pdf("../etc", valid_id, files_root=files_root) is None
    assert resolve_preview_pdf("teach", "bad_id", files_root=files_root) is None


def test_api_serves_cached_office_preview_and_rejects_zip(tmp_path: Path, monkeypatch) -> None:
    files_root = tmp_path / "files"
    previews_root = tmp_path / "previews"
    curated_db = tmp_path / "curated.sqlite"
    full_db = tmp_path / "full.sqlite"
    summary_json = tmp_path / "summary.json"

    docx_url = "https://www.teach.ustc.edu.cn/form.docx"
    docx_id = make_doc_id(docx_url)
    docx_doc = {
        "doc_id": docx_id,
        "row_key": make_row_key("teach", docx_id),
        "url": docx_url,
        "canonical_url": docx_url,
        "parent_page_url": None,
        "site_id": "teach",
        "site_name": "教务处",
        "dept_type": "admin",
        "section": "表格下载",
        "doc_type": "docx",
        "title": "学生个性化学习申请表（因拟转专业申请缓修）",
        "published_at": "2026-12-01",
        "collected_at": "2026-12-01T00:00:00Z",
        "file_size": 2048,
        "parse_status": "complete",
        "parse_note": None,
        "opportunity_relevant": True,
        "access_note": "public",
        "keywords": ["转专业", "申请表"],
        "summary": "转专业申请表",
        "content_text": "学生姓名 | 学号\n张三 | PB23000001\n",
    }

    zip_url = "https://www.teach.ustc.edu.cn/bundle.zip"
    zip_id = make_doc_id(zip_url)
    zip_doc = {
        "doc_id": zip_id,
        "row_key": make_row_key("teach", zip_id),
        "url": zip_url,
        "canonical_url": zip_url,
        "parent_page_url": None,
        "site_id": "teach",
        "site_name": "教务处",
        "dept_type": "admin",
        "section": "表格下载",
        "doc_type": "zip",
        "title": "转专业附件打包",
        "published_at": "2026-12-01",
        "collected_at": "2026-12-01T00:00:00Z",
        "file_size": 4096,
        "parse_status": "metadata_only",
        "parse_note": None,
        "opportunity_relevant": True,
        "access_note": "public",
        "keywords": ["转专业", "附件"],
        "summary": "打包附件",
        "content_text": "压缩包仅保留名称。",
    }

    src_docx = files_root / "teach" / f"{docx_id}.docx"
    src_docx.parent.mkdir(parents=True, exist_ok=True)
    src_docx.write_bytes(b"PK-FAKE-DOCX-BYTES")

    cached_pdf = previews_root / "teach" / f"{docx_id}.pdf"
    cached_pdf.parent.mkdir(parents=True, exist_ok=True)
    cached_pdf.write_bytes(b"%PDF-1.4 pre-rendered preview")

    src_zip = files_root / "teach" / f"{zip_id}.zip"
    src_zip.write_bytes(b"PK-ZIP")

    corpus_jsonl = tmp_path / "corpus.jsonl"
    corpus_jsonl.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in (docx_doc, zip_doc)) + "\n",
        encoding="utf-8",
    )
    export_sqlite_artifacts(
        corpus_jsonl,
        curated_db,
        summary_json,
        full_sqlite_out=full_db,
        files_root=files_root,
    )

    engine = HybridSearchEngine(
        hbase_rest_url="http://127.0.0.1:59999",
        sqlite_path=full_db,
        files_root=files_root,
        health_ttl_sec=60.0,
    )
    api_module.get_engine.cache_clear()
    monkeypatch.setattr(api_module, "get_engine", lambda: engine)
    client = TestClient(api_module.app)

    meta = client.get(f"/api/doc/{docx_id}").json()
    assert meta["preview_mode"] == "pdf"
    assert meta["file_preview_url"] == f"/api/files/{docx_id}?preview=pdf"

    prev_resp = client.get(meta["file_preview_url"])
    assert prev_resp.status_code == 200
    assert prev_resp.headers["content-type"].startswith("application/pdf")
    assert prev_resp.content.startswith(b"%PDF-1.4")

    dl_resp = client.get(meta["file_download_url"])
    assert dl_resp.status_code == 200
    assert dl_resp.headers["content-disposition"].startswith("attachment;")
    assert dl_resp.content == b"PK-FAKE-DOCX-BYTES"

    zip_meta = client.get(f"/api/doc/{zip_id}").json()
    assert zip_meta["preview_mode"] is None
    assert client.get(f"/api/files/{zip_id}?preview=pdf").status_code == 404
