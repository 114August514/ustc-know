"""Canonical document schema for the USTC Know big-data pipeline and offline SQLite index."""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, Field

DocType = Literal[
    "html",
    "pdf",
    "docx",
    "doc",
    "xlsx",
    "xls",
    "pptx",
    "ppt",
    "zip",
    "other",
]

ParseStatus = Literal[
    "complete",
    "partial",
    "unreadable_scan",
    "metadata_only",
    "js_only",
    "failed",
]

DeptType = Literal["college", "admin", "research_inst", "support"]


def make_doc_id(canonical_url: str) -> str:
    """Compute deterministic 16-char hex ID from canonical URL."""
    return hashlib.sha1(canonical_url.encode("utf-8")).hexdigest()[:16]


def make_row_key(site_id: str, doc_id: str) -> str:
    """Compute salted HBase RowKey (<2-hex-salt>_<site_id>_<doc_id>) to avoid region hotspotting."""
    salt = hashlib.sha1(f"{site_id}:{doc_id}".encode("utf-8")).hexdigest()[:2]
    return f"{salt}_{site_id}_{doc_id}"


class DiscoveredLink(BaseModel):
    """Candidate link discovered from an HTML page."""

    url: str
    text: str = ""
    priority: int = 50
    is_file_hint: bool = False
    section_hint: str | None = None


class DocumentRecord(BaseModel):
    """Canonical JSONL record shared across crawler, Kafka/HDFS/Spark/Hive, HBase, and SQLite."""

    doc_id: str
    row_key: str
    url: str
    canonical_url: str
    parent_page_url: str | None = None
    site_id: str
    site_name: str
    dept_type: DeptType
    section: str | None = None
    doc_type: DocType
    title: str
    published_at: str | None = None
    collected_at: str
    content_text: str = ""
    summary: str = ""
    file_size: int = 0
    parse_status: ParseStatus
    parse_note: str | None = None
    opportunity_relevant: bool = True
    access_note: str | None = None
    keywords: list[str] = Field(default_factory=list)
