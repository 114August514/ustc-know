"""Regression coverage for treating related campus documents as replacement editions."""

from __future__ import annotations

import pytest

from ustc_search.enrichment import compute_related_and_newer_docs, valid_newer_version


def _doc(doc_id: str, *, year: int = 2022, **overrides) -> dict:
    doc = {
        "doc_id": doc_id,
        "row_key": f"01_teach_{doc_id}",
        "site_id": "teach",
        "site_name": "中科大教务处",
        "url": f"https://www.teach.ustc.edu.cn/notice/{doc_id}.html",
        "doc_type": "html",
        "doc_kind": "notice",
        "title": f"关于{year}年本科生大研计划申请的通知",
        "published_at": f"{year}-09-20",
        "collected_at": "2026-11-24T09:00:00Z",
        "doc_year": year,
    }
    return {**doc, **overrides}


def test_annual_notice_and_explicit_pdf_editions_remain_versions() -> None:
    assert valid_newer_version(_doc("old"), _doc("new", year=2026))
    assert valid_newer_version(
        _doc("old", doc_type="pdf", doc_kind="guide", title="超算中心用户入门指南（2022版）.pdf"),
        _doc("new", year=2026, doc_type="pdf", doc_kind="guide", title="超算中心用户入门指南（2026年修订版）.pdf"),
    )
    assert valid_newer_version(
        _doc("old", doc_type="pdf", doc_kind="guide", title="超算中心用户入门指南 V1.0.pdf"),
        _doc("new", year=2026, doc_type="pdf", doc_kind="guide", title="超算中心用户入门指南 V2.0.pdf"),
    )


@pytest.mark.parametrize("changes", [
    {"site_id": "cybersec"},
    {"site_id": ""},
    {"doc_id": "old"},
    {"doc_type": "pdf"},
    {"doc_kind": "form"},
    {"title": "关于2026年本科生大研计划经费报销的通知"},
    {"title": "关于2026年本科生大研计划申请结果的通知"},
    {"title": "副教授"},
    {"title": "<span>关于2026年本科生大研计划申请的通知</span>"},
])
def test_semantic_similarity_cannot_replace_document_identity(changes: dict) -> None:
    assert not valid_newer_version(_doc("old"), {**_doc("new", year=2026), **changes})


@pytest.mark.parametrize("url", [
    "https://www.teach.ustc.edu.cn/",
    "https://www.teach.ustc.edu.cn/?year=2026#notice",
    "https://www.teach.ustc.edu.cn/main.htm?year=2026#notice",
    "https://www.teach.ustc.edu.cn/index.html#notice",
    "https://www.teach.ustc.edu.cn/_web/main.psp?x=1",
    "https://www.teach.ustc.edu.cn/123/list.htm?year=2026#notice",
    "https://www.teach.ustc.edu.cn/123/list2.htm?page=2",
    "https://www.teach.ustc.edu.cn/123/list_2.html?page=2",
    "https://www.teach.ustc.edu.cn/123/%6cist.htm?x=1",
    "https://www.teach.ustc.edu.cn/download/all?page=2#files",
    "https://www.teach.ustc.edu.cn/download/?page=2",
    "https://www.teach.ustc.edu.cn/notices/?page=2",
])
def test_navigation_urls_with_queries_or_fragments_are_not_versions(url: str) -> None:
    old, new = _doc("old"), _doc("new", year=2026)
    assert not valid_newer_version(old, {**new, "url": url})
    assert not valid_newer_version({**old, "url": url}, new)


@pytest.mark.parametrize("title", [
    "中国科学技术大学就业信息网",
    "中国科学技术大学就业信息网 -",
    "通知公告",
    "下载中心",
    "副教授",
    "点击此处手动下载",
])
def test_generic_titles_are_not_document_families(title: str) -> None:
    old = _doc("old", title=title, site_name="中国科学技术大学就业信息网")
    new = _doc("new", year=2026, title=title, site_name="中国科学技术大学就业信息网")
    assert not valid_newer_version(old, new)


