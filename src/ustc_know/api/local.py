"""Private, single-operator view of the fixed December course snapshot.

No publication receipt, persistent projection, raw downloads or model adapter.
The full-text index is a process-private working copy. Suppressed bodies never
participate in search, counts, excerpts, feeds or the evidence store.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from ustc_know.corpus.publication import AUTH_REQUIRED, METADATA_ONLY
from ustc_know.corpus.snapshot import PRIVATE_SOURCES, digest, encoded, verify_snapshot_bytes
from ustc_know.knowledge.extract import extract
from ustc_know.knowledge.index import Knowledge
from ustc_know.retrieval.analyzer import fts_token, normalize, terms
from ustc_know.retrieval.sqlite import SQLiteRetrieval

SNAPSHOT = "ba39fd4d73edc3f2fba627d9007f842512820e9c55293a7ef80ac361b695a4e7"
# Only the already verified local artifacts are eligible for this entry point.
INDEX_HASH = "cdc7b329440c98e3694a507e48ddc2c66dda7ef57afe8039833a7d03aac172f4"
KNOWLEDGE_HASH = "ef69f2473c7820c12810f5cb64a09fb53e726221956df24d6d83f4f981c409a2"

# A conservative display precaution, not an anonymization guarantee.
_IDENTIFIERS = re.compile(
    r"(?<!\d)(?:\d{17}[\dXx]|1[3-9]\d{9}|[PBSAEJ][AB]?\d{8})(?!\d)"
    r"|[\w.+-]{1,64}@[a-zA-Z0-9.-]{1,120}\.[a-zA-Z]{2,12}"
)
_ROSTER = re.compile(r"名单|成绩公示|成绩汇总表|人员信息表")


def _site(url):
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (not host.endswith(".ustc.edu.cn") or parts.username is not None or
            parts.password is not None or parts.scheme not in ("http", "https")):
        raise ValueError("unexpected campus origin")
    return f"https://{host}/"


def _display(record):
    """Only offer readable local text. Never return signed portal URLs."""
    r = record.copy()
    site = _site(r["canonical_url"])
    restricted = r["source_type"] == "restricted" or r["source_id"] in PRIVATE_SOURCES
    if (r["source_id"] == "xyzd" and
            r["access_note"] == "通过无头浏览器只读渲染静态页面内容"):
        r["access_note"] = None
    if restricted or r["access_note"] or r["source_type"] not in ("public_api", "public_website"):
        r.update(body="", parse_status="metadata_only", parent_url=None,
                 canonical_url=site, access_note=AUTH_REQUIRED)
    elif _ROSTER.search(r["title"]):
        r.update(body="", parse_status="metadata_only", access_note=METADATA_ONLY)
    elif r["parse_status"] not in ("complete", "partial") or not r["body"].strip():
        r["body"] = ""
        if r["parse_status"] in ("complete", "partial", "metadata_only"):
            r.update(parse_status="metadata_only", access_note=METADATA_ONLY)
    r["title"] = _IDENTIFIERS.sub("〔已隐藏〕", r["title"])
    r["body"] = _IDENTIFIERS.sub("〔已隐藏〕", r["body"])
    r["body_sha256"] = digest(r["body"].encode())
    return r


def _tokens(text):
    return " ".join(map(fts_token, terms(normalize(text))))


def _project(index, knowledge, records):
    """Replace affected rows before the first query, preserving stable IDs."""
    names = {}
    readable = restricted = 0
    with closing(sqlite3.connect(index)) as db, db:
        for original in records:
            r = _display(original)
            key = r["document_id"]
            row = knowledge.rows[key]
            if row["body_sha256"] != original["body_sha256"]:
                raise ValueError("knowledge body mismatch")
            names[r["source_id"]] = dict(source_name=r["source_name"], department_type=r["department_type"])
            readable += bool(r["body"])
            restricted += r["access_note"] == AUTH_REQUIRED
            if r == original:
                continue
            rid, = db.execute("SELECT rowid FROM docs WHERE id=?", (key,)).fetchone()
            db.execute("UPDATE docs SET title=?,title_norm=?,body_norm=?,body_sha=?,record=? WHERE id=?",
                       (r["title"], normalize(r["title"]), normalize(r["body"]),
                        r["body_sha256"], encoded(r).decode(), key))
            db.execute("UPDATE lex SET title=?,body=? WHERE rowid=?", (_tokens(r["title"]), _tokens(r["body"]), rid))
            row.update(extract(r), title=r["title"], parent_url=r["parent_url"])
            if not r["body"]:
                row.update(contacts=[], deadlines=[], is_form=False, attachments=[], newer_versions=[], parent_id=None)
    return names, {"readable": readable, "login_required": restricted}


class PrivateCampus:
    """One private copy per process. The original artifacts are read only."""

    def __init__(self, data: Path, port: int):
        self.port = port
        self._temp = TemporaryDirectory(prefix="know-campus-")
        try:
            snapshot = data / "snapshots" / "full" / SNAPSHOT
            manifest, docs = verify_snapshot_bytes(
                SNAPSHOT, (snapshot/"manifest.json").read_bytes(), (snapshot/"documents.jsonl").read_bytes())
            root = Path(self._temp.name)
            index = root / "local.sqlite"
            facts = root / "local.json"
            for src, dst, expected in (
                (data / "indexes" / "full" / SNAPSHOT / "sqlite-2.sqlite", index, INDEX_HASH),
                (data / "knowledge" / "full" / SNAPSHOT / "knowledge-8.json", facts, KNOWLEDGE_HASH),
            ):
                shutil.copyfile(src, dst)
                with dst.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                        raise ValueError("unexpected local artifact")
            self.engine = SQLiteRetrieval(index, SNAPSHOT)
            self.knowledge = Knowledge(facts, manifest, self.engine)
            self.sources, self.stats = _project(index, self.knowledge, docs)
        except BaseException:
            self.close()
            raise

    def close(self):
        self._temp.cleanup()
