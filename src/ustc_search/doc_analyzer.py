"""Single-document structured speed-reading analysis and scoped verbatim Q&A."""

from __future__ import annotations

import re
import time

from ustc_search.enrichment import DOC_KIND_LABELS, classify_doc_kind
from ustc_search.synthesizer import (
    _DEADLINE_KEYWORDS,
    _DEADLINE_LINE_RE,
    _EMAIL_RE,
    _PHONE_RE,
    _build_citation_record,
    _call_ustc_llm,
    _collect_newer_alerts,
    _collect_related_forms,
    _extract_candidate_chunks,
    _score_chunk,
)
from ustc_search.tokenizer import tokenize_text

_CLAUSE_BUCKETS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("eligibility", "对象与条件", ("对象", "条件", "面向", "年级", "资格", "范围", "适用于", "推免", "申请人")),
    ("timeline", "时间与节点", ("截止", "报名", "时间", "日期", "申报", "公示", "评选", "安排")),
    ("materials", "材料与流程", ("提交", "申请表", "材料", "附件", "流程", "方式", "报送", "审核", "审批", "签字", "盖章")),
    ("standards", "标准与要求", ("学分", "课程", "必修", "选修", "标准", "资助", "名额", "额度", "成绩", "考核", "绩点", "学位")),
    ("notes", "注意事项", ("注意", "咨询", "联系", "解释", "未尽事宜", "不得", "逾期", "违规")),
)

_SUGGESTED_QUESTIONS_BY_KIND: dict[str, tuple[str, str, str]] = {
    "notice": (
        "面向哪些对象或需要满足什么申请条件？",
        "报名或提交材料的截止时间与方式是什么？",
        "需要提交哪些表格或配套材料？",
    ),
    "policy": (
        "该制度适用于哪些对象与基本条件？",
        "具体的评选或认定标准有哪些？",
        "办理或审批流程是怎么规定的？",
    ),
    "curriculum": (
        "总学分与毕业修读要求是什么？",
        "核心必修课和专业选修模块有哪些安排？",
        "有哪些选课或修读年限方面的注意事项？",
    ),
    "form": (
        "这份表格用于什么业务场景，谁需要填写？",
        "填写和签字盖章后提交到哪里，截止时间是什么？",
        "随表还需附带哪些证明材料？",
    ),
    "guide": (
        "办理该事项需要满足什么前提条件？",
        "具体操作或办理步骤分为哪几步？",
        "遇到问题可以联系哪个部门或邮箱电话？",
    ),
    "general": (
        "这篇文档的核心内容与适用对象是什么？",
        "文档中提到了哪些关键时间节点或具体要求？",
        "是否有需要配合下载的表格、附件或联系方式？",
    ),
}


def _normalize_body(doc: dict) -> str:
    return (doc.get("content_text") or "").replace("\r\n", "\n")


def _status_note_for_doc(doc: dict, body: str) -> str | None:
    if body.strip():
        return None
    status = doc.get("parse_status") or "metadata_only"
    if status == "unreadable_scan":
        return "当前文件为扫描版 PDF，未提取出可检索正文，建议直接切换到「PDF 原件」或下载原件查看。"
    if status == "js_only":
        return "该校内网页正文依赖前端脚本动态加载，暂未采集到纯文本，建议点击「查看官网」阅读原文。"
    return "当前文档暂未提取到正文内容（仅含标题与来源信息），建议下载原件或前往官网核对。"


def _align_chunk_offsets(body: str, c_start: int, c_end: int, quote: str) -> tuple[int, int] | None:
    if body[c_start:c_end] == quote:
        return c_start, c_end
    search_lo = max(0, c_start - 16)
    search_hi = min(len(body), c_end + 32)
    found = body.find(quote, search_lo, search_hi)
    if found >= 0:
        return found, found + len(quote)
    return None


def _extract_located_deadlines(body: str, *, limit: int = 6) -> list[dict]:
    if not body or limit <= 0 or not any(kw in body for kw in _DEADLINE_KEYWORDS):
        return []
    trim_chars = " \t\n\r，,：:;"
    out: list[dict] = []
    seen: set[str] = set()
    for m in _DEADLINE_LINE_RE.finditer(body):
        prefix = body[max(0, m.start() - 24) : m.start()]
        sep = max(prefix.rfind("。"), prefix.rfind("\n"), prefix.rfind("；"), prefix.rfind(";"))
        if sep >= 0:
            prefix = prefix[sep + 1 :]
        raw_start = m.start() - len(prefix)
        raw_end = m.end()
        raw_slice = body[raw_start:raw_end]
        left_trimmed = raw_slice.lstrip(trim_chars)
        lead_ws = len(raw_slice) - len(left_trimmed)
        right_trimmed = left_trimmed.rstrip(trim_chars)
        if not right_trimmed:
            continue
        c_start = raw_start + lead_ws
        c_end = c_start + len(right_trimmed)
        normalized_text = re.sub(r"\s+", " ", right_trimmed)
        if len(normalized_text) < 8 or normalized_text in seen:
            continue
        seen.add(normalized_text)
        out.append(
            {
                "text": normalized_text,
                "quote": right_trimmed,
                "paragraph_index": body[:c_start].count("\n"),
                "char_start": c_start,
                "char_end": c_end,
            }
        )
        if len(out) >= limit:
            break
    return out


