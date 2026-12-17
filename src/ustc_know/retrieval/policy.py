"""Shared final matching, recency, deduplication and pagination policy.

A backend supplies every candidate and its non-negative lexical score after
metadata filtering. No global candidate cap is permitted.
"""
from datetime import date, datetime
import re
from .analyzer import matches, normalize
from .contract import Hit, Result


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


def excluded_title(title):
    return clean_title(title) in _NAV or bool(_PROCUREMENT.search(title))


def _service_evidence(row, clauses):
    """Exact phrase first, then a local match in one field, in either order."""
    topics, (action,) = (c.variants for c in clauses)
    phrase = topics[0] + action
    title, body = row["title_norm"], row["body_norm"]
    if phrase in title or phrase in body:
        return 2
    # Normalization folds paragraph breaks into spaces. Never bridge a
    # whitespace boundary in the body, even when the two words are close.
    for text, gap in ((title, r"[^。!?;]{0,16}"), (body, r"[^\s。!?;]{0,16}")):
        for topic in topics:
            if topic in text and action in text and (
                re.search(topic + gap + action, text) or re.search(action + gap + topic, text)
            ):
                return 1
    return 0


def rank_candidate(row, clauses, query, as_of, proven=()):
    matched = title_hits = 0
    for i, clause in enumerate(clauses):
        title_match = any(matches(v, row["title_norm"]) for v in clause.variants)
        body_match = title_match or i in proven or any(matches(v, row["body_norm"]) for v in clause.variants)
        if clause.required and not body_match:
            return None
        matched += int(body_match)
        title_hits += int(title_match)
    if clauses and not matched:
        return None
    evidence = 0
    if clauses and clauses[0].nearby:
        evidence = _service_evidence(row, clauses)
        if not evidence:
            return None
    published = row["published"] if row["published"] and row["published"] <= as_of else None
    score = float(row["score"]) + 2.0 * title_hits
    if published:
        years = (date.fromisoformat(as_of) - date.fromisoformat(published)).days / 365.25
        score *= 1 + 0.35 / (1 + years)
    hit = Hit(row["id"], row["source"], row["title"], row["format"], published, score, matched)
    order = (published or "", row["collected"], matched, score) if query.sort == "newest" else (matched, evidence, title_hits, score, published or "", row["collected"])
    return order, hit, (row["source"], row["title_norm"], row["body_sha"])


def finish(context, query, candidates):
    candidates.sort(key=lambda x: x[1].document_id)
    candidates.sort(key=lambda x: x[0], reverse=True)
    seen = set()
    hits = []
    for _, hit, key in candidates:
        if key not in seen:
            seen.add(key)
            hits.append(hit)
    total = len(hits)
    end = query.offset + query.limit
    return Result(context, total, tuple(hits[query.offset:end]), end if end < total else None)
