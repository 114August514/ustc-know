"""Dual-backend search engine (HBase REST + Spark inverted index, with automatic SQLite FTS5 fallback)."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import time
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
import yaml

from ustc_search.enrichment import (
    classify_doc_kind,
    extract_doc_year,
    is_navigation_doc,
    resolve_local_file,
    valid_newer_version,
)
from ustc_search.export_sqlite import FTS_BM25_WEIGHTS_SQL
from ustc_search.hbase_client import DEFAULT_HBASE_REST_URL, HBaseRestClient
from ustc_search.schema import make_row_key
from ustc_search.synthesizer import (
    extract_deadline_snippets,
    extract_doc_signals,
    has_form_signal,
)
from ustc_search.tokenizer import tokenize_text

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SQLITE_PATH = PROJECT_ROOT / "data" / "exports" / "ustc_full_index.sqlite"
DEFAULT_SITES_YAML = PROJECT_ROOT / "config" / "sites.yaml"

_DOC_ID_RE = re.compile(r"^[a-f0-9]{16}$")
_PROCUREMENT_RE = re.compile(
    r"(?:单一来源采购|采购公示|招标公告|招标文件|中标公示|中标公告|废标公告|采购方案|"
    r"磋商公告|询价公告|询价函|回收处置|比选公告|供应商确认表|竞争性谈判|物流承运服务招标)"
)
_EXTRA_SITE_META: dict[str, tuple[str, str, bool, list[str]]] = {
    "catalog": ("中科大培养方案目录", "admin", True, ["https://catalog.ustc.edu.cn/"]),
    "rstar": ("中科大科研信息系统公开公告", "admin", True, ["https://rstar.ustc.edu.cn/"]),
    "xgyth": ("中科大学工一体化平台（校内认证）", "admin", True, ["https://xgyth.ustc.edu.cn/"]),
    "i_ustc": ("中科大智慧门户公告（校内认证）", "admin", True, ["https://i.ustc.edu.cn/"]),
}
_AWARD_NEWS_RE = re.compile(r"(?:荣获|喜报|一等奖|二等奖|三等奖|特等奖|亮相|圆满落幕|闭幕|顺利举行)")
_ACTIONABLE_NOTICE_RE = re.compile(r"(?:通知|报名|申报|征集|选拔|招募|评选|截止|提交)")
_FEED_TITLE_SITE_SUFFIX_RE = re.compile(
    r"\s*(?:\||—|–|-|:|：)\s*(?:中国科学技术大学|中国科大|中科大|ustc)[^|—–\-:：]{0,30}$",
    re.IGNORECASE,
)


def _is_procurement_doc(title: str) -> bool:
    return bool(_PROCUREMENT_RE.search(title or ""))


def _is_non_actionable_award_news(title: str) -> bool:
    t = title or ""
    return bool(_AWARD_NEWS_RE.search(t) and not _ACTIONABLE_NOTICE_RE.search(t))


def _dedup_feed_title_key(title: str) -> str:
    base = _FEED_TITLE_SITE_SUFFIX_RE.sub("", (title or "").strip())
    return re.sub(r"[\W_]+", "", base.casefold())

FEED_TOPICS: dict[str, dict[str, Any]] = {
    "all": {"label": "全校最新动态", "query": "通知 截止 报名 申请 办法"},
    "deadlines": {"label": "近期报名与截止", "query": "截止 报名 申报 提交 材料", "require_deadline": True},
    "forms": {"label": "常用申请表与模板", "query": "申请表 表格 模板 下载 提交", "require_form": True},
    "policy": {"label": "规章制度", "query": "办法 规定 评选 条件 要求", "default_doc_kind": "policy"},
    "curriculum": {"label": "培养方案", "query": "培养方案 学分 课程 毕业", "default_doc_kind": "curriculum"},
    "guide": {"label": "办事指南", "query": "指南 流程 账号 办理", "default_doc_kind": "guide"},
    "opportunity": {
        "label": "科研、奖助与国际交流",
        "query": "大研 交流 暑校 竞赛 奖学金 申报",
        "force_opportunity": True,
    },
}


def _resolve_feed_topic(topic: str) -> dict[str, Any]:
    if topic not in FEED_TOPICS:
        raise ValueError(f"Unsupported feed topic: {topic}")
    return FEED_TOPICS[topic]


@lru_cache(maxsize=1)
def load_sites_config(sites_yaml: Path = DEFAULT_SITES_YAML) -> list[dict]:
    """Load configured USTC site metadata from config/sites.yaml."""
    if not sites_yaml.is_file():
        return []
    raw = yaml.safe_load(sites_yaml.read_text(encoding="utf-8")) or {}
    return list(raw.get("sites") or [])


def _safe_json(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default


def _validate_cached_version_hints(doc: dict) -> dict:
    """Apply current version rules to hints saved by older index exporters."""
    def valid_hint(candidate: Any) -> bool:
        if not isinstance(candidate, dict):
            return False
        # Legacy references were computed with their source snapshot but did
        # not retain the target's collection date. Use the source collection
        # date as a conservative bound until the index is rebuilt. New refs
        # retain their own date, including editions collected in later runs.
        if not candidate.get("collected_at"):
            candidate = {**candidate, "collected_at": doc.get("collected_at")}
        return valid_newer_version(doc, candidate)

    newer = doc.get("newer_version")
    if not valid_hint(newer):
        doc["newer_version"] = None
    for related in doc.get("related_docs") or []:
        if isinstance(related, dict) and related.get("is_newer"):
            related["is_newer"] = valid_hint(related)
    return doc


def _matches_filter(value: str | None, filter_spec: str | None) -> bool:
    if not filter_spec:
        return True
    allowed = {part.strip() for part in filter_spec.split(",") if part.strip()}
    if not allowed:
        return True
    return (value or "") in allowed


def score_candidates(
    query_terms: list[str],
    inverted_rows: dict[str, dict[str, str]],
) -> list[dict]:
    """Aggregate BM25 postings across query terms and apply coverage + title match bonuses."""
    if not query_terms or not inverted_rows:
        return []

    bm25_scores: dict[str, float] = defaultdict(float)
    matched_terms: dict[str, list[str]] = defaultdict(list)
    title_hits: dict[str, int] = defaultdict(int)

    for term in query_terms:
        cols = inverted_rows.get(term)
        if not cols:
            continue
        for col_name, raw_val in cols.items():
            if not col_name.startswith("p:"):
                continue
            rk = col_name[2:]
            try:
                posting = json.loads(raw_val)
            except json.JSONDecodeError:
                continue
            bm25_scores[rk] += float(posting.get("s", 0.0))
            if term not in matched_terms[rk]:
                matched_terms[rk].append(term)
            if int(posting.get("ttf", 0)) > 0:
                title_hits[rk] += 1

    n_query = max(len(query_terms), 1)
    ranked: list[dict] = []
    for rk, base_bm25 in bm25_scores.items():
        hits = matched_terms[rk]
        coverage = len(hits) / n_query
        title_bonus = 0.25 * title_hits[rk]
        coverage_multiplier = 1.0 + 0.35 * coverage
        final_score = base_bm25 * coverage_multiplier + title_bonus
        ranked.append(
            {
                "row_key": rk,
                "score": round(final_score, 4),
                "matched_terms": hits,
                "title_hits": title_hits[rk],
                "score_detail": {
                    "bm25": round(base_bm25, 4),
                    "coverage": round(coverage, 4),
                    "title_hits": title_hits[rk],
                    "title_bonus": round(title_bonus, 4),
                    "bonus": 0.0,
                },
            }
        )

    ranked.sort(key=lambda item: (item["score"], len(item["matched_terms"])), reverse=True)
    return ranked


def build_snippet(body: str, summary: str, matched_terms: list[str], window: int = 220) -> str:
    """Return a readable excerpt centered near the first matched query term."""
    source = body or summary or ""
    if not source:
        return ""
    compact = re.sub(r"\s+", " ", source).strip()
    lower_compact = compact.lower()

    best_pos = -1
    for term in matched_terms:
        pos = lower_compact.find(term.lower())
        if pos != -1 and (best_pos == -1 or pos < best_pos):
            best_pos = pos

    if best_pos == -1:
        return compact[:window] + ("…" if len(compact) > window else "")

    start = max(0, best_pos - 60)
    end = min(len(compact), start + window)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(compact) else ""
    return f"{prefix}{compact[start:end]}{suffix}"


def _passes_common_filters(
    item: dict,
    *,
    site_id: str | None = None,
    dept_type: str | None = None,
    doc_type: str | None = None,
    doc_kind: str | None = None,
    year: int | None = None,
    opportunity_only: bool = False,
    attachments_only: bool = False,
) -> bool:
    if not _matches_filter(item.get("site_id"), site_id):
        return False
    if not _matches_filter(item.get("dept_type"), dept_type):
        return False
    if not _matches_filter(item.get("doc_type"), doc_type):
        return False
    if not _matches_filter(item.get("doc_kind"), doc_kind):
        return False
    if year is not None and item.get("doc_year") != int(year):
        return False
    if opportunity_only and not item.get("opportunity_relevant", True):
        return False
    if attachments_only and item.get("doc_type") == "html":
        return False
    return True


def _filter_and_rank_hits(
    raw_query: str,
    candidate_pairs: list[tuple[dict, dict, str]],
    *,
    site_id: str | None = None,
    dept_type: str | None = None,
    doc_type: str | None = None,
    doc_kind: str | None = None,
    year: int | None = None,
    opportunity_only: bool = False,
    attachments_only: bool = False,
    sort_by: str = "relevance",
    limit: int = 20,
) -> list[dict]:
    """Apply uniform metadata filters, exact/form bonuses, snippets, and ordering across backends."""
    matched_pairs: list[tuple[dict, str]] = []
    raw_lower = raw_query.lower()
    wants_year = bool(re.search(r"(?<!\d)20\d{2}(?!\d)", raw_query))
    ref_year = dt.date.today().year
    wants_file = any(
        k in raw_lower for k in ("下载", "附件", "表格", "申请表", "管理办法", "细则", "操作手册", "pdf", "doc")
    )
    wants_form = any(k in raw_lower for k in ("申请表", "登记表", "汇总表", "模板", "申报", "下载"))

    for cand, item, body_text in candidate_pairs:
        if not _passes_common_filters(
            item,
            site_id=site_id,
            dept_type=dept_type,
            doc_type=doc_type,
            doc_kind=doc_kind,
            year=year,
            opportunity_only=opportunity_only,
            attachments_only=attachments_only,
        ):
            continue

        bonus = 0.0
        if raw_lower in item["title"].lower() or raw_lower in item["url"].lower():
            bonus += 0.35
        if item["doc_type"] != "html" and wants_file:
            bonus += 0.25
        if item.get("doc_kind") == "form" and wants_form:
            bonus += 0.20
        if item["url"].endswith("/list.htm") and item["title"].strip() in {"所有公告", "通知公告", "文档下载", "资料下载"}:
            bonus -= 0.80

        recency_bonus = 0.0
        if sort_by == "relevance" and year is None and not wants_year:
            doc_year = item.get("doc_year")
            if isinstance(doc_year, int):
                age = ref_year - doc_year
                if age <= 0:
                    recency_bonus = 0.35
                elif age == 1:
                    recency_bonus = 0.20
                elif age == 2:
                    recency_bonus = 0.08
                elif age >= 6:
                    recency_bonus = -min(0.45, 0.08 * (age - 3))
        bonus += recency_bonus

        detail = dict(cand.get("score_detail") or {})
        detail["bonus"] = round(bonus, 4)
        detail["recency_bonus"] = round(recency_bonus, 4)
        item["score"] = round(float(cand["score"]) + bonus, 4)
        item["score_detail"] = detail
        item["matched_terms"] = cand["matched_terms"]
        item["snippet"] = build_snippet(body_text, item.get("summary", ""), cand["matched_terms"])
        matched_pairs.append((item, body_text))

    if sort_by == "newest":
        matched_pairs.sort(
            key=lambda pair: (
                pair[0].get("published_at") or (f"{pair[0]['doc_year']:04d}-00-00" if pair[0].get("doc_year") else ""),
                pair[0]["score"],
            ),
            reverse=True,
        )
    else:
        matched_pairs.sort(key=lambda pair: (pair[0]["score"], pair[0].get("doc_year") or 0), reverse=True)

    top_pairs = matched_pairs[:limit]
    for item, body_text in top_pairs:
        item.update(extract_doc_signals(item, body_text))
    return [item for item, _ in top_pairs]


class HBaseSearchEngine:
    """Query enriched USTC documents stored in HBase via Stargate REST gateway."""

    def __init__(self, hbase_rest_url: str | None = None, *, files_root: Path | None = None) -> None:
        url = hbase_rest_url or os.environ.get("HBASE_REST_URL", DEFAULT_HBASE_REST_URL)
        self.hbase = HBaseRestClient(base_url=url)
        self.files_root = files_root

    def health(self) -> bool:
        return self.hbase.health_check()

    def get_stats(self) -> dict:
        row = self.hbase.get_row("ustc_meta", "corpus_stats")
        if not row:
            return {
                "backend": "hbase",
                "doc_count": 0,
                "avgdl": 0.0,
                "term_count": 0,
                "run_id": "",
                "built_at": "",
                "site_counts": {},
                "doc_type_counts": {},
                "doc_kind_counts": {},
                "region_buckets": {},
            }
        return {
            "backend": "hbase",
            "doc_count": int(row.get("s:doc_count", 0)),
            "avgdl": float(row.get("s:avgdl", 0.0)),
            "term_count": int(row.get("s:term_count", 0)),
            "run_id": row.get("s:run_id", ""),
            "built_at": row.get("s:built_at", ""),
            "site_counts": _safe_json(row.get("s:site_counts"), {}),
            "doc_type_counts": _safe_json(row.get("s:doc_type_counts"), {}),
            "doc_kind_counts": _safe_json(row.get("s:doc_kind_counts"), {}),
            "region_buckets": _safe_json(row.get("s:region_buckets"), {}),
        }

    def get_document(self, key: str) -> dict | None:
        if "_" in key:
            row = self.hbase.get_row("ustc_docs", key)
            if row:
                return self._format_doc(key, row, include_body=True)

        if _DOC_ID_RE.match(key):
            site_ids = [s["id"] for s in load_sites_config()]
            candidate_rks = [make_row_key(sid, key) for sid in site_ids]
            rows = self.hbase.multi_get("ustc_docs", candidate_rks, chunk_size=40)
            for rk, cols in rows.items():
                if cols:
                    return self._format_doc(rk, cols, include_body=True)
        return None

    def get_documents(self, keys: list[str], *, include_body: bool = True) -> list[dict]:
        """Batch-fetch documents by row_key or doc_id while preserving requested order."""
        row_keys = [k for k in keys if "_" in k]
        doc_ids = [k for k in keys if _DOC_ID_RE.match(k)]

        fetched_by_key: dict[str, dict] = {}
        if row_keys:
            rows = self.hbase.multi_get("ustc_docs", row_keys, chunk_size=40)
            for rk, cols in rows.items():
                if cols:
                    doc = self._format_doc(rk, cols, include_body=include_body)
                    fetched_by_key[rk] = doc
                    fetched_by_key[doc["doc_id"]] = doc

        if doc_ids:
            site_ids = [s["id"] for s in load_sites_config()]
            probe_rks = [make_row_key(sid, did) for did in doc_ids if did not in fetched_by_key for sid in site_ids]
            if probe_rks:
                rows = self.hbase.multi_get("ustc_docs", probe_rks, chunk_size=50)
                for rk, cols in rows.items():
                    if cols:
                        doc = self._format_doc(rk, cols, include_body=include_body)
                        fetched_by_key[rk] = doc
                        fetched_by_key[doc["doc_id"]] = doc

        ordered: list[dict] = []
        seen: set[str] = set()
        for k in keys:
            doc = fetched_by_key.get(k)
            if doc and doc["doc_id"] not in seen:
                seen.add(doc["doc_id"])
                ordered.append(doc)
        return ordered

    def list_sources(self) -> list[dict]:
        stats = self.get_stats()
        site_counts = stats.get("site_counts") or {}
        built_at = stats.get("built_at") or ""
        sources: list[dict] = []
        configured_ids: set[str] = set()
        for cfg in load_sites_config():
            sid = cfg["id"]
            configured_ids.add(sid)
            sources.append(
                {
                    "site_id": sid,
                    "site_name": cfg["name"],
                    "dept_type": cfg["dept_type"],
                    "opportunity_relevant": bool(cfg.get("opportunity_relevant", True)),
                    "priority": int(cfg.get("priority", 2)),
                    "seed_urls": list(cfg.get("seed_urls") or []),
                    "total_docs": int(site_counts.get(sid, 0)),
                    "attachment_docs": None,
                    "latest_collected_at": built_at,
                }
            )
        extra_ids = sorted(
            (sid for sid in site_counts if sid not in configured_ids and int(site_counts.get(sid, 0)) > 0),
            key=lambda sid: (-int(site_counts.get(sid, 0)), sid),
        )
        for sid in extra_ids:
            meta = _EXTRA_SITE_META.get(sid)
            sources.append(
                {
                    "site_id": sid,
                    "site_name": meta[0] if meta else sid,
                    "dept_type": meta[1] if meta else "admin",
                    "opportunity_relevant": meta[2] if meta else True,
                    "priority": 1,
                    "seed_urls": list(meta[3]) if meta else [],
                    "total_docs": int(site_counts.get(sid, 0)),
                    "attachment_docs": None,
                    "latest_collected_at": built_at,
                }
            )
        return sources

    def search(
        self,
        query: str,
        *,
        site_id: str | None = None,
        dept_type: str | None = None,
        doc_type: str | None = None,
        doc_kind: str | None = None,
        year: int | None = None,
        opportunity_only: bool = False,
        attachments_only: bool = False,
        sort_by: str = "relevance",
        limit: int = 20,
    ) -> dict:
        raw_query = query.strip()
        if not raw_query:
            return {"backend": "hbase", "query": raw_query, "terms": [], "total_candidates": 0, "hits": []}

        query_terms = list(dict.fromkeys(tokenize_text(raw_query, for_query=True)))
        if not query_terms:
            return {"backend": "hbase", "query": raw_query, "terms": [], "total_candidates": 0, "hits": []}

        inverted_rows = self.hbase.multi_get("ustc_inverted_index", query_terms)
        candidates = score_candidates(query_terms, inverted_rows)
        if not candidates:
            return {"backend": "hbase", "query": raw_query, "terms": query_terms, "total_candidates": 0, "hits": []}

        # Metadata filters, newest ordering, and final score bonuses can promote
        # any candidate. The REST client batches multigets, so fetch the complete
        # match set before applying the result limit.
        doc_rows = self.hbase.multi_get("ustc_docs", [c["row_key"] for c in candidates])

        pairs: list[tuple[dict, dict, str]] = []
        for cand in candidates:
            rk = cand["row_key"]
            cols = doc_rows.get(rk)
            if not cols:
                continue
            item = self._format_doc(rk, cols, include_body=False)
            pairs.append((cand, item, cols.get("content:body", "")))

        hits = _filter_and_rank_hits(
            raw_query,
            pairs,
            site_id=site_id,
            dept_type=dept_type,
            doc_type=doc_type,
            doc_kind=doc_kind,
            year=year,
            opportunity_only=opportunity_only,
            attachments_only=attachments_only,
            sort_by=sort_by,
            limit=limit,
        )
        return {
            "backend": "hbase",
            "query": raw_query,
            "terms": query_terms,
            "total_candidates": len(candidates),
            "hits": hits,
        }

    def feed(
        self,
        topic: str = "all",
        *,
        site_id: str | None = None,
        dept_type: str | None = None,
        doc_type: str | None = None,
        doc_kind: str | None = None,
        year: int | None = None,
        opportunity_only: bool = False,
        attachments_only: bool = False,
        sort_by: str = "newest",
        limit: int = 20,
    ) -> dict:
        topic_cfg = _resolve_feed_topic(topic)
        effective_kind = doc_kind or topic_cfg.get("default_doc_kind")
        effective_opp = opportunity_only or bool(topic_cfg.get("force_opportunity", False))

        search_res = self.search(
            topic_cfg["query"],
            site_id=site_id,
            dept_type=dept_type,
            doc_type=doc_type,
            doc_kind=effective_kind,
            year=year,
            opportunity_only=effective_opp,
            attachments_only=attachments_only,
            sort_by=sort_by,
            limit=max(limit * 4, 80),
        )
        filtered: list[dict] = []
        seen_titles: set[str] = set()
        for hit in search_res.get("hits", []):
            if is_navigation_doc(hit):
                continue
            title = hit.get("title") or ""
            if topic in {"opportunity", "deadlines", "forms", "all"} and _is_procurement_doc(title):
                continue
            if topic == "deadlines" and _is_non_actionable_award_news(title):
                continue
            if topic_cfg.get("require_deadline") and not hit.get("has_deadline"):
                continue
            if topic_cfg.get("require_form") and not hit.get("has_form"):
                continue
            tkey = _dedup_feed_title_key(title)
            if tkey:
                if tkey in seen_titles:
                    continue
                seen_titles.add(tkey)
            filtered.append(hit)
        return {
            "backend": "hbase",
            "topic": topic,
            "topic_label": topic_cfg["label"],
            "total_candidates": len(filtered),
            "hits": filtered[:limit],
        }

    def _format_doc(self, row_key: str, cols: dict[str, str], *, include_body: bool) -> dict:
        doc_id = cols.get("meta:doc_id", "")
        site_id = cols.get("meta:site_id", "")
        doc_type = cols.get("meta:doc_type", "html")
        title = cols.get("meta:title", "")
        url = cols.get("meta:url", "")
        published_at = cols.get("meta:published_at") or None

        raw_year = cols.get("meta:doc_year")
        doc_year = int(raw_year) if raw_year and raw_year.isdigit() else extract_doc_year(published_at, title, url)
        doc_kind = cols.get("meta:doc_kind") or classify_doc_kind(
            title, url, doc_type, cols.get("content:body", ""), cols.get("meta:section")
        )
        has_local_raw = cols.get("meta:has_local_file")
        if has_local_raw in ("true", "false"):
            has_local = has_local_raw == "true"
        else:
            has_local = resolve_local_file(site_id, doc_id, doc_type, files_root=self.files_root) is not None

        data = {
            "row_key": row_key,
            "doc_id": doc_id,
            "url": url,
            "canonical_url": cols.get("meta:canonical_url", ""),
            "parent_page_url": cols.get("meta:parent_page_url") or None,
            "site_id": site_id,
            "site_name": cols.get("meta:site_name", ""),
            "dept_type": cols.get("meta:dept_type", ""),
            "section": cols.get("meta:section") or None,
            "doc_type": doc_type,
            "doc_kind": doc_kind,
            "doc_year": doc_year,
            "title": title,
            "published_at": published_at,
            "collected_at": cols.get("meta:collected_at", ""),
            "file_size": int(cols.get("meta:file_size") or 0),
            "parse_status": cols.get("meta:parse_status", "complete"),
            "parse_note": cols.get("meta:parse_note") or None,
            "opportunity_relevant": cols.get("meta:opportunity_relevant", "true") == "true",
            "access_note": cols.get("meta:access_note") or None,
            "has_local_file": has_local,
            "keywords": _safe_json(cols.get("meta:keywords"), []),
            "parent_doc": _safe_json(cols.get("meta:parent_doc"), None),
            "child_attachments": _safe_json(cols.get("meta:child_attachments"), []),
            "sibling_attachments": _safe_json(cols.get("meta:sibling_attachments"), []),
            "related_docs": _safe_json(cols.get("meta:related_docs"), []),
            "newer_version": _safe_json(cols.get("meta:newer_version"), None),
            "summary": cols.get("content:summary", ""),
        }
        if include_body:
            data["content_text"] = cols.get("content:body", "")
        return _validate_cached_version_hints(data)


class SQLiteSearchEngine:
    """Zero-JVM SQLite FTS5 search engine backed by the exported corpus snapshot."""

    def __init__(self, db_path: Path | None = None, *, files_root: Path | None = None) -> None:
        env_path = os.environ.get("USTC_SQLITE_PATH")
        self.db_path = Path(db_path) if db_path else (Path(env_path) if env_path else DEFAULT_SQLITE_PATH)
        self.files_root = files_root

    def health(self) -> bool:
        return self.db_path.is_file()

    def _connect(self) -> sqlite3.Connection:
        if not self.db_path.is_file():
            raise FileNotFoundError(f"SQLite index not found: {self.db_path}")
        conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def get_stats(self) -> dict:
        if not self.health():
            return {
                "backend": "sqlite",
                "doc_count": 0,
                "avgdl": 0.0,
                "term_count": 0,
                "run_id": "",
                "built_at": "",
                "site_counts": {},
                "doc_type_counts": {},
                "doc_kind_counts": {},
            }
        conn = self._connect()
        try:
            meta = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM corpus_meta").fetchall()}
            doc_count = int(meta.get("doc_count") or conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0])
            return {
                "backend": "sqlite",
                "doc_count": doc_count,
                "avgdl": 0.0,
                "term_count": 0,
                "run_id": meta.get("run_id", "sqlite_snapshot"),
                "built_at": meta.get("built_at", ""),
                "site_counts": _safe_json(meta.get("site_counts"), {}),
                "doc_type_counts": _safe_json(meta.get("doc_type_counts"), {}),
                "doc_kind_counts": _safe_json(meta.get("doc_kind_counts"), {}),
                "region_buckets": {},
            }
        finally:
            conn.close()

    def get_document(self, key: str) -> dict | None:
        if not self.health():
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM docs WHERE row_key = ? OR doc_id = ? LIMIT 1",
                (key, key),
            ).fetchone()
            return self._row_to_doc(row, include_body=True) if row else None
        finally:
            conn.close()

    def get_documents(self, keys: list[str], *, include_body: bool = True) -> list[dict]:
        clean = [k for k in keys if k]
        if not clean or not self.health():
            return []
        conn = self._connect()
        try:
            placeholders = ",".join("?" for _ in clean)
            rows = conn.execute(
                f"SELECT * FROM docs WHERE row_key IN ({placeholders}) OR doc_id IN ({placeholders})",
                (*clean, *clean),
            ).fetchall()
            by_key: dict[str, dict] = {}
            for r in rows:
                doc = self._row_to_doc(r, include_body=include_body)
                by_key[doc["row_key"]] = doc
                by_key[doc["doc_id"]] = doc

            ordered: list[dict] = []
            seen: set[str] = set()
            for k in clean:
                doc = by_key.get(k)
                if doc and doc["doc_id"] not in seen:
                    seen.add(doc["doc_id"])
                    ordered.append(doc)
            return ordered
        finally:
            conn.close()

    def list_sources(self) -> list[dict]:
        per_site: dict[str, dict] = {}
        if self.health():
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT site_id,
                           COUNT(*) AS total_docs,
                           SUM(CASE WHEN doc_type <> 'html' THEN 1 ELSE 0 END) AS attachment_docs,
                           MAX(collected_at) AS latest_collected_at,
                           MAX(site_name) AS site_name,
                           MAX(dept_type) AS dept_type,
                           MAX(opportunity_relevant) AS opportunity_relevant,
                           MIN(url) AS sample_url
                    FROM docs
                    GROUP BY site_id
                    """
                ).fetchall()
                for r in rows:
                    per_site[r["site_id"]] = {
                        "total_docs": int(r["total_docs"]),
                        "attachment_docs": int(r["attachment_docs"] or 0),
                        "latest_collected_at": r["latest_collected_at"] or "",
                        "site_name": r["site_name"] or r["site_id"],
                        "dept_type": r["dept_type"] or "admin",
                        "opportunity_relevant": bool(r["opportunity_relevant"]),
                        "sample_url": r["sample_url"] or "",
                    }
            finally:
                conn.close()

        sources: list[dict] = []
        configured_ids: set[str] = set()
        for cfg in load_sites_config():
            sid = cfg["id"]
            configured_ids.add(sid)
            info = per_site.get(sid, {})
            sources.append(
                {
                    "site_id": sid,
                    "site_name": cfg["name"],
                    "dept_type": cfg["dept_type"],
                    "opportunity_relevant": bool(cfg.get("opportunity_relevant", True)),
                    "priority": int(cfg.get("priority", 2)),
                    "seed_urls": list(cfg.get("seed_urls") or []),
                    "total_docs": info.get("total_docs", 0),
                    "attachment_docs": info.get("attachment_docs", 0),
                    "latest_collected_at": info.get("latest_collected_at", ""),
                }
            )
        extra_items = sorted(
            ((sid, info) for sid, info in per_site.items() if sid not in configured_ids),
            key=lambda kv: (-kv[1]["total_docs"], kv[0]),
        )
        for sid, info in extra_items:
            meta = _EXTRA_SITE_META.get(sid)
            sources.append(
                {
                    "site_id": sid,
                    "site_name": info["site_name"] or (meta[0] if meta else sid),
                    "dept_type": info["dept_type"] or (meta[1] if meta else "admin"),
                    "opportunity_relevant": info["opportunity_relevant"],
                    "priority": 1,
                    "seed_urls": list(meta[3]) if meta else ([info["sample_url"]] if info["sample_url"] else []),
                    "total_docs": info["total_docs"],
                    "attachment_docs": info["attachment_docs"],
                    "latest_collected_at": info["latest_collected_at"],
                }
            )
        return sources

    def search(
        self,
        query: str,
        *,
        site_id: str | None = None,
        dept_type: str | None = None,
        doc_type: str | None = None,
        doc_kind: str | None = None,
        year: int | None = None,
        opportunity_only: bool = False,
        attachments_only: bool = False,
        sort_by: str = "relevance",
        limit: int = 20,
    ) -> dict:
        raw_query = query.strip()
        if not raw_query or not self.health():
            return {"backend": "sqlite", "query": raw_query, "terms": [], "total_candidates": 0, "hits": []}

        query_terms = list(dict.fromkeys(tokenize_text(raw_query, for_query=True)))
        if not query_terms:
            return {"backend": "sqlite", "query": raw_query, "terms": [], "total_candidates": 0, "hits": []}

        fts_expr = " OR ".join(f'"{t}"' for t in query_terms)
        conn = self._connect()
        try:
            total_row = conn.execute(
                "SELECT COUNT(*) FROM docs_fts WHERE docs_fts MATCH ?",
                (fts_expr,),
            ).fetchone()
            total_candidates = int(total_row[0]) if total_row else 0
            if total_candidates == 0:
                return {"backend": "sqlite", "query": raw_query, "terms": query_terms, "total_candidates": 0, "hits": []}

            rows = conn.execute(
                f"""
                SELECT d.*, bm25(docs_fts, {FTS_BM25_WEIGHTS_SQL}) AS rank_score
                FROM docs_fts
                JOIN docs d ON d.doc_id = docs_fts.doc_id
                WHERE docs_fts MATCH ?
                ORDER BY rank_score
                """,
                # Keep all matches for metadata filtering and final reranking;
                # a relevance cutoff here also breaks sort_by="newest".
                (fts_expr,),
            ).fetchall()
        finally:
            conn.close()

        pairs: list[tuple[dict, dict, str]] = []
        n_q = max(len(query_terms), 1)
        for row in rows:
            item = self._row_to_doc(row, include_body=False)
            body = row["content_text"] or ""
            lower_title = item["title"].lower()
            lower_all = f"{lower_title}\n{body.lower()}"
            matched = [t for t in query_terms if t.lower() in lower_all]
            title_hits = sum(1 for t in query_terms if t.lower() in lower_title)
            base_bm25 = max(0.0, -float(row["rank_score"]))
            coverage = len(matched) / n_q
            title_bonus = 0.25 * title_hits
            score = base_bm25 * (1.0 + 0.35 * coverage) + title_bonus
            cand = {
                "row_key": item["row_key"],
                "score": round(score, 4),
                "matched_terms": matched,
                "score_detail": {
                    "bm25": round(base_bm25, 4),
                    "coverage": round(coverage, 4),
                    "title_hits": title_hits,
                    "title_bonus": round(title_bonus, 4),
                    "bonus": 0.0,
                },
            }
            pairs.append((cand, item, body))

        hits = _filter_and_rank_hits(
            raw_query,
            pairs,
            site_id=site_id,
            dept_type=dept_type,
            doc_type=doc_type,
            doc_kind=doc_kind,
            year=year,
            opportunity_only=opportunity_only,
            attachments_only=attachments_only,
            sort_by=sort_by,
            limit=limit,
        )
        return {
            "backend": "sqlite",
            "query": raw_query,
            "terms": query_terms,
            "total_candidates": total_candidates,
            "hits": hits,
        }

    def feed(
        self,
        topic: str = "all",
        *,
        site_id: str | None = None,
        dept_type: str | None = None,
        doc_type: str | None = None,
        doc_kind: str | None = None,
        year: int | None = None,
        opportunity_only: bool = False,
        attachments_only: bool = False,
        sort_by: str = "newest",
        limit: int = 20,
    ) -> dict:
        topic_cfg = _resolve_feed_topic(topic)
        if not self.health():
            return {
                "backend": "sqlite",
                "topic": topic,
                "topic_label": topic_cfg["label"],
                "total_candidates": 0,
                "hits": [],
            }

        effective_kind = doc_kind or topic_cfg.get("default_doc_kind")
        effective_opp = opportunity_only or bool(topic_cfg.get("force_opportunity", False))
        topic_terms = list(dict.fromkeys(tokenize_text(topic_cfg["query"], for_query=True)))

        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM docs").fetchall()
        finally:
            conn.close()

        matched: list[tuple[tuple[Any, ...], Any]] = []
        for row in rows:
            raw_item_probe = {
                "url": row["url"],
                "title": row["title"],
                "site_id": row["site_id"],
                "site_name": row["site_name"],
                "dept_type": row["dept_type"],
                "doc_type": row["doc_type"],
                "doc_kind": row["doc_kind"] or classify_doc_kind(row["title"], row["url"], row["doc_type"]),
                "doc_year": row["doc_year"],
                "opportunity_relevant": bool(row["opportunity_relevant"]),
            }
            if is_navigation_doc(raw_item_probe):
                continue
            title = raw_item_probe["title"] or ""
            if topic in {"opportunity", "deadlines", "forms", "all"} and _is_procurement_doc(title):
                continue
            if topic == "deadlines" and _is_non_actionable_award_news(title):
                continue
            if not _passes_common_filters(
                raw_item_probe,
                site_id=site_id,
                dept_type=dept_type,
                doc_type=doc_type,
                doc_kind=effective_kind,
                year=year,
                opportunity_only=effective_opp,
                attachments_only=attachments_only,
            ):
                continue

            body_text = row["content_text"] or ""
            if topic_cfg.get("require_deadline") and not extract_deadline_snippets(body_text, limit=1):
                continue
            if topic_cfg.get("require_form"):
                raw_kind = raw_item_probe["doc_kind"]
                if raw_kind != "form":
                    child_raw = row["child_attachments_json"] or ""
                    sibling_raw = row["sibling_attachments_json"] or ""
                    atts = [
                        *(_safe_json(child_raw, []) if child_raw not in ("", "[]") else []),
                        *(_safe_json(sibling_raw, []) if sibling_raw not in ("", "[]") else []),
                    ]
                    if not has_form_signal(raw_kind, atts):
                        continue

            collected_str = row["collected_at"] or ""
            collected_date = collected_str[:10]
            collected_year = int(collected_date[:4]) if len(collected_date) >= 4 and collected_date[:4].isdigit() else 9999
            pub_at = row["published_at"] or ""
            # Ignore future contract/agreement expiry dates misparsed as publication dates.
            valid_pub = pub_at if (len(pub_at) == 10 and (not collected_date or pub_at <= collected_date)) else ""
            raw_year = row["doc_year"]
            valid_year = raw_year if (raw_year is not None and int(raw_year) <= collected_year) else None
            date_key = valid_pub or (f"{valid_year:04d}-00-00" if valid_year else "")
            has_body = 1 if body_text.strip() else 0

            if sort_by == "relevance":
                lower_all = f"{row['title']}\n{body_text[:600]}".lower()
                term_hits = sum(1 for t in topic_terms if t.lower() in lower_all)
                sort_key = (
                    has_body,
                    term_hits,
                    date_key,
                    collected_str,
                )
            else:
                sort_key = (
                    has_body,
                    date_key,
                    collected_str,
                )
            matched.append((sort_key, row))

        matched.sort(key=lambda entry: entry[0], reverse=True)
        unique_rows: list[Any] = []
        seen_titles: set[str] = set()
        for _, row in matched:
            tkey = _dedup_feed_title_key(row["title"] or "")
            if tkey:
                if tkey in seen_titles:
                    continue
                seen_titles.add(tkey)
            unique_rows.append(row)

        hits: list[dict] = []
        for row in unique_rows[:limit]:
            item = self._row_to_doc(row, include_body=False)
            body_text = row["content_text"] or ""
            item.update(extract_doc_signals(item, body_text))
            item["snippet"] = build_snippet(body_text, item.get("summary", ""), topic_terms)
            hits.append(item)

        return {
            "backend": "sqlite",
            "topic": topic,
            "topic_label": topic_cfg["label"],
            "total_candidates": len(unique_rows),
            "hits": hits,
        }

    def _row_to_doc(self, row: sqlite3.Row, *, include_body: bool) -> dict:
        keys = set(row.keys())
        has_local = (
            bool(row["has_local_file"])
            if "has_local_file" in keys
            else resolve_local_file(row["site_id"], row["doc_id"], row["doc_type"], files_root=self.files_root)
            is not None
        )
        data = {
            "row_key": row["row_key"],
            "doc_id": row["doc_id"],
            "url": row["url"],
            "canonical_url": row["canonical_url"],
            "parent_page_url": row["parent_page_url"],
            "site_id": row["site_id"],
            "site_name": row["site_name"],
            "dept_type": row["dept_type"],
            "section": row["section"],
            "doc_type": row["doc_type"],
            "doc_kind": row["doc_kind"]
            if "doc_kind" in keys and row["doc_kind"]
            else classify_doc_kind(row["title"], row["url"], row["doc_type"], row["content_text"], row["section"]),
            "doc_year": row["doc_year"]
            if "doc_year" in keys and row["doc_year"] is not None
            else extract_doc_year(row["published_at"], row["title"], row["url"]),
            "title": row["title"],
            "published_at": row["published_at"],
            "collected_at": row["collected_at"],
            "file_size": int(row["file_size"]) if "file_size" in keys else 0,
            "parse_status": row["parse_status"],
            "parse_note": row["parse_note"],
            "opportunity_relevant": bool(row["opportunity_relevant"]) if "opportunity_relevant" in keys else True,
            "access_note": row["access_note"],
            "has_local_file": has_local,
            "keywords": _safe_json(row["keywords_json"], []) if "keywords_json" in keys else [],
            "parent_doc": _safe_json(row["parent_doc_json"], None) if "parent_doc_json" in keys else None,
            "child_attachments": _safe_json(row["child_attachments_json"], [])
            if "child_attachments_json" in keys
            else [],
            "sibling_attachments": _safe_json(row["sibling_attachments_json"], [])
            if "sibling_attachments_json" in keys
            else [],
            "related_docs": _safe_json(row["related_docs_json"], []) if "related_docs_json" in keys else [],
            "newer_version": _safe_json(row["newer_version_json"], None) if "newer_version_json" in keys else None,
            "summary": row["summary"] or "",
        }
        if include_body:
            data["content_text"] = row["content_text"] or ""
        return _validate_cached_version_hints(data)


