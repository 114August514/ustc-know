"""Search correctness across complete match sets, independent of a live cluster."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from ustc_search.schema import make_doc_id, make_row_key
from ustc_search.search_engine import HBaseSearchEngine, SQLiteSearchEngine
from ustc_search.tokenizer import tokenize_text


def _doc(number: int, **overrides) -> dict:
    url = f"https://cs.ustc.edu.cn/document/{number}"
    did = make_doc_id(url)
    doc = {
        "doc_id": did,
        "row_key": make_row_key("cs", did),
        "url": url,
        "canonical_url": url,
        "parent_page_url": None,
        "site_id": "cs",
        "site_name": "Computer Science",
        "dept_type": "college",
        "section": "News",
        "doc_type": "html",
        "doc_kind": "notice",
        "doc_year": 2024,
        "title": "needle notice",
        "published_at": "2024-01-01",
        "collected_at": "2026-11-24T00:00:00Z",
        "parse_status": "complete",
        "parse_note": None,
        "access_note": None,
        "content_text": "needle",
        "summary": "needle",
        "opportunity_relevant": 0,
        "has_local_file": 0,
    }
    doc.update(overrides)
    doc["row_key"] = make_row_key(doc["site_id"], did)
    return doc


def _write_index(path: Path, docs: list[dict]) -> SQLiteSearchEngine:
    path.parent.mkdir(parents=True, exist_ok=True)
    integer_fields = {"doc_year", "opportunity_relevant", "has_local_file"}
    with sqlite3.connect(path) as conn:
        columns = ", ".join(
            f"{name} {'INTEGER' if name in integer_fields else 'TEXT'}"
            for name in docs[0]
        )
        conn.execute(f"CREATE TABLE docs ({columns})")
        conn.execute("CREATE VIRTUAL TABLE docs_fts USING fts5(doc_id UNINDEXED, title_tok, body_tok)")
        placeholders = ", ".join("?" for _ in docs[0])
        for doc in docs:
            conn.execute(f"INSERT INTO docs VALUES ({placeholders})", tuple(doc.values()))
            conn.execute(
                "INSERT INTO docs_fts VALUES (?, ?, ?)",
                (
                    doc["doc_id"],
                    " ".join(tokenize_text(doc["title"])),
                    " ".join(tokenize_text(f"{doc['title']}\n{doc['content_text']}")),
                ),
            )
    return SQLiteSearchEngine(path)


class _FakeHBase:
    def __init__(self, docs: list[dict]) -> None:
        self.rows = {}
        self.postings: dict[str, dict[str, str]] = {}
        for index, doc in enumerate(docs):
            cols = {f"meta:{k}": str(v) if v is not None else "" for k, v in doc.items()}
            cols["meta:opportunity_relevant"] = "true" if doc["opportunity_relevant"] else "false"
            cols["meta:has_local_file"] = "false"
            cols["content:body"] = doc["content_text"]
            cols["content:summary"] = doc["summary"]
            self.rows[doc["row_key"]] = cols
            for term in set(tokenize_text(f"{doc['title']}\n{doc['content_text']}")):
                self.postings.setdefault(term, {})[f"p:{doc['row_key']}"] = json.dumps(
                    {"s": 1.0 / (index + 1), "ttf": 1 if term in doc["title"] else 0}
                )

    def multi_get(self, table: str, keys: list[str], chunk_size: int = 50) -> dict:
        rows = self.postings if table == "ustc_inverted_index" else self.rows
        return {key: rows[key] for key in keys if key in rows}


@pytest.fixture(params=["sqlite", "hbase"])
def complete_match_engine(request, tmp_path: Path):
    # The matching document starts below both former backend cutoffs. Its long
    # body also makes it a low-BM25 hit in SQLite, without losing the query term.
    docs = [_doc(i) for i in range(225)]
    target = _doc(
        999,
        site_id="teach",
        dept_type="admin",
        doc_type="docx",
        doc_kind="form",
        doc_year=2026,
        title="Target application form",
        content_text="needle " + "haystack " * 500,
        published_at="2026-11-20",
        opportunity_relevant=1,
    )
    docs.append(target)
    if request.param == "sqlite":
        engine = _write_index(tmp_path / "search.sqlite", docs)
    else:
        engine = HBaseSearchEngine()
        engine.hbase = _FakeHBase(docs)
    return engine, target


@pytest.mark.parametrize(
    "filters",
    [
        {"site_id": "teach"},
        {"dept_type": "admin"},
        {"doc_type": "docx"},
        {"doc_kind": "form"},
        {"year": 2026},
        {"opportunity_only": True},
        {"attachments_only": True},
        {
            "site_id": " absent, teach, , ",
            "dept_type": "support, admin",
            "doc_type": "pdf, docx",
            "doc_kind": "policy, form",
        },
    ],
)
def test_filters_find_matches_below_global_relevance_cutoff(complete_match_engine, filters) -> None:
    engine, target = complete_match_engine
    result = engine.search("needle", limit=1, **filters)
    assert result["total_candidates"] == 226
    assert [hit["doc_id"] for hit in result["hits"]] == [target["doc_id"]]


def test_newest_search_considers_low_relevance_matches(complete_match_engine) -> None:
    engine, target = complete_match_engine
    result = engine.search("needle", sort_by="newest", limit=1)
    assert [hit["doc_id"] for hit in result["hits"]] == [target["doc_id"]]


def test_sqlite_bm25_weights_apply_to_title_column(tmp_path: Path) -> None:
    title_match = _doc(1, title="needle", content_text="haystack")
    body_match = _doc(2, title="haystack", content_text="needle")
    fillers = [_doc(i, title="haystack", content_text="haystack") for i in range(10, 40)]
    engine = _write_index(tmp_path / "weighted.sqlite", [title_match, body_match, *fillers])

    hits = engine.search("needle")["hits"]
    by_id = {hit["doc_id"]: hit for hit in hits}
    # Check the BM25 contribution itself, not the separate title/exact bonuses.
    # The exporter repeats titles in body_tok; equal field weights yield only
    # about 1.38x here, whereas the intended title weight yields about 1.83x.
    assert by_id[title_match["doc_id"]]["score_detail"]["bm25"] > (
        1.5 * by_id[body_match["doc_id"]]["score_detail"]["bm25"]
    )


def test_sqlite_readonly_index_path_with_uri_characters(tmp_path: Path) -> None:
    doc = _doc(1)
    engine = _write_index(tmp_path / "space # unicode 科大" / "index.sqlite", [doc])
    assert engine.get_document(doc["doc_id"])["doc_id"] == doc["doc_id"]
    assert engine.search("needle")["hits"][0]["doc_id"] == doc["doc_id"]
