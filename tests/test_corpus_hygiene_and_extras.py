"""Tests for corpus hygiene rules, path prefix filtering, and curated/SPA ingestors."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx

from ustc_search.crawler import crawl_site
from ustc_search.enrichment import classify_doc_kind, is_navigation_doc
from ustc_search.export_sqlite import export_sqlite_artifacts
from ustc_search.ingest_extras import ingest_curated_auth_batches, select_catalog_programs
from ustc_search.parser import extract_publish_date, parse_binary_document
from ustc_search.schema import make_doc_id, make_row_key
from ustc_search.search_engine import SQLiteSearchEngine


def test_pct_encoded_title_decoding_and_future_date_guard(tmp_path: Path) -> None:
    from ustc_search.parser import canonicalize_url

    assert canonicalize_url("https://bad.ustc.edu.cn:3-abc/path") is None
    site_cfg = {
        "id": "zsb",
        "name": "中科大本科生招生网",
        "dept_type": "admin",
        "opportunity_relevant": False,
    }
    rec = parse_binary_document(
        url="https://zsb.ustc.edu.cn/files/%E4%B8%AD%E5%9B%BD%E7%A7%91%E6%8A%80%E5%A4%A7%E5%AD%A6%E7%AB%A0%E7%A8%8B.pdf",
        data=b"%PDF-1.4\nnot-a-valid-body",
        doc_type="pdf",
        site_cfg=site_cfg,
        link_text="%E4%B8%AD%E5%9B%BD%E7%A7%91%E6%8A%80%E5%A4%A7%E5%AD%A6%E7%AB%A0%E7%A8%8B.pdf",
    )
    assert rec.title == "中国科技大学章程.pdf"

    assert extract_publish_date("发布时间：2029-10-20\n安全责任书", "https://sist.ustc.edu.cn/1.html") is None
    assert extract_publish_date("有效期至2027-12-31", "https://job.ustc.edu.cn/2.html") is None

    # Defensive sanitization during SQLite export
    raw_jsonl = tmp_path / "raw.jsonl"
    row = rec.model_dump()
    row["title"] = "%E4%B8%AD%E5%9B%BD%E7%A7%91%E5%A4%A7%E6%B5%8B%E8%AF%95%E7%AE%A1%E7%90%86%E5%8A%9E%E6%B3%95.pdf"
    row["published_at"] = "2029-10-20"
    raw_jsonl.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")

    db_path = tmp_path / "full.sqlite"
    export_sqlite_artifacts(
        raw_jsonl,
        tmp_path / "curated.sqlite",
        tmp_path / "summary.json",
        full_sqlite_out=db_path,
        include_all=True,
    )
    with sqlite3.connect(db_path) as conn:
        title, pub_at, doc_kind = conn.execute("SELECT title, published_at, doc_kind FROM docs").fetchone()
    assert title == "中国科大测试管理办法.pdf"
    assert pub_at is None
    assert doc_kind == "policy"


def test_navigation_filter_and_tightened_classification(tmp_path: Path) -> None:
    assert is_navigation_doc(
        {
            "doc_type": "html",
            "url": "https://lib.ustc.edu.cn/2026/1124/page.htm",
            "title": "馆务公开 | 中国科学技术大学图书馆",
            "site_name": "中国科大图书馆",
        }
    )
    assert is_navigation_doc(
        {
            "doc_type": "html",
            "url": "https://yz.ustc.edu.cn/column/182",
            "title": "中国科学技术大学-研究生招生在线",
            "site_name": "中科大研究生招生在线",
        }
    )
    assert is_navigation_doc(
        {
            "doc_type": "html",
            "url": "https://www.teach.ustc.edu.cn/category/notice/notice-teaching",
            "title": "教学通知",
            "site_name": "中科大教务处",
        }
    )
    assert not is_navigation_doc(
        {
            "doc_type": "html",
            "url": "https://www.teach.ustc.edu.cn/notice/notice-teaching/20717.html",
            "title": "关于2026-2027学年大学生研究计划申报的通知",
            "site_name": "中科大教务处",
        }
    )

    assert (
        classify_doc_kind(
            "附件-人工智能与数据科学学院优秀学生奖学金获得者名单总表.xlsx",
            "https://saids.ustc.edu.cn/list.xlsx",
            "xlsx",
        )
        == "notice"
    )
    assert (
        classify_doc_kind(
            "秋日相约，蜀西湖畔——网络空间安全学院学生会举办年级经验分享交流会圆满落幕",
            "https://cybersec.ustc.edu.cn/2026/1019/page.htm",
            "html",
            content_text="高年级学长分享了培养方案和选课经验。",
        )
        == "general"
    )


def test_opportunity_feed_excludes_procurement(tmp_path: Path) -> None:
    jsonl = tmp_path / "docs.jsonl"
    items = [
        {
            "doc_id": make_doc_id("https://lib.ustc.edu.cn/buy1.html"),
            "row_key": make_row_key("lib", make_doc_id("https://lib.ustc.edu.cn/buy1.html")),
            "url": "https://lib.ustc.edu.cn/buy1.html",
            "canonical_url": "https://lib.ustc.edu.cn/buy1.html",
            "parent_page_url": None,
            "site_id": "lib",
            "site_name": "中国科大图书馆",
            "dept_type": "support",
            "section": "公告",
            "doc_type": "html",
            "title": "单一来源采购公示：万方数据集",
            "published_at": "2026-11-24",
            "collected_at": "2026-12-06T00:00:00Z",
            "content_text": "单一来源采购公示，项目金额采购公告。",
            "summary": "单一来源采购",
            "file_size": 100,
            "parse_status": "complete",
            "opportunity_relevant": True,
        },
        {
            "doc_id": make_doc_id("https://ipb.ustc.edu.cn/2026/1013/page.htm"),
            "row_key": make_row_key("ipb", make_doc_id("https://ipb.ustc.edu.cn/2026/1013/page.htm")),
            "url": "https://ipb.ustc.edu.cn/2026/1013/page.htm",
            "canonical_url": "https://ipb.ustc.edu.cn/2026/1013/page.htm",
            "parent_page_url": None,
            "site_id": "ipb",
            "site_name": "中科大创新实践基地",
            "dept_type": "support",
            "section": "通知",
            "doc_type": "html",
            "title": "关于举办2026年大学生3D打印创新实践竞赛的通知",
            "published_at": "2026-11-20",
            "collected_at": "2026-12-06T00:00:00Z",
            "content_text": "欢迎本科生报名参赛，2026年12月15日前提交申请表。",
            "summary": "3D打印竞赛通知",
            "file_size": 120,
            "parse_status": "complete",
            "opportunity_relevant": True,
        },
    ]
    jsonl.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in items) + "\n", encoding="utf-8")
    db = tmp_path / "full.sqlite"
    export_sqlite_artifacts(jsonl, tmp_path / "curated.sqlite", tmp_path / "summary.json", full_sqlite_out=db, include_all=True)

    eng = SQLiteSearchEngine(db)
    feed = eng.feed("opportunity")
    assert [h["site_id"] for h in feed["hits"]] == ["ipb"]


def test_crawler_allowed_path_prefixes_and_curated_filter(tmp_path: Path, monkeypatch) -> None:
    pages = {
        "https://lug.ustc.edu.cn/wiki/": b"<html><head><title>Wiki</title></head><body><a href='/wiki/linux'>Linux</a><a href='/blog/2026'>Blog</a></body></html>",
        "https://lug.ustc.edu.cn/wiki/linux": b"<html><head><title>Linux</title></head><body>USTC LUG Wiki guide content here.</body></html>",
        "https://lug.ustc.edu.cn/blog/2026": b"<html><head><title>Blog</title></head><body>Should not crawl blog prefix.</body></html>",
    }

    class _FakeResp:
        def __init__(self, u: str, content: bytes) -> None:
            self.url = u
            self.status_code = 200
            self.headers = {"content-type": "text/html; charset=utf-8"}
            self.content = content

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            pass

        def get(self, url: str) -> _FakeResp:
            return _FakeResp(url, pages[url])

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    recs = crawl_site(
        {
            "id": "lug",
            "name": "LUG Wiki",
            "dept_type": "support",
            "seed_urls": ["https://lug.ustc.edu.cn/wiki/"],
            "allowed_hosts": ["lug.ustc.edu.cn"],
            "allowed_path_prefixes": ["/wiki"],
            "delay_sec": 0.0,
            "max_pages": 10,
            "max_files": 5,
        },
        {},
        files_dir=tmp_path / "files",
    )
    crawled_urls = {r.canonical_url for r in recs}
    assert "https://lug.ustc.edu.cn/wiki/linux" in crawled_urls
    assert "https://lug.ustc.edu.cn/blog/2026" not in crawled_urls

    curated_dir = tmp_path / "curated"
    curated_dir.mkdir()
    (curated_dir / "xgyth_curated.json").write_text(
        json.dumps(
            [
                {
                    "url": "https://xgyth.ustc.edu.cn/usp/home/infoManageCardReadB.aspx?sign=1",
                    "title": "学字〔2026〕67号文件《关于评选2026-2027学年郭沫若奖学金的通知》",
                    "published_at": "2026-11-02",
                    "section": "学工文件",
                    "content_text": "请符合条件的学生提交申报材料。",
                    "attachments": [{"name": "申报指南.docx", "url": "/usp/home/uploadfile/1.docx"}],
                },
                {
                    "url": "https://xgyth.ustc.edu.cn/usp/home/infoManageCardReadB.aspx?sign=2",
                    "title": "关于授予张三等5名学生专项奖学金的决定",
                    "published_at": "2026-11-05",
                    "section": "学工文件",
                    "content_text": "名单如下。",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    out_jsonl = tmp_path / "curated.jsonl"
    curated_recs = ingest_curated_auth_batches(curated_dir, out_jsonl)
    assert len(curated_recs) == 1
    assert curated_recs[0].site_id == "xgyth"
    assert "统一身份认证" in (curated_recs[0].access_note or "")
    assert "申报指南.docx" in curated_recs[0].content_text

    # Catalog selector keeps >=2022 plus latest fallback for older-only trainTypes
    tree = {
        "1": {
            "nameZh": "数学科学学院",
            "majors": {
                "10": {
                    "nameZh": "数学与应用数学",
                    "programs": [
                        {"id": 1, "grade": "2018", "trainType": "主修", "nameZh": "数学主修"},
                        {"id": 2, "grade": "2025", "trainType": "主修", "nameZh": "数学主修"},
                        {"id": 3, "grade": "2019", "trainType": "交叉培养", "nameZh": "数学交叉"},
                    ],
                }
            },
        }
    }
    picked_ids = {p["id"] for _, _, p in select_catalog_programs(tree, min_recent_grade=2022)}
    assert picked_ids == {2, 3}