def _extract_located_contacts(body: str, *, limit: int = 6) -> list[dict]:
    if not body or limit <= 0:
        return []
    candidates: list[dict] = []
    seen: set[str] = set()
    for kind, pattern in (("email", _EMAIL_RE), ("phone", _PHONE_RE)):
        for m in pattern.finditer(body):
            text = m.group(0).strip()
            if not text or text in seen:
                continue
            seen.add(text)
            c_start = m.start()
            candidates.append(
                {
                    "text": text,
                    "kind": kind,
                    "paragraph_index": body[:c_start].count("\n"),
                    "char_start": c_start,
                    "char_end": m.end(),
                }
            )
    candidates.sort(key=lambda item: item["char_start"])
    return candidates[:limit]


def _select_key_clauses(body: str) -> list[dict]:
    if not body.strip():
        return []

    scored_chunks: list[dict] = []
    for p_idx, c_start, c_end, quote in _extract_candidate_chunks(body):
        aligned = _align_chunk_offsets(body, c_start, c_end, quote)
        if aligned is None:
            continue
        exact_start, exact_end = aligned

        best_bucket = "summary"
        best_label = "正文摘录"
        best_bucket_score = 0.0
        matched_bucket_count = 0

        for bucket_id, label, keywords in _CLAUSE_BUCKETS:
            hits = sum(1 for kw in keywords if kw in quote)
            score = float(hits)
            if bucket_id == "timeline" and _DEADLINE_LINE_RE.search(quote):
                score += 1.5
            if score > 0.0:
                matched_bucket_count += 1
            if score > best_bucket_score:
                best_bucket_score = score
                best_bucket = bucket_id
                best_label = label

        length_bonus = 0.25 if 24 <= len(quote) <= 220 else 0.0
        total_score = best_bucket_score + matched_bucket_count * 0.15 + length_bonus
        scored_chunks.append(
            {
                "category": best_bucket,
                "label": best_label,
                "quote": quote,
                "paragraph_index": p_idx,
                "char_start": exact_start,
                "char_end": exact_end,
                "bucket_score": best_bucket_score,
                "total_score": round(total_score, 4),
            }
        )

    if not scored_chunks:
        return []

    chosen: list[dict] = []
    seen_starts: set[int] = set()

    # First pass: keep top representative clause per structured bucket for breadth.
    for bucket_id, _, _ in _CLAUSE_BUCKETS:
        bucket_items = [c for c in scored_chunks if c["category"] == bucket_id and c["bucket_score"] > 0]
        if not bucket_items:
            continue
        top_item = max(bucket_items, key=lambda c: c["total_score"])
        if top_item["char_start"] not in seen_starts:
            seen_starts.add(top_item["char_start"])
            chosen.append(top_item)
        if len(chosen) >= 5:
            break

    # Second pass: pad up to 3-5 clauses by score, preferring matched chunks first.
    target_min = min(3, len(scored_chunks))
    target_max = min(5, len(scored_chunks))
    remaining = sorted(scored_chunks, key=lambda c: (c["bucket_score"] > 0, c["total_score"]), reverse=True)
    for item in remaining:
        if item["char_start"] in seen_starts:
            continue
        if len(chosen) >= target_min and (len(chosen) >= target_max or item["bucket_score"] <= 0):
            break
        seen_starts.add(item["char_start"])
        chosen.append(item)

    chosen.sort(key=lambda c: (c["paragraph_index"], c["char_start"]))
    return [
        {
            "index": idx,
            "category": item["category"],
            "label": item["label"],
            "quote": item["quote"],
            "paragraph_index": item["paragraph_index"],
            "char_start": item["char_start"],
            "char_end": item["char_end"],
        }
        for idx, item in enumerate(chosen, start=1)
    ]


