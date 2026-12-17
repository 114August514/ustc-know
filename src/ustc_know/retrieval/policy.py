"""Shared final matching, recency, deduplication and pagination policy.

A backend supplies every candidate and its non-negative lexical score after
metadata filtering. No global candidate cap is permitted.
"""
from datetime import date
from .analyzer import matches
from .contract import Hit, Result


def rank_candidate(row, clauses, query, as_of):
    matched = title_hits = 0
    for clause in clauses:
        title_match = any(matches(v, row["title_norm"]) for v in clause.variants)
        body_match = title_match or any(matches(v, row["body_norm"]) for v in clause.variants)
        if clause.required and not body_match:
            return None
        matched += int(body_match)
        title_hits += int(title_match)
    if clauses and not matched:
        return None
    published = row["published"] if row["published"] and row["published"] <= as_of else None
    score = float(row["score"]) + 2.0 * title_hits
    if published:
        years = (date.fromisoformat(as_of) - date.fromisoformat(published)).days / 365.25
        score *= 1 + 0.35 / (1 + years)
    hit = Hit(row["id"], row["source"], row["title"], row["format"], published, score, matched)
    order = (published or "", row["collected"], matched, score) if query.sort == "newest" else (matched, title_hits, score, published or "", row["collected"])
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