def test_generic_site_titles_match_full_university_name_and_abbreviation() -> None:
    old = _doc(
        "old", title="中国科学技术大学-研究生招生在线", site_name="中科大研究生招生在线"
    )
    new = _doc(
        "new", year=2026, title="中国科学技术大学-研究生招生在线", site_name="中科大研究生招生在线"
    )
    assert not valid_newer_version(old, new)


@pytest.mark.parametrize("published_at", [None, "", "2026", "2026-9-20", "2026-02-30", "2026-09-20T09:00:00Z"])
def test_missing_or_invalid_dates_cannot_be_inferred_from_years_or_body(published_at) -> None:
    old = _doc("old")
    new = _doc(
        "new", year=2026, published_at=published_at,
        content_text="2026年计划已开始，申请截止时间为2026年10月15日。",
    )
    assert not valid_newer_version(old, new)
    assert not valid_newer_version({**old, "published_at": published_at}, _doc("new", year=2026))


@pytest.mark.parametrize("published_at", ["2022-09-19", "2022-09-20", "2026-12-01", "2029-10-20"])
def test_date_must_be_strictly_later_and_not_later_than_collection(published_at: str) -> None:
    assert not valid_newer_version(_doc("old"), _doc("new", year=2026, published_at=published_at))


def test_date_conflicting_with_article_or_attachment_parent_url_is_not_trusted() -> None:
    url = "https://sist.ustc.edu.cn/2023/0328/c5082a596769/page.htm?x=1#body"
    old = _doc("old", doc_type="docx", doc_kind="form", title="系级单位安全责任书2022.docx")
    new = _doc("new", year=2026, doc_type="docx", doc_kind="form", title="系级单位安全责任书2026.docx")
    assert not valid_newer_version(old, {**new, "parent_page_url": url})
    assert not valid_newer_version(_doc("old"), _doc("new", year=2026, url=url))
    assert valid_newer_version(
        old, {**new, "published_at": "2023-03-28", "parent_page_url": url}
    )


def test_cached_reference_can_be_checked_without_content_or_doc_year() -> None:
    old, new = _doc("old"), _doc("new", year=2026)
    # Existing SQLite related-doc references omit collected_at and content_text.
    new.pop("collected_at")
    new.pop("doc_year")
    assert valid_newer_version(old, new)


def test_rejected_newer_candidates_remain_related_and_genuine_editions_survive() -> None:
    old = _doc("old")
    annual = _doc("annual", year=2026)
    other_college = _doc("college", year=2026, site_id="cybersec")
    unrelated = _doc("unrelated", year=2026, title="本科生科研项目经费报销通知")
    directory = _doc("directory", year=2026, url="https://www.teach.ustc.edu.cn/list.htm?x=1")
    docs = [old, annual, other_college, unrelated, directory]
    # Deliberately identical vectors reproduce the old false-positive trigger.
    results = compute_related_and_newer_docs(docs, {d["doc_id"]: {"大研": 1.0} for d in docs})
    result = results["old"]
    assert result["newer_version"]["doc_id"] == "annual"
    related = {d["doc_id"]: d for d in result["related_docs"]}
    assert set(related) == {"annual", "college", "unrelated", "directory"}
    assert related["annual"]["is_newer"] is True
    assert related["annual"]["collected_at"] == annual["collected_at"]
    assert related["annual"]["parent_page_url"] is None
    assert all(related[k]["is_newer"] is False for k in ("college", "unrelated", "directory"))


def test_latest_version_is_selected_by_publication_date_instead_of_inferred_year() -> None:
    old = _doc("old")
    earlier = _doc("earlier", year=2026, published_at="2026-09-01", doc_year=2030)
    later = _doc("later", year=2026, published_at="2026-10-01", doc_year=2020)
    docs = [old, earlier, later]
    results = compute_related_and_newer_docs(docs, {d["doc_id"]: {"大研": 1.0} for d in docs})
    assert results["old"]["newer_version"]["doc_id"] == "later"