def _build_overview(
    doc: dict,
    doc_kind_label: str,
    status_note: str | None,
    deadlines: list[dict],
    forms: list[dict],
    key_clauses: list[dict],
) -> str:
    site = doc.get("site_name") or "校内站点"
    section = (doc.get("section") or "").strip()
    source_path = f"{site}「{section}」" if section and section != site else site
    pub = doc.get("published_at")
    date_part = f"发布于 {pub}" if pub else "发布日期未注明"
    head = f"本文由{source_path}发布（{doc_kind_label}，{date_part}）。"

    if status_note:
        return f"{head}{status_note}"

    facts: list[str] = []
    if deadlines:
        facts.append(f"共识别 {len(deadlines)} 处时间节点（如“{deadlines[0]['text']}”）")
    if forms:
        facts.append(f"关联 {len(forms)} 份可查/可下载表格")
    if key_clauses and not deadlines:
        snippet = re.sub(r"\s+", " ", key_clauses[0]["quote"]).strip()
        if len(snippet) > 72:
            snippet = snippet[:69] + "…"
        facts.append(f"核心涉及：{snippet}")
    elif key_clauses:
        facts.append(f"已提炼 {len(key_clauses)} 条原文要点供跳转核对")

    return f"{head}{'，'.join(facts)}。" if facts else head


def analyze_document(doc: dict) -> dict:
    """Build a single-document speed-reading card with verifiable quote offsets."""
    t0 = time.perf_counter()
    doc_kind = doc.get("doc_kind") or classify_doc_kind(
        doc.get("title", ""), doc.get("url", ""), doc.get("doc_type", "html")
    )
    doc_kind_label = DOC_KIND_LABELS.get(doc_kind, doc_kind)
    body = _normalize_body(doc)
    status_note = _status_note_for_doc(doc, body)

    deadlines = _extract_located_deadlines(body, limit=6) if body.strip() else []
    contacts = _extract_located_contacts(body, limit=6) if body.strip() else []
    forms = _collect_related_forms([doc])
    key_clauses = _select_key_clauses(body)
    overview = _build_overview(doc, doc_kind_label, status_note, deadlines, forms, key_clauses)
    suggested_questions = list(_SUGGESTED_QUESTIONS_BY_KIND.get(doc_kind, _SUGGESTED_QUESTIONS_BY_KIND["general"]))

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "doc_id": doc["doc_id"],
        "row_key": doc.get("row_key", ""),
        "title": doc.get("title", ""),
        "site_id": doc.get("site_id", ""),
        "site_name": doc.get("site_name", ""),
        "section": doc.get("section"),
        "doc_type": doc.get("doc_type", "html"),
        "doc_kind": doc_kind,
        "doc_kind_label": doc_kind_label,
        "published_at": doc.get("published_at"),
        "collected_at": doc.get("collected_at", ""),
        "parse_status": doc.get("parse_status", "complete"),
        "parse_note": doc.get("parse_note"),
        "status_note": status_note,
        "newer_version": doc.get("newer_version"),
        "overview": overview,
        "deadlines": deadlines,
        "contacts": contacts,
        "forms": forms,
        "key_clauses": key_clauses,
        "suggested_questions": suggested_questions,
        "latency_ms": latency_ms,
    }


def _build_doc_ask_markdown(
    doc: dict,
    question: str,
    citations: list[dict],
    status_note: str | None,
    low_relevance_warning: str | None,
) -> str:
    title = doc.get("title", "当前文档")
    if status_note:
        return "\n".join([f"### 《{title}》单文档核对结果", "", f"> {status_note}"])

    if not citations:
        lines = [f"### 《{title}》单文档核对结果（{question}）", ""]
        if low_relevance_warning:
            lines.append(f"> 提示：{low_relevance_warning}")
            lines.append("")
        lines.append("本文正文中未找到与该问题直接对应的语句，建议在左侧全文中浏览或下载原件核对。")
        return "\n".join(lines)

    lines = [f"### 《{title}》原文出处摘录（{question}）", ""]
    if low_relevance_warning:
        lines.append(f"> 注意：{low_relevance_warning}")
        lines.append("")

    for cit in citations:
        quote = re.sub(r"\s+", " ", cit["quote"]).strip()
        if len(quote) > 220:
            quote = quote[:217] + "…"
        lines.append(f"- [{cit['index']}]（第 {cit['paragraph_index'] + 1} 段）：「{quote}」")
    return "\n".join(lines)


