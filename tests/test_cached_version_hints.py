"""Old offline indexes must not keep presenting invalid replacement editions."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from ustc_search.export_sqlite import search_sqlite_fts, write_sqlite_index
from ustc_search.schema import make_doc_id, make_row_key
from ustc_search.search_engine import HBaseSearchEngine, SQLiteSearchEngine


def _notice(year: int) -> dict:
    url = f"https://teach.ustc.edu.cn/notice/{year}.html"
    did = make_doc_id(url)
    return {
        "doc_id": did,
        "row_key": make_row_key("teach", did),
        "url": url,
        "canonical_url": url,
        "site_id": "teach",
        "site_name": "教务处",
        "dept_type": "admin",
        "doc_type": "html",
        "doc_kind": "notice",
        "title": f"关于{year}年本科生大研计划申请的通知",
        "published_at": f"{year}-09-01",
        "collected_at": "2026-11-24T00:00:00Z",
        "parse_status": "complete",
        "content_text": "本科生大研计划申请通知，请按时提交申请。",
    }


@pytest.mark.parametrize("backend", ["sqlite", "hbase"])
@pytest.mark.parametrize(
    "changes, valid",
    [
        ({}, True),
        ({"site_id": "cs"}, False),
        ({"url": "https://teach.ustc.edu.cn/list.htm?year=2026"}, False),
        ({"title": "关于2026年教师教学竞赛申请的通知"}, False),
        ({"published_at": "2022-09-01"}, False),
        ({"published_at": None}, False),
        ({"published_at": "2029-09-01"}, False),
        ({"published_at": "2027-09-01", "collected_at": "2027-11-24T00:00:00Z"}, True),
    ],
)
def test_cached_hints_are_revalidated_without_rebuilding(tmp_path: Path, backend, changes, valid) -> None:
    base, candidate = _notice(2022), _notice(2026)
    # Match the lightweight reference schema produced by the previous exporter:
    # no collection timestamp or body is required to read an existing index.
    cached = {k: candidate[k] for k in (
        "doc_id", "row_key", "url", "site_id", "site_name", "doc_type",
        "doc_kind", "title", "published_at",
    )}
    cached.update(changes)
    cached["is_newer"] = True
    related_json = json.dumps([cached], ensure_ascii=False)
    newer_json = json.dumps(cached, ensure_ascii=False)

    if backend == "sqlite":
        db = tmp_path / "old-index.sqlite"
        write_sqlite_index([base, candidate], db)
        with sqlite3.connect(db) as conn:
            conn.execute(
                "UPDATE docs SET related_docs_json=?, newer_version_json=? WHERE doc_id=?",
                (related_json, newer_json, base["doc_id"]),
            )
        engine = SQLiteSearchEngine(db)
        doc = engine.get_document(base["doc_id"])
        hit = next(h for h in engine.search("大研计划")["hits"] if h["doc_id"] == base["doc_id"])
        assert bool(hit["newer_version"]) is valid
        # Reading never mutates the distributed offline pack.
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT newer_version_json FROM docs WHERE doc_id=?", (base["doc_id"],)).fetchone()[0] == newer_json
    else:
        cols = {f"meta:{k}": str(v) for k, v in base.items() if k != "content_text"}
        cols.update({"meta:related_docs": related_json, "meta:newer_version": newer_json})
        doc = HBaseSearchEngine()._format_doc(base["row_key"], cols, include_body=False)

    assert bool(doc["newer_version"]) is valid
    # Uncertain replacements remain discoverable as related sources.
    assert len(doc["related_docs"]) == 1
    assert doc["related_docs"][0]["is_newer"] is valid


def test_exporter_search_uses_the_same_title_weight_as_api(tmp_path: Path) -> None:
    title_match = {**_notice(2022), "title": "needle", "content_text": "haystack"}
    body_match = {**_notice(2026), "title": "haystack", "content_text": "needle"}
    fillers = [
        {**_notice(year), "title": "haystack", "content_text": "haystack"}
        for year in range(1980, 2010)
    ]
    db = tmp_path / "weights.sqlite"
    write_sqlite_index([body_match, title_match, *fillers], db)
    hits = search_sqlite_fts(db, "needle")
    ranks = {hit["doc_id"]: -hit["rank_score"] for hit in hits}
    assert ranks[title_match["doc_id"]] > 1.5 * ranks[body_match["doc_id"]]
