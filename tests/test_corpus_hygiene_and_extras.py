"""Tests for corpus hygiene rules, path prefix filtering, and curated/SPA ingestors."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx

from ustc_search.crawler import _fetch_rendered_html, crawl_site
from ustc_search.enrichment import classify_doc_kind, is_navigation_doc
from ustc_search.export_sqlite import export_sqlite_artifacts
from ustc_search.ingest_extras import ingest_curated_auth_batches, select_catalog_programs
from ustc_search.parser import extract_publish_date, parse_binary_document, parse_html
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


def test_html_aside_main_content_and_site_title_fallbacks(tmp_path: Path, monkeypatch) -> None:
    # 1. Main-content <aside class="col-md-9 sidebar"> (like bigdata.ustc.edu.cn) must be preserved.
    bigdata_html = """
    <html>
      <head><title>认知智能全国重点实验室</title></head>
      <body>
        <nav>首页 实验室概况</nav>
        <aside class="col-sm-3 sidebar">侧栏目录</aside>
        <aside class="col-md-9 sidebar">
          <h4 class="title">人才培养概况</h4>
          <p>实验室博士毕业生累计获得多项国家级和学会优秀博士学位论文奖励。</p>
        </aside>
      </body>
    </html>
    """.encode("utf-8")
    rec_bd, _ = parse_html(
        "https://bigdata.ustc.edu.cn/class_7/overview.html",
        bigdata_html,
        {"id": "bigdata", "name": "认知智能全国重点实验室", "dept_type": "research_inst"},
    )
    assert "人才培养概况" in rec_bd.title
    assert "实验室博士毕业生" in rec_bd.content_text

    # Sidebar <aside> headings (学术活动) must be ignored in favor of main content headings,
    # and SPA pages without h1/h2 should fall back to breadcrumbs when present.
    bd_sidebar_html = """
    <html>
      <head><title>认知智能全国重点实验室</title></head>
      <body>
        <aside class="col-sm-3 sidebar"><h4 class="title">学术活动</h4></aside>
        <aside class="col-md-9 sidebar"><h2>第二届认知智能与大数据技术研讨会成功举办</h2><p>会议圆满完成。</p></aside>
      </body>
    </html>
    """.encode("utf-8")
    rec_bd_sidebar, _ = parse_html(
        "https://bigdata.ustc.edu.cn/class_25/news/news_20250718.html",
        bd_sidebar_html,
        {"id": "bigdata", "name": "认知智能全国重点实验室", "dept_type": "research_inst"},
    )
    assert rec_bd_sidebar.title == "第二届认知智能与大数据技术研讨会成功举办"

    xyzd_html = """
    <html>
      <head><title>学生学业指导中心</title></head>
      <body><div>当前位置： 首页 / 规章制度</div><p>中心管理规定正文。</p></body>
    </html>
    """.encode("utf-8")
    rec_xyzd, _ = parse_html(
        "https://xyzd.ustc.edu.cn/rule",
        xyzd_html,
        {"id": "xyzd", "name": "中科大学生学业指导中心", "dept_type": "support"},
    )
    assert rec_xyzd.title == "规章制度 - 学生学业指导中心"

    # 2. Generic/site-name <title> should fall back to article heading containers without metadata tails.
    cases = [
        (
            "sz",
            "中科大苏州高等研究院",
            "https://sz.ustc.edu.cn/xwgg_show/2576.html",
            "<html><head><title>中国科学技术大学苏州高等研究院 -</title></head><body><div id='articel-show-title'>关于2026年度高研院财务年终决算有关事项的通知 发布时间：2026-11-24 浏览次数：1571</div><p>正文内容</p></body></html>",
            "关于2026年度高研院财务年终决算有关事项的通知",
        ),
        (
            "jxzy",
            "中科大物理实验教学中心",
            "https://jxzy.ustc.edu.cn/show_notice.aspx?id=285",
            "<html><head><title>中国科学技术大学物理实验教学中心</title></head><body><div class='notice_title'>2026年《大学物理-基础实验》IYPT答辩安排</div><p>正文</p></body></html>",
            "2026年《大学物理-基础实验》IYPT答辩安排",
        ),
        (
            "iat",
            "中科大先进技术研究院",
            "https://iat.ustc.edu.cn/iat/x197/20261111/8187.html",
            "<html><head><title>中国科学技术大学先进技术研究院</title></head><body><p class='News-detail-title'>先进技术研究院举办2026级研究生培养流程专题宣讲会</p><p>正文</p></body></html>",
            "先进技术研究院举办2026级研究生培养流程专题宣讲会",
        ),
        (
            "smile",
            "中科大心理健康教育与咨询中心",
            "https://smile.ustc.edu.cn/index/info/5047",
            "<html><head><title>中国科学技术大学心理健康教育与咨询中心</title></head><body><span class='center_titlea'>关于举办2026级心理委员岗前培训的通知</span><p>正文</p></body></html>",
            "关于举办2026级心理委员岗前培训的通知",
        ),
    ]
    for sid, sname, u, html_str, expected_title in cases:
        rec, _ = parse_html(u, html_str.encode("utf-8"), {"id": sid, "name": sname, "dept_type": "research_inst"})
        assert rec.title == expected_title

    # 3. Generic attachment anchor texts must restore from URL-decoded filenames on parse and SQLite export.
    att_rec = parse_binary_document(
        url="https://ic.ustc.edu.cn/files/2027%E5%B9%B4%E5%9B%BD%E9%99%85%E5%8D%9A%E5%A3%AB%E7%9B%AE%E5%BD%95.pdf",
        data=b"%PDF-1.4\ninvalid",
        doc_type="pdf",
        site_cfg={"id": "ic", "name": "国际合作与交流部", "dept_type": "admin", "opportunity_relevant": True},
        link_text="立即下载",
    )
    assert att_rec.title == "2027年国际博士目录.pdf"

    jsonl = tmp_path / "legacy_generic.jsonl"
    row = att_rec.model_dump()
    row["title"] = "点击此处手动下载"
    jsonl.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    db = tmp_path / "norm.sqlite"
    export_sqlite_artifacts(jsonl, tmp_path / "curated.sqlite", tmp_path / "summary.json", full_sqlite_out=db, include_all=True)
    with sqlite3.connect(db) as conn:
        exported_title = conn.execute("SELECT title FROM docs").fetchone()[0]
    assert exported_title == "2027年国际博士目录.pdf"

    # 4. Headless renderer skips CAS authentication redirect shells cleanly.
    class _FakeProc:
        def __init__(self, stdout: str) -> None:
            self.returncode = 0
            self.stdout = stdout

    monkeypatch.setattr("ustc_search.crawler._find_chromium_binary", lambda: "/usr/bin/chromium")
    monkeypatch.setattr(
        "ustc_search.crawler.subprocess.run",
        lambda *args, **kwargs: _FakeProc("<html><title>中国科学技术大学统一身份认证</title><a href='https://passport.ustc.edu.cn/login'>caslogin</a></html>"),
    )
    assert _fetch_rendered_html("https://cxcy.ustc.edu.cn/") == (b"", "CAS_AUTH_REQUIRED")


def test_curriculum_guard_feed_dedup_procurement_and_recency(tmp_path: Path) -> None:
    # HTML news/lectures whose nav menu mentions 培养计划 must stay general/notice, never curriculum.
    assert (
        classify_doc_kind(
            "我院三项芯片成果亮相2026亚洲固态电路大会（A-SSCC 2026）",
            "https://sme.ustc.edu.cn/2026/1123/page.htm",
            "html",
            content_text="微电子学院 人才培养 培养计划 课程设置 本次大会上我院成果亮相。",
            section="培养计划",
        )
        == "general"
    )
    assert (
        classify_doc_kind(
            "“安徽省科创导师培养计划”说课大赛（2026）报名通知",
            "https://sie.ustc.edu.cn/2026/1125/page.htm",
            "html",
            content_text="请于2026年12月10日前报名。",
        )
        == "notice"
    )

    def _rec(url: str, title: str, *, pub: str, body: str, doc_type: str = "html", site_id: str = "job") -> dict:
        did = make_doc_id(url)
        return {
            "doc_id": did,
            "row_key": make_row_key(site_id, did),
            "url": url,
            "canonical_url": url,
            "parent_page_url": None,
            "site_id": site_id,
            "site_name": "中科大测试站",
            "dept_type": "admin",
            "section": "通知",
            "doc_type": doc_type,
            "title": title,
            "published_at": pub,
            "collected_at": "2026-12-07T00:00:00Z",
            "content_text": body,
            "summary": body[:80],
            "file_size": 100,
            "parse_status": "complete",
            "opportunity_relevant": True,
        }

    items = [
        _rec(
            "https://press.ustc.edu.cn/tender.doc",
            "中国科学技术大学出版社物流承运服务招标文件(1).doc",
            pub="2026-12-03",
            body="投标截止时间2026年12月20日，请填写供应商确认表。",
            doc_type="doc",
            site_id="press",
        ),
        _rec(
            "https://bwc.ustc.edu.cn/scrap.docx",
            "2026年下半年废弃非机动车回收处置询价函.docx",
            pub="2026-12-03",
            body="报价截止时间2026年12月10日，请提交报价单。",
            doc_type="docx",
            site_id="bwc",
        ),
        _rec(
            "https://catalog.ustc.edu.cn/program/1",
            "物理学院 2026级 物理学类培养方案",
            pub="2026-09-01",
            body="物理学院本科培养方案总学分要求。",
            site_id="catalog",
        ),
        _rec(
            "https://ses.ustc.edu.cn/award1.html",
            "“高保真物理AI数据平台”项目荣获2026年安徽省创新创业大赛一等奖",
            pub="2026-12-05",
            body="比赛于2026年11月30日截至提交，团队荣获一等奖。",
            site_id="ses",
        ),
        _rec(
            "https://www.job.ustc.edu.cn/news/1.html",
            "2026届毕业生就业协议网签的通知-中国科学技术大学就业信息网",
            pub="2026-12-06",
            body="请毕业生于2026年12月30日前提交网签申请表。",
        ),
        _rec(
            "https://www.job.ustc.edu.cn/news/2.html",
            "2026届毕业生就业协议网签的通知",
            pub="2026-12-06",
            body="请毕业生于2026年12月30日前提交网签申请表。",
        ),
        _rec(
            "https://www.job.ustc.edu.cn/files/sign1.docx",
            "2026届毕业生就业协议网签申请表.docx",
            pub="2026-12-06",
            body="毕业生网签申请表填写说明与导师签字栏。",
            doc_type="docx",
        ),
        _rec(
            "https://www.job.ustc.edu.cn/files/sign2.docx",
            "2026届毕业生就业协议网签申请表.docx-中国科学技术大学就业信息网",
            pub="2026-12-06",
            body="毕业生网签申请表填写说明与导师签字栏。",
            doc_type="docx",
        ),
        _rec(
            "https://tj.ustc.edu.cn/2017.html",
            "2017年秋季学生体测补测通知",
            pub="2017-11-10",
            body="2017年体测补测安排与报名地点通知。",
            site_id="tj",
        ),
        _rec(
            "https://tj.ustc.edu.cn/2026.html",
            "2026-2027学年学生体测秋季学期补测通知",
            pub="2026-11-10",
            body="2026年体测补测安排与报名地点通知，请按时参加。",
            site_id="tj",
        ),
    ]
    jsonl = tmp_path / "feed_hygiene.jsonl"
    jsonl.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in items) + "\n", encoding="utf-8")
    db = tmp_path / "full.sqlite"
    export_sqlite_artifacts(jsonl, tmp_path / "curated.sqlite", tmp_path / "summary.json", full_sqlite_out=db, include_all=True)

    eng = SQLiteSearchEngine(db)
    dl_hits = eng.feed("deadlines")["hits"]
    dl_titles = [h["title"] for h in dl_hits]
    assert not any("招标" in t or "询价函" in t for t in dl_titles)
    assert not any("荣获" in t for t in dl_titles)
    assert sum(1 for t in dl_titles if "就业协议网签的通知" in t) == 1

    sources_by_id = {s["site_id"]: s for s in eng.list_sources()}
    assert "catalog" in sources_by_id
    assert sources_by_id["catalog"]["total_docs"] == 1
    assert sources_by_id["catalog"]["site_name"] == "中科大测试站"

    form_titles = [h["title"] for h in eng.feed("forms")["hits"]]
    assert not any("招标" in t for t in form_titles)
    assert sum(1 for t in form_titles if "就业协议网签申请表" in t) == 1

    search_hits = eng.search("体测", limit=2)["hits"]
    assert len(search_hits) == 2
    assert "2026-2027" in search_hits[0]["title"]
