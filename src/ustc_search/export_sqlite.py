"""Zero-JVM SQLite FTS5 & curated catalog exporter with enriched relations and local file metadata."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ustc_search.enrichment import (
    build_parent_attachment_graph,
    build_term_weights_from_docs,
    classify_doc_kind,
    compute_related_and_newer_docs,
    extract_doc_year,
)
from ustc_search.parser import is_generic_attachment_title
from ustc_search.tokenizer import tokenize_text

# Column weights aligned with docs_fts(doc_id UNINDEXED, title_tok, body_tok).
FTS_BM25_WEIGHTS_SQL = "0.0, 5.0, 1.0"


def _decode_pct_title(title: str) -> str:
    raw = (title or "").strip()
    if raw and re.search(r"%[0-9a-fA-F]{2}", raw):
        try:
            decoded = unquote(raw).strip()
            if decoded:
                return decoded[:300]
        except Exception:
            pass
    return raw


def _normalize_export_title(title: str, url: str, doc_type: str) -> str:
    cleaned = _decode_pct_title(title)
    if (doc_type or "html") != "html" and is_generic_attachment_title(cleaned):
        try:
            seg = unquote(urlsplit(url or "").path.rsplit("/", 1)[-1]).strip()
        except Exception:
            seg = ""
        if seg:
            return seg[:300]
    return cleaned


def _sanitize_published_at(published_at: str | None, collected_at: str | None) -> str | None:
    if not published_at:
        return None
    raw = str(published_at).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return None
    try:
        pub_date = dt.date.fromisoformat(raw)
        col_str = str(collected_at or "")[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", col_str):
            if pub_date > dt.date.fromisoformat(col_str) + dt.timedelta(days=1):
                return None
        elif pub_date > dt.date.today() + dt.timedelta(days=1):
            return None
    except ValueError:
        return None
    return raw


def _load_dedup_docs(input_jsonl: Path | list[Path], *, include_all: bool) -> list[dict]:
    paths = [input_jsonl] if isinstance(input_jsonl, Path) else list(input_jsonl)
    records_by_url: dict[str, dict] = {}
    for src_path in paths:
        with src_path.open("r", encoding="utf-8") as fin:
            for line in fin:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if not include_all and not rec.get("opportunity_relevant", False):
                    continue
                key = rec.get("canonical_url") or rec.get("doc_id")
                prev = records_by_url.get(key)
                if prev is None or rec.get("collected_at", "") >= prev.get("collected_at", ""):
                    records_by_url[key] = rec
    return list(records_by_url.values())


def write_sqlite_index(
    raw_docs: list[dict],
    sqlite_out: Path,
    *,
    files_root: Path | None = None,
    run_id: str = "sqlite_export",
) -> int:
    """Enrich records and write a self-contained SQLite FTS5 index usable with zero JVM dependencies."""
    docs: list[dict] = []
    for raw in raw_docs:
        d = dict(raw)
        d["title"] = _normalize_export_title(d.get("title") or "", d.get("url") or "", d.get("doc_type") or "html")
        d["published_at"] = _sanitize_published_at(d.get("published_at"), d.get("collected_at"))
        d["doc_kind"] = classify_doc_kind(
            d.get("title") or "",
            d.get("url") or "",
            d.get("doc_type") or "html",
            d.get("content_text") or "",
            d.get("section"),
        )
        d["doc_year"] = extract_doc_year(d.get("published_at"), d.get("title") or "", d.get("url") or "")
        docs.append(d)

    bundle_map = build_parent_attachment_graph(docs, files_root=files_root)
    term_weights = build_term_weights_from_docs(docs, top_terms=40)
    rel_map = compute_related_and_newer_docs(docs, term_weights)

    site_counts = dict(Counter(d["site_id"] for d in docs))
    doc_type_counts = dict(Counter(d["doc_type"] for d in docs))
    doc_kind_counts = dict(Counter(d["doc_kind"] for d in docs))
    built_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    sqlite_out.parent.mkdir(parents=True, exist_ok=True)
    if sqlite_out.exists():
        sqlite_out.unlink()

    conn = sqlite3.connect(str(sqlite_out))
    try:
        conn.execute(
            """
            CREATE TABLE docs (
                doc_id TEXT PRIMARY KEY,
                row_key TEXT NOT NULL,
                url TEXT NOT NULL,
                canonical_url TEXT NOT NULL,
                parent_page_url TEXT,
                site_id TEXT NOT NULL,
                site_name TEXT NOT NULL,
                dept_type TEXT NOT NULL,
                section TEXT,
                doc_type TEXT NOT NULL,
                title TEXT NOT NULL,
                published_at TEXT,
                collected_at TEXT NOT NULL,
                parse_status TEXT NOT NULL,
                parse_note TEXT,
                access_note TEXT,
                summary TEXT NOT NULL,
                content_text TEXT NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                opportunity_relevant INTEGER NOT NULL DEFAULT 1,
                doc_kind TEXT NOT NULL DEFAULT 'general',
                doc_year INTEGER,
                has_local_file INTEGER NOT NULL DEFAULT 0,
                keywords_json TEXT NOT NULL DEFAULT '[]',
                parent_doc_json TEXT,
                child_attachments_json TEXT NOT NULL DEFAULT '[]',
                sibling_attachments_json TEXT NOT NULL DEFAULT '[]',
                related_docs_json TEXT NOT NULL DEFAULT '[]',
                newer_version_json TEXT
            )
            """
        )
        conn.execute("CREATE INDEX idx_docs_row_key ON docs(row_key)")
        conn.execute("CREATE INDEX idx_docs_site_id ON docs(site_id)")
        conn.execute("CREATE INDEX idx_docs_doc_kind ON docs(doc_kind)")
        conn.execute(
            """
            CREATE TABLE corpus_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE VIRTUAL TABLE docs_fts USING fts5(
                doc_id UNINDEXED,
                title_tok,
                body_tok
            )
            """
        )

        for rec in docs:
            did = rec["doc_id"]
            bundle = bundle_map.get(did, {})
            rel = rel_map.get(did, {})
            kws = list((term_weights.get(did) or {}).keys())[:8]

            conn.execute(
                """
                INSERT INTO docs (
                    doc_id, row_key, url, canonical_url, parent_page_url,
                    site_id, site_name, dept_type, section, doc_type,
                    title, published_at, collected_at, parse_status, parse_note,
                    access_note, summary, content_text,
                    file_size, opportunity_relevant, doc_kind, doc_year, has_local_file,
                    keywords_json, parent_doc_json, child_attachments_json,
                    sibling_attachments_json, related_docs_json, newer_version_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    did,
                    rec["row_key"],
                    rec["url"],
                    rec["canonical_url"],
                    rec.get("parent_page_url"),
                    rec["site_id"],
                    rec["site_name"],
                    rec["dept_type"],
                    rec.get("section"),
                    rec["doc_type"],
                    rec["title"],
                    rec.get("published_at"),
                    rec["collected_at"],
                    rec["parse_status"],
                    rec.get("parse_note"),
                    rec.get("access_note"),
                    rec.get("summary") or "",
                    rec.get("content_text") or "",
                    int(rec.get("file_size") or 0),
                    1 if rec.get("opportunity_relevant", True) else 0,
                    rec["doc_kind"],
                    rec.get("doc_year"),
                    1 if bundle.get("has_local_file") else 0,
                    json.dumps(kws, ensure_ascii=False),
                    json.dumps(bundle.get("parent_doc"), ensure_ascii=False) if bundle.get("parent_doc") else None,
                    json.dumps(bundle.get("child_attachments") or [], ensure_ascii=False),
                    json.dumps(bundle.get("sibling_attachments") or [], ensure_ascii=False),
                    json.dumps(rel.get("related_docs") or [], ensure_ascii=False),
                    json.dumps(rel.get("newer_version"), ensure_ascii=False) if rel.get("newer_version") else None,
                ),
            )
            title_tok = " ".join(tokenize_text(rec.get("title") or ""))
            body_tok = " ".join(tokenize_text(f"{rec.get('title') or ''}\n{rec.get('content_text') or ''}"))
            conn.execute(
                "INSERT INTO docs_fts (doc_id, title_tok, body_tok) VALUES (?, ?, ?)",
                (did, title_tok, body_tok),
            )

        meta_entries = {
            "doc_count": str(len(docs)),
            "run_id": run_id,
            "built_at": built_at,
            "site_counts": json.dumps(site_counts, ensure_ascii=False),
            "doc_type_counts": json.dumps(doc_type_counts, ensure_ascii=False),
            "doc_kind_counts": json.dumps(doc_kind_counts, ensure_ascii=False),
        }
        conn.executemany("INSERT INTO corpus_meta (key, value) VALUES (?, ?)", meta_entries.items())
        conn.commit()
    finally:
        conn.close()
    return len(docs)


