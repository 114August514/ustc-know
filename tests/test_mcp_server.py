"""Tests for the zero-dependency JSON-RPC 2.0 stdio MCP server (`ustc-reach mcp`)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pymupdf as fitz

from ustc_search import mcp_server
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
    pdf_doc.new_page().insert_text((72, 72), "USTC Research Application Form 2026")
    (files_root / "teach" / f"{did_form}.pdf").write_bytes(pdf_doc.tobytes())
    pdf_doc.close()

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
    export_sqlite_artifacts(jsonl_path, curated_db, tmp_path / "summary.json", full_sqlite_out=full_db, files_root=files_root)

    eng = HybridSearchEngine(
        hbase_rest_url="http://127.0.0.1:59999",
        sqlite_path=full_db,
        files_root=files_root,
        health_ttl_sec=60.0,
    )
    return eng, rec_form, rec_notice


def test_mcp_stdio_lifecycle_and_all_tools(tmp_path: Path) -> None:
    eng, rec_form, rec_notice = _build_fixture_engine(tmp_path)

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "ustc_search", "arguments": {"query": "大研计划", "doc_kind": "form", "limit": 3}},
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "ustc_read", "arguments": {"target": rec_notice["doc_id"], "max_chars": 20}},
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "ustc_read", "arguments": {"target": "https://example.com/blocked"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "ustc_answer", "arguments": {"query": "大研计划 截止", "top_k": 4}},
        },
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "ustc_sources", "arguments": {"site_id": "teach"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "ustc_doctor", "arguments": {"check_network": False}},
        },
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "unknown_tool", "arguments": {}},
        },
        {"jsonrpc": "2.0", "id": 11, "method": "unknown/method"},
    ]

    in_buf = io.StringIO("\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n")
    out_buf = io.StringIO()
    exit_code = mcp_server.serve_stdio(engine=eng, inp=in_buf, out=out_buf)
    assert exit_code == 0

    lines = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    # Notification emits no reply -> 11 responses for 12 messages
    assert len(lines) == 11
    by_id = {r["id"]: r for r in lines}

    assert by_id[1]["result"]["serverInfo"]["name"] == "ustc-reach"
    assert by_id[2]["result"] == {}

    tool_names = [t["name"] for t in by_id[3]["result"]["tools"]]
    assert tool_names == ["ustc_search", "ustc_read", "ustc_answer", "ustc_sources", "ustc_doctor"]

    search_payload = json.loads(by_id[4]["result"]["content"][0]["text"])
    assert by_id[4]["result"]["isError"] is False
    assert search_payload["items"][0]["doc_id"] == rec_form["doc_id"]

    read_payload = json.loads(by_id[5]["result"]["content"][0]["text"])
    assert read_payload["items"][0]["truncated"] is True
    assert len(read_payload["items"][0]["content_text"]) == 20

    assert by_id[6]["result"]["isError"] is True
    blocked_payload = json.loads(by_id[6]["result"]["content"][0]["text"])
    assert blocked_payload["error"]["code"] == "UNSUPPORTED_HOST"

    ans_payload = json.loads(by_id[7]["result"]["content"][0]["text"])
    assert ans_payload["items"][0]["citations"]

    src_payload = json.loads(by_id[8]["result"]["content"][0]["text"])
    assert src_payload["items"][0]["total_docs"] == 2

    doc_payload = json.loads(by_id[9]["result"]["content"][0]["text"])
    assert doc_payload["items"][0]["backend_status"]["active_backend"] == "sqlite"

    assert by_id[10]["result"]["isError"] is True
    assert by_id[11]["error"]["code"] == -32601