def ask_document(
    doc: dict,
    question: str,
    *,
    mode: str = "extractive",
    max_citations: int = 4,
) -> dict:
    """Answer a question strictly from this single document with exact character offsets."""
    t0 = time.perf_counter()
    raw_question = (question or "").strip()
    query_terms = list(dict.fromkeys(tokenize_text(raw_question, for_query=True)))
    body = _normalize_body(doc)
    status_note = _status_note_for_doc(doc, body)
    mode_req = "llm" if mode == "llm" else "extractive"

    if status_note:
        answer_md = _build_doc_ask_markdown(doc, raw_question, [], status_note, status_note)
        return {
            "doc_id": doc["doc_id"],
            "row_key": doc.get("row_key", ""),
            "title": doc.get("title", ""),
            "question": raw_question,
            "terms": query_terms,
            "mode_requested": mode_req,
            "mode_used": "extractive",
            "model": "local-extractive",
            "fallback_reason": None,
            "answer_markdown": answer_md,
            "citations": [],
            "low_relevance_warning": status_note,
            "status_note": status_note,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }

    asks_time = any(kw in raw_question for kw in ("时间", "截止", "日期", "报名", "什么时候"))
    asks_contact = any(kw in raw_question for kw in ("联系", "电话", "邮箱", "咨询"))
    asks_form = any(kw in raw_question for kw in ("表", "附件", "材料", "下载"))

    candidates: list[dict] = []
    for p_idx, c_start, c_end, quote in _extract_candidate_chunks(body):
        aligned = _align_chunk_offsets(body, c_start, c_end, quote)
        if aligned is None:
            continue
        exact_start, exact_end = aligned
        score, matched = _score_chunk(quote, raw_question, query_terms, 0.0)
        if asks_time and _DEADLINE_LINE_RE.search(quote):
            score += 0.4
        if asks_contact and (_EMAIL_RE.search(quote) or _PHONE_RE.search(quote)):
            score += 0.3
        if asks_form and ("附件" in quote or "表" in quote):
            score += 0.25
        if score <= 0.0:
            continue
        candidates.append(
            {
                "doc": doc,
                "paragraph_index": p_idx,
                "char_start": exact_start,
                "char_end": exact_end,
                "quote": quote,
                "matched_terms": matched,
                "relevance_score": round(score, 4),
            }
        )

    candidates.sort(key=lambda item: item["relevance_score"], reverse=True)
    selected: list[dict] = []
    seen_quotes: set[str] = set()
    for item in candidates:
        norm_quote = re.sub(r"\s+", "", item["quote"][:80])
        if norm_quote in seen_quotes:
            continue
        seen_quotes.add(norm_quote)
        selected.append(item)
        if len(selected) >= max_citations:
            break

    citations = [_build_citation_record(idx, item) for idx, item in enumerate(selected, start=1)]
    max_cov = 0.0
    for cit in citations:
        cov = len(cit["matched_terms"]) / max(len(query_terms), 1)
        if raw_question and raw_question.lower() in cit["quote"].lower():
            cov = max(cov, 1.0)
        max_cov = max(max_cov, cov)

    low_relevance_warning: str | None = None
    if not citations:
        low_relevance_warning = "当前文档正文中未检索到直接匹配的段落，未扩展到其他文档，请核对原文或换个问法。"
    elif query_terms and max_cov < 0.35:
        low_relevance_warning = "当前文档中相关段落对问题词覆盖较低，已列出最接近的原文片段供人工核对。"

    newer_alerts = _collect_newer_alerts([doc])
    related_forms = _collect_related_forms([doc])

    mode_used = "extractive"
    model_name = "local-extractive"
    fallback_reason: str | None = None
    if mode_req == "llm":
        llm_md, llm_model, reason = _call_ustc_llm(
            f"仅依据单篇校内文档《{doc.get('title', '')}》回答：{raw_question}",
            citations,
            newer_alerts,
            related_forms,
        )
        if llm_md:
            answer_md = llm_md
            mode_used = "ustc_llm"
            model_name = llm_model
        else:
            mode_used = "extractive_fallback"
            fallback_reason = reason
            answer_md = _build_doc_ask_markdown(doc, raw_question, citations, status_note, low_relevance_warning)
    else:
        answer_md = _build_doc_ask_markdown(doc, raw_question, citations, status_note, low_relevance_warning)

    return {
        "doc_id": doc["doc_id"],
        "row_key": doc.get("row_key", ""),
        "title": doc.get("title", ""),
        "question": raw_question,
        "terms": query_terms,
        "mode_requested": mode_req,
        "mode_used": mode_used,
        "model": model_name,
        "fallback_reason": fallback_reason,
        "answer_markdown": answer_md,
        "citations": citations,
        "low_relevance_warning": low_relevance_warning,
        "status_note": status_note,
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