class HybridSearchEngine:
    """Agent-Reach-style backend chain: prefer live HBase REST cluster, degrade cleanly to SQLite FTS5."""

    def __init__(
        self,
        hbase_rest_url: str | None = None,
        sqlite_path: Path | None = None,
        *,
        files_root: Path | None = None,
        health_ttl_sec: float = 15.0,
    ) -> None:
        self.hbase_engine = HBaseSearchEngine(hbase_rest_url=hbase_rest_url, files_root=files_root)
        self.sqlite_engine = SQLiteSearchEngine(db_path=sqlite_path, files_root=files_root)
        self.hbase = self.hbase_engine.hbase
        self._health_ttl_sec = health_ttl_sec
        self._last_hbase_check: float = 0.0
        self._hbase_online: bool = False

    def is_hbase_online(self, *, force: bool = False) -> bool:
        now = time.monotonic()
        if force or (now - self._last_hbase_check) >= self._health_ttl_sec:
            self._hbase_online = self.hbase_engine.health()
            self._last_hbase_check = now
        return self._hbase_online

    def resolve_backend(self, backend: str = "auto") -> str:
        if backend == "sqlite":
            if not self.sqlite_engine.health():
                raise RuntimeError("SQLite fallback index is unavailable")
            return "sqlite"
        if backend == "hbase":
            if not self.is_hbase_online(force=True):
                raise RuntimeError("HBase REST gateway is offline")
            return "hbase"
        if self.is_hbase_online():
            return "hbase"
        if self.sqlite_engine.health():
            return "sqlite"
        raise RuntimeError("Neither HBase REST nor SQLite FTS5 index is available")

    def get_status(self) -> dict:
        hbase_up = self.is_hbase_online(force=True)
        sqlite_up = self.sqlite_engine.health()
        active = "hbase" if hbase_up else ("sqlite" if sqlite_up else "unavailable")
        return {
            "ok": hbase_up or sqlite_up,
            "active_backend": active,
            "hbase_online": hbase_up,
            "sqlite_available": sqlite_up,
            "hbase_rest": self.hbase.base_url,
            "sqlite_path": str(self.sqlite_engine.db_path),
            "llm_configured": bool(os.environ.get("USTC_LLM_API_KEY", "").strip()),
        }

    def _run_with_fallback(self, backend: str, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        chosen = self.resolve_backend(backend)
        if chosen == "hbase":
            try:
                return getattr(self.hbase_engine, fn_name)(*args, **kwargs)
            except httpx.HTTPError:
                self._hbase_online = False
                self._last_hbase_check = time.monotonic()
                if backend == "auto" and self.sqlite_engine.health():
                    return getattr(self.sqlite_engine, fn_name)(*args, **kwargs)
                raise
        return getattr(self.sqlite_engine, fn_name)(*args, **kwargs)

    def get_stats(self, *, backend: str = "auto") -> dict:
        return self._run_with_fallback(backend, "get_stats")

    def list_sources(self, *, backend: str = "auto") -> list[dict]:
        chosen = self.resolve_backend(backend)
        if chosen == "hbase":
            try:
                sources = self.hbase_engine.list_sources()
                # Enrich missing attachment counts from SQLite catalog when available without hiding HBase totals.
                if self.sqlite_engine.health():
                    sql_by_id = {s["site_id"]: s for s in self.sqlite_engine.list_sources()}
                    for src in sources:
                        sql_src = sql_by_id.get(src["site_id"])
                        if sql_src and src.get("attachment_docs") is None:
                            src["attachment_docs"] = sql_src.get("attachment_docs")
                return sources
            except httpx.HTTPError:
                self._hbase_online = False
                if backend == "auto" and self.sqlite_engine.health():
                    return self.sqlite_engine.list_sources()
                raise
        return self.sqlite_engine.list_sources()

    def search(self, query: str, *, backend: str = "auto", **kwargs: Any) -> dict:
        return self._run_with_fallback(backend, "search", query, **kwargs)

    def feed(self, topic: str = "all", *, backend: str = "auto", **kwargs: Any) -> dict:
        if backend == "sqlite":
            if not self.sqlite_engine.health():
                raise RuntimeError("SQLite fallback index is unavailable")
            return self.sqlite_engine.feed(topic, **kwargs)
        if backend == "hbase":
            if not self.is_hbase_online(force=True):
                raise RuntimeError("HBase REST gateway is offline")
            return self.hbase_engine.feed(topic, **kwargs)
        if self.sqlite_engine.health():
            return self.sqlite_engine.feed(topic, **kwargs)
        if self.is_hbase_online():
            return self.hbase_engine.feed(topic, **kwargs)
        raise RuntimeError("Neither SQLite FTS5 index nor HBase REST is available")

    def get_document(self, key: str, *, backend: str = "auto") -> dict | None:
        return self._run_with_fallback(backend, "get_document", key)

    def get_documents(self, keys: list[str], *, include_body: bool = True, backend: str = "auto") -> list[dict]:
        return self._run_with_fallback(backend, "get_documents", keys, include_body=include_body)
