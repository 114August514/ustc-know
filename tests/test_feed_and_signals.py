"""Regression and API contract tests for /api/feed topic conclusions and search card signals."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from ustc_search import api as api_mod
from ustc_search.export_sqlite import export_sqlite_artifacts
from ustc_search.schema import make_doc_id, make_row_key
from ustc_search.search_engine import HBaseSearchEngine, HybridSearchEngine
from ustc_search.synthesizer import extract_doc_signals
from ustc_search.tokenizer import tokenize_text


def _make_rec(
    *,
    site_id: str,
    site_name: str,
    dept_type: str = "admin",
    url: str,
    title: str,
    doc_type: str = "html",
    published_at: str | None = "2026-11-20",
    content_text: str = "",
    parent_page_url: str | None = None,
    opportunity_relevant: bool = True,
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
        "dept_type": dept_type,
        "section": "通知公告",
        "doc_type": doc_type,
        "title": title,
        "published_at": published_at,
        "collected_at": "2026-11-24T10:00:00Z",
        "content_text": content_text,
        "summary": content_text[:80],
        "file_size": 1024 if doc_type != "html" else 0,
        "parse_status": "complete",
        "parse_note": None,
        "opportunity_relevant": opportunity_relevant,
        "access_note": None,
    }


def test_extract_doc_signals_variants() -> None:
    notice_with_form = {
        "title": "关于2026年转专业申请的通知",
        "url": "https://www.teach.ustc.edu.cn/notice/100.html",
        "doc_type": "html",
        "doc_kind": "notice",
        "content_text": "各位同学请于2026年5月10日17:00前提交申请材料至教务处。",
        "child_attachments": [
            {
                "doc_id": "a" * 16,
                "title": "转专业申请表.docx",
                "url": "https://www.teach.ustc.edu.cn/form.docx",
                "doc_type": "docx",
                "doc_kind": "form",
            }
        ],
    }
    sig = extract_doc_signals(notice_with_form)
    assert sig["has_deadline"] is True
    assert len(sig["deadlines"]) == 1
    assert "2026年5月10日" in sig["deadlines"][0]
    assert sig["has_form"] is True

    direct_form = {
        "title": "奖学金申请表.xlsx",
        "url": "https://stuhome.ustc.edu.cn/form.xlsx",
        "doc_type": "xlsx",
        "doc_kind": "form",
        "content_text": "姓名 学号 院系 成绩排名",
        "child_attachments": [],
    }
    sig_form = extract_doc_signals(direct_form)
    assert sig_form["has_form"] is True
    assert sig_form["has_deadline"] is False
    assert sig_form["deadlines"] == []

    plain_policy = {
        "title": "实验室安全管理条例",
        "url": "https://ustc.edu.cn/safety.html",
        "doc_type": "html",
        "doc_kind": "policy",
        "content_text": "各单位应严格落实实验室日常安全检查责任。",
        "child_attachments": [],
    }
    sig_plain = extract_doc_signals(plain_policy)
    assert sig_plain["has_form"] is False
    assert sig_plain["has_deadline"] is False


def _build_fixture_client(tmp_path: Path, monkeypatch) -> tuple[TestClient, dict[str, dict]]:
    files_root = tmp_path / "files"
    (files_root / "teach").mkdir(parents=True)

    nav_list = _make_rec(
        site_id="teach",
        site_name="中科大教务处",
        url="https://www.teach.ustc.edu.cn/notice/list.htm",
        title="通知公告",
        published_at="2026-11-24",
        content_text="通知公告列表导航首页，点击查看通知与申请截止信息。",
    )
    deadline_notice = _make_rec(
        site_id="teach",
        site_name="中科大教务处",
        url="https://www.teach.ustc.edu.cn/notice/2026_urp.html",
        title="关于申报2026年大研计划的通知",
        published_at="2026-11-22",
        content_text="各位本科生请于2026年12月5日17:00前提交大研计划立项申请表，咨询邮箱 urp@ustc.edu.cn。",
    )
    attached_form = _make_rec(
        site_id="teach",
        site_name="中科大教务处",
        url="https://www.teach.ustc.edu.cn/files/urp_2026.docx",
        parent_page_url=deadline_notice["url"],
        title="大研计划申请表2026.docx",
        doc_type="docx",
        published_at="2026-11-22",
        content_text="大学生研究计划申请表：项目名称、导师意见与提交签名栏。",
    )
    (files_root / "teach" / f"{attached_form['doc_id']}.docx").write_bytes(b"PK\x03\x04mock")

    curriculum_pdf = _make_rec(
        site_id="cs",
        site_name="中科大计算机学院",
        dept_type="college",
        url="https://cs.ustc.edu.cn/curriculum_2026.pdf",
        title="计算机学院2026级本科培养方案.pdf",
        doc_type="pdf",
        published_at="2026-09-01",
        content_text="总学分要求为155学分，包含专业核心课程与毕业论文实践环节。",
    )
    policy_doc = _make_rec(
        site_id="stuhome",
        site_name="学工在线",
        url="https://stuhome.ustc.edu.cn/policy_2026.html",
        title="本科生国家奖学金评选管理办法",
        published_at="2026-10-15",
        content_text="国家奖学金评审按照学业成绩与综合素质评定办法执行。",
    )
    guide_doc = _make_rec(
        site_id="scc",
        site_name="中国科大超级计算中心",
        dept_type="support",
        url="https://scc.ustc.edu.cn/guide_2026.html",
        title="超算账号开通使用指南",
        published_at="2026-08-20",
        content_text="校内科研团队按超算账号使用指南提交申请，审批后即可登录集群。",
    )
    finance_doc = _make_rec(
        site_id="finance",
        site_name="中科大财务处",
        url="https://finance.ustc.edu.cn/reimburse_2025.html",
        title="差旅费报销管理细则",
        published_at="2025-12-01",
        content_text="差旅费报销办法：报销时请附完整电子发票。",
        opportunity_relevant=False,
    )

    docs = [nav_list, deadline_notice, attached_form, curriculum_pdf, policy_doc, guide_doc, finance_doc]
    corpus_jsonl = tmp_path / "corpus.jsonl"
    corpus_jsonl.write_text("\n".join(json.dumps(d, ensure_ascii=False) for d in docs) + "\n", encoding="utf-8")

    curated_db = tmp_path / "curated.sqlite"
    full_db = tmp_path / "full.sqlite"
    export_sqlite_artifacts(corpus_jsonl, curated_db, tmp_path / "summary.json", full_sqlite_out=full_db, files_root=files_root)

    hybrid = HybridSearchEngine(
        hbase_rest_url="http://127.0.0.1:59999",
        sqlite_path=full_db,
        files_root=files_root,
        health_ttl_sec=60.0,
    )
    api_mod.get_engine.cache_clear()
    monkeypatch.setattr(api_mod, "get_engine", lambda: hybrid)
    return TestClient(api_mod.app), {d["doc_id"]: d for d in docs}


def test_feed_all_topics_filters_and_synthesis_offsets(tmp_path: Path, monkeypatch) -> None:
    client, docs_by_id = _build_fixture_client(tmp_path, monkeypatch)

    # Search includes additive card signals without breaking existing schema
    search_res = client.get("/api/search", params={"q": "大研计划"}).json()
    assert search_res["hits"]
    hit_notice = next(h for h in search_res["hits"] if h["doc_type"] == "html")
    assert hit_notice["has_deadline"] is True
    assert hit_notice["has_form"] is True
    assert "2026年12月5日" in hit_notice["deadlines"][0]

    # /api/feed?topic=all excludes list.htm navigation pages and attaches synthesis
    feed_all = client.get("/api/feed", params={"topic": "all"}).json()
    assert feed_all["backend"] == "sqlite"
    assert feed_all["topic"] == "all"
    assert feed_all["total_candidates"] == 6
    assert all("/list.htm" not in h["url"] for h in feed_all["hits"])
    syn = feed_all["synthesis"]
    assert syn is not None
    assert syn["low_relevance_warning"] is None
    assert len(syn["citations"]) >= 1
    for cit in syn["citations"]:
        raw_body = docs_by_id[cit["doc_id"]]["content_text"].replace("\r\n", "\n")
        assert raw_body[cit["char_start"]:cit["char_end"]] == cit["quote"]

    # deadlines topic keeps only docs with extracted deadline snippets
    feed_dl = client.get("/api/feed", params={"topic": "deadlines", "include_synthesis": "false"}).json()
    assert feed_dl["synthesis"] is None
    assert [h["doc_id"] for h in feed_dl["hits"]] == [
        next(d["doc_id"] for d in docs_by_id.values() if "关于申报2026年大研计划的通知" in d["title"])
    ]

    # forms topic includes both direct forms and notices with attached forms
    feed_forms = client.get("/api/feed", params={"topic": "forms"}).json()
    assert feed_forms["total_candidates"] == 2
    assert all(h["has_form"] is True for h in feed_forms["hits"])

    # curriculum, policy, guide, opportunity topics work with additional filters
    assert client.get("/api/feed", params={"topic": "curriculum"}).json()["total_candidates"] == 1
    assert client.get("/api/feed", params={"topic": "guide"}).json()["total_candidates"] == 1
    assert client.get("/api/feed", params={"topic": "policy", "site_id": "stuhome"}).json()["total_candidates"] == 1
    assert client.get("/api/feed", params={"topic": "policy", "year": 2025}).json()["total_candidates"] == 1
    assert client.get("/api/feed", params={"topic": "opportunity"}).json()["total_candidates"] == 5

    # attachments_only narrows forms cleanly
    att_forms = client.get("/api/feed", params={"topic": "forms", "attachments_only": "true"}).json()
    assert att_forms["total_candidates"] == 1
    assert att_forms["hits"][0]["doc_type"] == "docx"

    # Invalid topic yields 422 validation error
    assert client.get("/api/feed", params={"topic": "invalid_topic"}).status_code == 422


class _FakeHBaseFeedClient:
    def __init__(self, docs: list[dict]) -> None:
        self.rows: dict[str, dict[str, str]] = {}
        self.postings: dict[str, dict[str, str]] = {}
        for idx, doc in enumerate(docs):
            cols = {f"meta:{k}": str(v) if v is not None else "" for k, v in doc.items() if k != "content_text"}
            cols["meta:opportunity_relevant"] = "true" if doc.get("opportunity_relevant", True) else "false"
            cols["meta:has_local_file"] = "false"
            cols["content:body"] = doc["content_text"]
            cols["content:summary"] = doc.get("summary", "")
            self.rows[doc["row_key"]] = cols
            for term in set(tokenize_text(f"{doc['title']}\n{doc['content_text']}")):
                self.postings.setdefault(term, {})[f"p:{doc['row_key']}"] = json.dumps(
                    {"s": 1.0 / (idx + 1), "ttf": 1 if term in doc["title"] else 0}
                )

    def health_check(self) -> bool:
        return True

    def multi_get(self, table: str, keys: list[str], chunk_size: int = 50) -> dict:
        source = self.postings if table == "ustc_inverted_index" else self.rows
        return {k: source[k] for k in keys if k in source}


def test_hbase_feed_path_with_fake_client() -> None:
    nav = _make_rec(
        site_id="teach",
        site_name="教务处",
        url="https://www.teach.ustc.edu.cn/main.htm",
        title="首页",
        content_text="截止 报名 申报 提交 材料",
    )
    valid = _make_rec(
        site_id="teach",
        site_name="教务处",
        url="https://www.teach.ustc.edu.cn/notice/555.html",
        title="关于申报奖学金的通知",
        content_text="请于2026年11月30日前提交申报材料并填写申请表。",
    )
    engine = HBaseSearchEngine()
    engine.hbase = _FakeHBaseFeedClient([nav, valid])

    res = engine.feed("deadlines")
    assert res["backend"] == "hbase"
    assert res["topic_label"] == "近期报名与截止"
    assert [h["doc_id"] for h in res["hits"]] == [valid["doc_id"]]
    assert res["hits"][0]["has_deadline"] is True