def export_sqlite_artifacts(
    input_jsonl: Path,
    sqlite_out: Path,
    summary_out: Path,
    *,
    include_all: bool = False,
    full_sqlite_out: Path | None = None,
    files_root: Path | None = None,
) -> dict:
    """Export curated records into SQLite FTS5 + JSON catalog, and optionally the full corpus SQLite."""
    docs = _load_dedup_docs(input_jsonl, include_all=include_all)
    sqlite_out.parent.mkdir(parents=True, exist_ok=True)
    summary_out.parent.mkdir(parents=True, exist_ok=True)

    written = write_sqlite_index(docs, sqlite_out, files_root=files_root, run_id="curated_export")

    by_site: dict[str, list[dict]] = defaultdict(list)
    for rec in docs:
        rec = dict(rec)
        rec["title"] = _normalize_export_title(rec.get("title") or "", rec.get("url") or "", rec.get("doc_type") or "html")
        by_site[rec["site_id"]].append(rec)

    catalog = {
        "total_docs": written,
        "sites": [
            {
                "site_id": sid,
                "site_name": items[0]["site_name"],
                "dept_type": items[0]["dept_type"],
                "total_docs": len(items),
                "attachment_docs": sum(1 for x in items if x["doc_type"] != "html"),
                "latest_collected_at": max(x["collected_at"] for x in items),
                "sample_entries": [
                    {
                        "title": x["title"],
                        "url": x["url"],
                        "parent_page_url": x.get("parent_page_url"),
                        "doc_type": x["doc_type"],
                        "doc_kind": classify_doc_kind(
                            x.get("title") or "",
                            x.get("url") or "",
                            x.get("doc_type") or "html",
                            x.get("content_text") or "",
                            x.get("section"),
                        ),
                        "published_at": x.get("published_at"),
                        "collected_at": x["collected_at"],
                        "parse_status": x["parse_status"],
                    }
                    for x in items[:5]
                ],
            }
            for sid, items in sorted(by_site.items())
        ],
    }
    summary_out.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")

    result = {"total_docs": written, "sqlite": str(sqlite_out), "summary": str(summary_out)}
    if full_sqlite_out is not None:
        all_docs = _load_dedup_docs(input_jsonl, include_all=True)
        full_count = write_sqlite_index(all_docs, full_sqlite_out, files_root=files_root, run_id="full_sqlite_export")
        result["full_total_docs"] = full_count
        result["full_sqlite"] = str(full_sqlite_out)
    return result


