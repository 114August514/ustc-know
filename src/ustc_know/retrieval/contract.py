"""Backend-neutral query, context and result semantics."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class Context:
    snapshot_id: str
    backend: str


@dataclass(frozen=True)
class Query:
    text: str = ""
    source_id: str | None = None
    department_type: str | None = None
    format: str | None = None
    year: int | None = None
    attachments_only: bool = False
    sort: str = "relevance"
    offset: int = 0
    limit: int = 20
    as_of: date | None = None

    def __post_init__(self):
        if self.sort not in {"relevance", "newest"}:
            raise ValueError("invalid sort")
        if not 1 <= self.limit <= 100 or self.offset < 0:
            raise ValueError("invalid pagination")
        if len(self.text) > 300:
            raise ValueError("query too long")
        if self.year is not None and not 1900 <= self.year <= 2100:
            raise ValueError("invalid year")


@dataclass(frozen=True)
class Hit:
    document_id: str
    source_id: str
    title: str
    format: str
    published_date: str | None
    score: float
    matched_clauses: int


@dataclass(frozen=True)
class Result:
    context: Context
    total: int
    hits: tuple[Hit, ...]
    next_offset: int | None


class Retrieval(Protocol):
    context: Context
    def search(self, query: Query) -> Result: ...
    def document(self, document_id: str) -> dict | None: ...
    def documents(self, document_ids: list[str]) -> list[dict]: ...
