"""Construct citable reading context from an already authorized selection."""
from contextlib import closing
import re
import sqlite3

from ustc_know.corpus.snapshot import PRIVATE_SOURCES, digest, required_text
from ustc_know.retrieval.analyzer import fts_token, terms
from .evidence import Evidence, paragraphs, window

MAX_DOCUMENTS = 12
MAX_PASSAGES = 12
PASSAGE_CHARS = 1_000
PASSAGE_OVERLAP = 64
FULL_TEXT_CHARS = 12_000


def _validate(records: list[dict]) -> None:
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_DOCUMENTS:
        raise ValueError("select 1–12 documents")
    seen = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("invalid document")
        key = required_text(record, "document_id")
        if key in seen:
            raise ValueError("duplicate document")
        seen.add(key)
        if (record.get("source_type") not in ("public_website", "public_api")
                or record.get("source_id") in PRIVATE_SOURCES or record.get("access_note")
                or record.get("parse_status") not in ("complete", "partial")):
            raise ValueError("document body unavailable")
        body = record.get("body")
        if not isinstance(body, str) or digest(body.encode()) != record.get("body_sha256"):
            raise ValueError("invalid body or fingerprint mismatch")


def _full_text(record: dict) -> list[Evidence]:
    # Keep even lines that paragraphs() filters as navigation. Line separators
    # belong to the original body, outside each check_evidence-compatible quote.
    body = record["body"]
    lines = []
    start = 0
    for number, end in enumerate(re.finditer(r"\r\n?|\n|\Z", body), 1):
        quote = body[start:end.start()]
        if quote.strip():
            lines.append(Evidence(record["document_id"], record["body_sha256"],
                                  number, start, end.start(), quote))
        start = end.end()
    return lines


def _tokens(text: str) -> str:
    return " ".join(map(fts_token, terms(text)))


def _search(records: list[dict], question: str) -> list[Evidence]:
    query = " OR ".join(map(fts_token, dict.fromkeys(terms(question))))
    if not query:
        return []
    passages = []
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store = MEMORY")
        db.execute("CREATE VIRTUAL TABLE chunks USING fts5(doc UNINDEXED, title, body)")
        for record in records:
            title = _tokens(record["title"])
            for line in paragraphs(record):
                # Keep terms crossing a long line's chunk boundary searchable.
                for start in range(0, len(line.quote), PASSAGE_CHARS - PASSAGE_OVERLAP):
                    part = window(line, start, min(start + PASSAGE_CHARS, len(line.quote)))
                    passages.append(part)
                    db.execute("INSERT INTO chunks(rowid, doc, title, body) VALUES (?, ?, ?, ?)",
                               (len(passages), part.document_id, title, _tokens(part.quote)))
                    if part.end == line.end:
                        break
        # Reserve one slot per matching document, then fill by global BM25.
        rows = db.execute("""
            WITH hits AS (
                SELECT rowid, doc, bm25(chunks) AS score FROM chunks WHERE chunks MATCH ?
            )
            SELECT rowid FROM hits
            ORDER BY row_number() OVER (PARTITION BY doc ORDER BY score, rowid) > 1,
                     score, rowid
            LIMIT ?
        """, (query, MAX_PASSAGES))
        return [passages[rowid - 1] for (rowid,) in rows]


def retrieve(records: list[dict], question: str) -> tuple[str, list[Evidence]]:
    """Read all nonblank lines of one body up to 12,000 Unicode characters.

    Longer or multiple bodies use only search hits, at most 12 × 1,000 characters.
    Empty results never trigger a fallback to sending the selected documents.
    """
    _validate(records)
    if not isinstance(question, str) or len(question) > 300:
        raise ValueError("invalid question")
    if len(records) == 1 and len(records[0]["body"]) <= FULL_TEXT_CHARS:
        return "full_text", _full_text(records[0])
    return "bm25", _search(records, question)