def search_sqlite_fts(db_path: Path, query: str, limit: int = 10) -> list[dict]:
    """Query the standalone offline SQLite FTS5 file without HBase."""
    tokens = tokenize_text(query, for_query=True)
    if not tokens:
        return []
    fts_expr = " OR ".join(f'"{t}"' for t in dict.fromkeys(tokens))
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"""
            SELECT d.doc_id, d.title, d.url, d.parent_page_url, d.site_name,
                   d.doc_type, d.doc_kind, d.doc_year, d.published_at, d.collected_at,
                   d.parse_status, d.summary,
                   bm25(docs_fts, {FTS_BM25_WEIGHTS_SQL}) AS rank_score
            FROM docs_fts
            JOIN docs d ON d.doc_id = docs_fts.doc_id
            WHERE docs_fts MATCH ?
            ORDER BY rank_score
            LIMIT ?
            """,
            (fts_expr, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export curated and offline fallback SQLite FTS5 indexes.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--sqlite-out", type=Path, default=Path("data/exports/ustc_curated_index.sqlite"))
    parser.add_argument("--summary-out", type=Path, default=Path("data/exports/catalog_summary.json"))
    parser.add_argument("--full-sqlite-out", type=Path, default=Path("data/exports/ustc_full_index.sqlite"))
    parser.add_argument("--skip-full-sqlite", action="store_true")
    parser.add_argument("--include-all", action="store_true")
    args = parser.parse_args(argv)

    res = export_sqlite_artifacts(
        args.input,
        args.sqlite_out,
        args.summary_out,
        include_all=args.include_all,
        full_sqlite_out=None if args.skip_full_sqlite else args.full_sqlite_out,
    )
    print(f"[EXPORT] {json.dumps(res, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
