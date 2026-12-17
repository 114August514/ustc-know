"""Snapshot-bound SQLite FTS5 reference backend; no implicit fallback."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from ustc_know.corpus.snapshot import verify_snapshot
from .analyzer import ANALYZER_VERSION, anchors, fts_token, normalize, plan_query, terms
from .contract import Context, Query, Result
from .policy import rank_candidate, finish

INDEX_VERSION = "sqlite-1"
_NAV = {"通知公告", "文档下载", "新闻动态", "规章制度", "首页", "个人简介", "下载中心", "网站首页"}
_PROCUREMENT = re.compile("采购|招标|询价|中标|成交公告")


def clean_title(title: str) -> str:
    return normalize(title).strip(" :：-")


def valid_date(rec: dict) -> str | None:
    value = rec.get("published_date")
    if not value:
        return None
    collected = datetime.fromisoformat(rec["collected_at"].replace("Z", "+00:00")).date()
    return value if date.fromisoformat(value) <= collected else None


def connect_read(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def build_index(snapshot: Path, root: Path) -> Path:
    manifest = verify_snapshot(snapshot)
    sid = manifest["snapshot_id"]
    target_dir = root / manifest["kind"] / sid
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{INDEX_VERSION}.sqlite"
    if target.exists():
        verify_index(target, manifest)
        return target
    fd, name = tempfile.mkstemp(prefix=".index-", suffix=".sqlite", dir=target_dir)
    os.close(fd)
    tmp = Path(name)
    try:
        with closing(sqlite3.connect(tmp)) as conn:
            conn.executescript("""
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE docs(
                  id TEXT PRIMARY KEY, source TEXT NOT NULL, department TEXT NOT NULL,
                  format TEXT NOT NULL, title TEXT NOT NULL, title_norm TEXT NOT NULL,
                  body_norm TEXT NOT NULL, published TEXT, collected TEXT NOT NULL,
                  excluded INTEGER NOT NULL, body_sha TEXT NOT NULL, record TEXT NOT NULL
                );
                CREATE INDEX source_filter ON docs(source, department, format, published);
                CREATE VIRTUAL TABLE lex USING fts5(title, body, tokenize='unicode61');
            """)
            with conn, (snapshot / "documents.jsonl").open(encoding="utf-8") as stream:
                for line in stream:
                    r = json.loads(line)
                    title, body = normalize(r["title"]), normalize(r["body"])
                    excluded = int(clean_title(title) in _NAV or bool(_PROCUREMENT.search(title)))
                    cur = conn.execute("INSERT INTO docs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (r["document_id"], r["source_id"], r["department_type"], r["format"],
                         r["title"], title, body, valid_date(r), r["collected_at"],
                         excluded, r["body_sha256"], line))
                    conn.execute("INSERT INTO lex(rowid,title,body) VALUES (?,?,?)",
                        (cur.lastrowid, " ".join(map(fts_token, terms(title))), " ".join(map(fts_token, terms(body)))))
                conn.executemany("INSERT INTO meta VALUES (?,?)", {
                    "snapshot_id": sid, "corpus_sha256": manifest["corpus_sha256"],
                    "document_count": str(manifest["document_count"]), "kind": manifest["kind"],
                    "index_version": INDEX_VERSION, "analyzer_version": ANALYZER_VERSION,
                }.items())
            conn.execute("INSERT INTO lex(lex) VALUES ('optimize')")
            conn.execute("INSERT INTO lex(lex) VALUES ('integrity-check')")
            conn.commit()
        verify_index(tmp, manifest)
        with tmp.open("rb") as f:
            os.fsync(f.fileno())
        # Atomic creation, no overwrite of a previously verified index.
        try:
            os.link(tmp, target)
        except FileExistsError:
            verify_index(target, manifest)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def verify_index(path: Path, manifest: dict) -> None:
    with closing(connect_read(path)) as conn:
        meta = dict(conn.execute("SELECT key,value FROM meta"))
        expected = {"snapshot_id": manifest["snapshot_id"], "corpus_sha256": manifest["corpus_sha256"],
                    "document_count": str(manifest["document_count"]), "kind": manifest["kind"],
                    "index_version": INDEX_VERSION, "analyzer_version": ANALYZER_VERSION}
        if meta != expected:
            raise ValueError("index snapshot or schema mismatch")
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("index integrity failure")
        for table in ("docs", "lex"):
            if conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] != manifest["document_count"]:
                raise ValueError("index document count mismatch")
        digest = hashlib.sha256()
        for row in conn.execute("SELECT id, record FROM docs ORDER BY id"):
            if json.loads(row[1])["document_id"] != row[0]:
                raise ValueError("index identity mismatch")
            digest.update(row[1].encode("utf-8"))
        if digest.hexdigest() != manifest["corpus_sha256"]:
            raise ValueError("index content fingerprint mismatch")


class SQLiteRetrieval:
    def __init__(self, path: Path, snapshot_id: str):
        self.path = path
        with closing(connect_read(path)) as conn:
            meta = dict(conn.execute("SELECT key,value FROM meta"))
        if meta.get("snapshot_id") != snapshot_id or meta.get("index_version") != INDEX_VERSION or meta.get("analyzer_version") != ANALYZER_VERSION:
            raise ValueError("index context mismatch")
        self.context = Context(snapshot_id, "sqlite")

    def document(self, document_id: str) -> dict | None:
        with closing(connect_read(self.path)) as conn:
            row = conn.execute("SELECT record FROM docs WHERE id=?", (document_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def documents(self, document_ids: list[str]) -> list[dict]:
        keys = list(dict.fromkeys(document_ids))
        if len(keys) > 100:
            raise ValueError("at most 100 document IDs")
        if not keys:
            return []
        with closing(connect_read(self.path)) as conn:
            rows = conn.execute("SELECT id,record FROM docs WHERE id IN (" + ",".join("?" for _ in keys) + ")", keys)
            found = {r[0]: json.loads(r[1]) for r in rows}
        return [found[k] for k in keys if k in found]

    def sources(self) -> list[dict]:
        with closing(connect_read(self.path)) as conn:
            return [dict(r) for r in conn.execute(
                "SELECT source AS source_id, count(*) AS document_count, "
                "sum(format <> 'html') AS attachment_count FROM docs GROUP BY source ORDER BY source")]

    def search(self, query: Query) -> Result:
        clauses = plan_query(query.text)
        if query.text.strip() and not clauses:
            return Result(self.context, 0, (), None)
        filters, values = ["d.excluded=0"], []
        for column, value in (("source", query.source_id), ("department", query.department_type), ("format", query.format)):
            if value is not None:
                filters.append(f"d.{column}=?")
                values.append(value)
        as_of = (query.as_of or date.today()).isoformat()
        if query.year is not None:
            filters.append("d.published >= ? AND d.published < ? AND d.published <= ?")
            values.extend([f"{query.year:04d}-01-01", f"{query.year+1:04d}-01-01", as_of])
        if query.attachments_only:
            filters.append("d.format <> 'html'")
        if clauses:
            tokens = sorted({fts_token(t) for c in clauses for v in c.variants for t in anchors(v)})
            expr = " OR ".join('"' + t + '"' for t in tokens)
            sql = ("SELECT d.id,d.source,d.title,d.format,d.published,d.collected,d.title_norm,d.body_norm,d.body_sha,"
                   "-bm25(lex,5.0,1.0) AS score FROM lex JOIN docs d ON lex.rowid=d.rowid WHERE lex MATCH ? AND ")
            values.insert(0, expr)
        else:
            sql = ("SELECT d.id,d.source,d.title,d.format,d.published,d.collected,d.title_norm,'' AS body_norm,d.body_sha,"
                   "0.0 AS score FROM docs d WHERE ")
        candidates = []
        with closing(connect_read(self.path)) as conn:
            for row in conn.execute(sql + " AND ".join(filters), values):
                candidate = rank_candidate(dict(row), clauses, query, as_of)
                if candidate is not None:
                    candidates.append(candidate)
        return finish(self.context, query, candidates)
