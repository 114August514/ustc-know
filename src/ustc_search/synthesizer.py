"""Kotaemon-aligned verbatim citation extraction, structured highlights, and optional USTC 词元计划 synthesis."""

from __future__ import annotations

import os
import re
import time
from typing import Iterable

import httpx

from ustc_search.enrichment import DOC_KIND_LABELS, classify_doc_kind
from ustc_search.tokenizer import tokenize_text

DEFAULT_LLM_BASE_URL = "https://llmapi.ustc.edu.cn/v1"
DEFAULT_LLM_MODEL = "deepseek-v4-flash-ascend"

_ACTION_SIGNALS = (
    "截止", "报名", "申请条件", "申报条件", "提交", "材料", "方式", "流程",
    "邮箱", "电话", "联系", "下载", "附件", "打印", "学分", "资助", "名额", "要求",
)

_DATE_TOKEN = (
    r"(?:(?:20\d{2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日?)"
    r"|(?:\d{1,2}\s*月\s*\d{1,2}\s*日)"
    r"|(?:20\d{2}[./-]\d{1,2}[./-]\d{1,2}))"
    r"(?:\s*\d{1,2}[:：]\d{2})?"
)
_DEADLINE_KEYWORDS = (
    "截止", "报送", "提交", "报名", "公示", "申报", "有效期至", "评选", "发送", "填写", "寄出",
)
_DEADLINE_LINE_RE = re.compile(
    rf"(?:(?:截止|报送|提交|报名|公示|申报(?:时间|截止)|有效期至|评选(?:时间|截止))[^。\n；;]{{0,36}}?{_DATE_TOKEN}(?:\s*前)?[^。\n；;]{{0,12}}"
    rf"|{_DATE_TOKEN}\s*(?:前|之前|以前)\s*(?:完成)?(?:提交|报送|报名|申报|发送|填写|寄出)[^。\n；;]{{0,18}})"
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:0551[-\s]?\d{7,8}|(?<!\d)6360\d{4}(?!\d))")


def _is_boilerplate_segment(text: str) -> bool:
    s = text.strip()
    if len(s) < 14:
        return True
    if s.count("|") >= 3 or s.count("/") >= 5:
        return True
    nav_words = sum(1 for kw in ("首页", "学院概况", "师资队伍", "版权所有", "联系我们", "友情链接") if kw in s)
    if nav_words >= 3 and len(s) < 120:
        return True
    return False


def _extract_candidate_chunks(body: str) -> list[tuple[int, int, int, str]]:
    """Yield (paragraph_index, char_start, char_end, quote) using exact offsets in normalized body."""
    chunks: list[tuple[int, int, int, str]] = []
    if not body:
        return chunks

    para_idx = 0
    for m in re.finditer(r"[^\n]+", body):
        raw_para = m.group(0)
        p_start = m.start()
        if not raw_para.strip():
            continue

        stripped_lead = len(raw_para) - len(raw_para.lstrip())
        trimmed = raw_para.strip()
        if _is_boilerplate_segment(trimmed):
            para_idx += 1
            continue

        if len(trimmed) <= 280:
            c_start = p_start + stripped_lead
            c_end = c_start + len(trimmed)
            chunks.append((para_idx, c_start, c_end, trimmed))
        else:
            # Slice long paragraphs along Chinese/ASCII sentence boundaries while preserving exact offsets.
            sent_matches = list(re.finditer(r"[^。！？；;]+[。！？；;]?", trimmed))
            cur_start: int | None = None
            cur_end: int = 0
            for sm in sent_matches:
                s_abs_start = p_start + stripped_lead + sm.start()
                s_abs_end = p_start + stripped_lead + sm.end()
                if cur_start is None:
                    cur_start = s_abs_start
                    cur_end = s_abs_end
                elif s_abs_end - cur_start <= 260:
                    cur_end = s_abs_end
                else:
                    seg = body[cur_start:cur_end].strip()
                    if seg and not _is_boilerplate_segment(seg):
                        chunks.append((para_idx, cur_start, cur_start + len(seg), seg))
                    cur_start = s_abs_start
                    cur_end = s_abs_end
            if cur_start is not None:
                seg = body[cur_start:cur_end].strip()
                if seg and not _is_boilerplate_segment(seg):
                    chunks.append((para_idx, cur_start, cur_start + len(seg), seg))
        para_idx += 1
    return chunks


def _score_chunk(quote: str, query_raw: str, query_terms: list[str], doc_prior: float) -> tuple[float, list[str]]:
    lower_q = quote.lower()
    matched = [t for t in query_terms if t.lower() in lower_q]
    if not matched and query_raw.lower() not in lower_q:
        return 0.0, []

    coverage = len(matched) / max(len(query_terms), 1)
    freq = sum(lower_q.count(t.lower()) for t in matched)
    score = coverage * 2.2 + min(freq, 6) * 0.12 + doc_prior * 0.02

    if query_raw and query_raw.lower() in lower_q:
        score += 1.0

    action_hits = sum(1 for sig in _ACTION_SIGNALS if sig in quote)
    if action_hits:
        score += min(action_hits, 3) * 0.25

    if len(quote) < 28:
        score *= 0.75
    return round(score, 4), matched


def extract_deadline_snippets(body: str, *, limit: int = 6) -> list[str]:
    """Extract unique normalized deadline/submission phrases from document body text."""
    if not body or limit <= 0 or not any(kw in body for kw in _DEADLINE_KEYWORDS):
        return []
    normalized = body.replace("\r\n", "\n")
    snippets: list[str] = []
    seen: set[str] = set()
    for m in _DEADLINE_LINE_RE.finditer(normalized):
        # Grab up to 24 chars of leading context within the same clause without regex backtracking.
        prefix = normalized[max(0, m.start() - 24) : m.start()]
        sep = max(prefix.rfind("。"), prefix.rfind("\n"), prefix.rfind("；"), prefix.rfind(";"))
        if sep >= 0:
            prefix = prefix[sep + 1 :]
        snippet = re.sub(r"\s+", " ", prefix + m.group(0)).strip(" ，,：:;")
        if len(snippet) < 8 or snippet in seen:
            continue
        seen.add(snippet)
        snippets.append(snippet)
        if len(snippets) >= limit:
            break
    return snippets


def has_form_signal(doc_kind: str | None, attachments: Iterable[dict] = ()) -> bool:
    """Return True if a document itself or any of its attachments is a fillable form/template."""
    if doc_kind == "form":
        return True
    for att in attachments:
        att_kind = att.get("doc_kind") or classify_doc_kind(
            att.get("title", ""), att.get("url", ""), att.get("doc_type", "html")
        )
        if att_kind == "form" or att.get("doc_type") in ("doc", "docx", "xls", "xlsx"):
            return True
    return False


def extract_doc_signals(
    doc: dict,
    body_text: str | None = None,
    *,
    max_deadlines: int = 2,
) -> dict:
    """Extract compact card-level deadline and fillable-form signals for a search/feed item."""
    text = body_text if body_text is not None else (doc.get("content_text") or doc.get("summary") or "")
    deadlines = extract_deadline_snippets(text, limit=max_deadlines)

    doc_kind = doc.get("doc_kind") or classify_doc_kind(
        doc.get("title", ""),
        doc.get("url", ""),
        doc.get("doc_type", "html"),
    )
    has_form = has_form_signal(
        doc_kind,
        [*(doc.get("child_attachments") or []), *(doc.get("sibling_attachments") or [])],
    )

    return {
        "deadlines": deadlines,
        "has_deadline": bool(deadlines),
        "has_form": has_form,
    }


def _extract_highlights(docs: Iterable[dict]) -> dict:
    deadlines: list[dict] = []
    seen_deadlines: set[str] = set()
    contacts: list[dict] = []
    seen_contacts: set[str] = set()

    for doc in docs:
        body = (doc.get("content_text") or "").replace("\r\n", "\n")
        if not body:
            continue
        for snippet in extract_deadline_snippets(body, limit=6):
            if snippet in seen_deadlines:
                continue
            seen_deadlines.add(snippet)
            deadlines.append({"text": snippet, "doc_id": doc["doc_id"], "title": doc["title"]})
            if len(deadlines) >= 5:
                break

        for m in _EMAIL_RE.finditer(body):
            email = m.group(0).strip()
            if email not in seen_contacts:
                seen_contacts.add(email)
                contacts.append({"text": email, "kind": "email", "doc_id": doc["doc_id"], "title": doc["title"]})
            if len(contacts) >= 6:
                break

        for m in _PHONE_RE.finditer(body):
            phone = m.group(0).strip()
            if phone not in seen_contacts:
                seen_contacts.add(phone)
                contacts.append({"text": phone, "kind": "phone", "doc_id": doc["doc_id"], "title": doc["title"]})
            if len(contacts) >= 6:
                break

    return {"deadlines": deadlines[:5], "contacts": contacts[:5]}


def _collect_related_forms(docs: list[dict]) -> list[dict]:
    forms: list[dict] = []
    seen: set[str] = set()

    def _add(item: dict) -> None:
        did = item.get("doc_id")
        if not did or did in seen:
            return
        seen.add(did)
        forms.append(
            {
                "doc_id": did,
                "row_key": item.get("row_key", ""),
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "doc_type": item.get("doc_type", "doc"),
                "doc_kind": item.get("doc_kind", "form"),
                "published_at": item.get("published_at"),
                "has_local_file": bool(item.get("has_local_file", False)),
            }
        )

    for doc in docs:
        kind = doc.get("doc_kind") or classify_doc_kind(
            doc.get("title", ""), doc.get("url", ""), doc.get("doc_type", "html")
        )
        if kind == "form":
            _add(doc)
        for att in [*(doc.get("child_attachments") or []), *(doc.get("sibling_attachments") or [])]:
            att_kind = att.get("doc_kind") or classify_doc_kind(
                att.get("title", ""), att.get("url", ""), att.get("doc_type", "html")
            )
            if att_kind == "form" or att.get("doc_type") in ("doc", "docx", "xls", "xlsx"):
                _add(att)
        if len(forms) >= 8:
            break
    return forms[:8]


def _collect_newer_alerts(docs: list[dict]) -> list[dict]:
    alerts: list[dict] = []
    seen_newer: set[str] = set()
    for doc in docs:
        nv = doc.get("newer_version")
        if not isinstance(nv, dict) or not nv.get("doc_id"):
            continue
        if nv["doc_id"] in seen_newer:
            continue
        seen_newer.add(nv["doc_id"])
        alerts.append(
            {
                "older_doc_id": doc["doc_id"],
                "older_title": doc["title"],
                "older_published_at": doc.get("published_at"),
                "newer_doc": nv,
            }
        )
    return alerts[:4]


def _build_extractive_markdown(
    query: str,
    citations: list[dict],
    newer_alerts: list[dict],
    related_forms: list[dict],
    highlights: dict,
    low_relevance_warning: str | None,
) -> str:
    if not citations:
        lines = [f"### 原文证据检索结果（{query}）", ""]
        if low_relevance_warning:
            lines.append(f"> 提示：{low_relevance_warning}")
            lines.append("")
        lines.append("当前命中文档中暂无可直接引用的正文片段，请尝试查看下方文档列表或切换检索词。")
        return "\n".join(lines)

    lines = [f"### 校内原文要点汇总（{query}）", ""]
    if low_relevance_warning:
        lines.append(f"> 注意：{low_relevance_warning}")
        lines.append("")

    for cit in citations:
        date_label = cit.get("published_at") or f"采集于 {cit.get('collected_at', '')[:10]}"
        kind_label = DOC_KIND_LABELS.get(cit.get("doc_kind", "general"), cit.get("doc_kind", ""))
        quote = re.sub(r"\s+", " ", cit["quote"]).strip()
        if len(quote) > 200:
            quote = quote[:197] + "…"
        lines.append(
            f"- [{cit['index']}] 《{cit['title']}》（{cit['site_name']} · {kind_label} · {date_label}）：「{quote}」"
        )

    if highlights.get("deadlines"):
        lines.append("")
        lines.append("**抽取到的时间节点**")
        for dl in highlights["deadlines"][:3]:
            lines.append(f"- {dl['text']}（来源：《{dl['title']}》）")

    if related_forms:
        lines.append("")
        lines.append("**关联申请表 / 附件**")
        for frm in related_forms[:4]:
            local_note = "（已缓存本地原件，可预览/下载）" if frm.get("has_local_file") else ""
            lines.append(f"- `[{frm['doc_type']}]` {frm['title']}{local_note}")

    if newer_alerts:
        lines.append("")
        lines.append("**版本时效提醒**")
        for al in newer_alerts[:2]:
            nv = al["newer_doc"]
            lines.append(
                f"- 检索命中《{al['older_title']}》存在疑似更新版本：《{nv['title']}》（{nv.get('published_at') or nv.get('doc_year') or '较新'}，相似度 {nv.get('similarity')}）"
            )
    return "\n".join(lines)


def _call_ustc_llm(
    query: str,
    citations: list[dict],
    newer_alerts: list[dict],
    related_forms: list[dict],
) -> tuple[str | None, str, str | None]:
    """Optionally call USTC 词元计划 OpenAI-compatible API; returns (markdown, model, fallback_reason)."""
    api_key = os.environ.get("USTC_LLM_API_KEY", "").strip()
    model = os.environ.get("USTC_LLM_MODEL", DEFAULT_LLM_MODEL).strip() or DEFAULT_LLM_MODEL
    base_url = os.environ.get("USTC_LLM_BASE_URL", DEFAULT_LLM_BASE_URL).strip() or DEFAULT_LLM_BASE_URL

    if not api_key:
        return None, model, "未配置 USTC_LLM_API_KEY，已自动使用本地原文抽取汇总"
    if not citations:
        return None, model, "暂无可引用正文片段，已自动跳过大模型调用"

    evidence_blocks: list[str] = []
    total_chars = 0
    for cit in citations:
        block = (
            f"[{cit['index']}] 标题: {cit['title']}\n"
            f"来源站点: {cit['site_name']} | 格式: {cit['doc_type']} | "
            f"发布时间: {cit.get('published_at') or '未知'} | 采集时间: {cit.get('collected_at')}\n"
            f"原文片段: {cit['quote']}\n"
        )
        if total_chars + len(block) > 6000:
            break
        evidence_blocks.append(block)
        total_chars += len(block)

    extra_notes: list[str] = []
    if related_forms:
        extra_notes.append("关联附件/表格: " + "；".join(f"{f['title']}({f['doc_type']})" for f in related_forms[:4]))
    if newer_alerts:
        extra_notes.append(
            "更新版本提示: "
            + "；".join(
                f"《{a['older_title']}》->《{a['newer_doc']['title']}》({a['newer_doc'].get('published_at') or a['newer_doc'].get('doc_year')})"
                for a in newer_alerts[:2]
            )
        )

    system_prompt = (
        "你是中国科学技术大学校内文件检索助手。请严格遵循真实性规则：\n"
        "1. 仅根据给定编号证据回答，每条结论末尾必须标注引用编号（如 [1]、[2]）。\n"
        "2. 证据中未写明的截止日期、名额、联系方式一律写明“给定证据未提及”，严禁猜测或编造。\n"
        "3. 用清晰简洁的中文分点回答，优先列出办事条件、截止时间、需提交表格/材料、注意事项。"
    )
    user_prompt = f"用户问题：{query}\n\n可用原文证据：\n" + "\n".join(evidence_blocks)
    if extra_notes:
        user_prompt += "\n\n补充结构化线索：\n" + "\n".join(extra_notes)

    try:
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(
                f"{base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.2,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            if resp.status_code != 200:
                return None, model, f"USTC 词元计划返回 HTTP {resp.status_code}，已降级为本地原文抽取"
            payload = resp.json()
            text = (
                ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            ).strip()
            if not text:
                return None, model, "USTC 词元计划返回空内容，已降级为本地原文抽取"
            return text, model, None
    except httpx.TimeoutException:
        return None, model, "USTC 词元计划请求超时，已降级为本地原文抽取（注意：上游请求可能已送达）"
    except httpx.HTTPError as exc:
        return None, model, f"USTC 词元计划连接失败（{exc.__class__.__name__}），已降级为本地原文抽取"


def synthesize_answer(
    query: str,
    docs: list[dict],
    *,
    mode: str = "extractive",
    max_citations: int = 6,
) -> dict:
    """Build verified verbatim citations + structured highlights and optionally call USTC LLM."""
    t0 = time.perf_counter()
    raw_query = (query or "").strip()
    query_terms = list(dict.fromkeys(tokenize_text(raw_query, for_query=True)))

    candidates: list[dict] = []
    unreadable_titles: list[str] = []

    for doc in docs:
        status = doc.get("parse_status", "complete")
        if status in ("unreadable_scan", "js_only", "metadata_only", "failed"):
            unreadable_titles.append(f"{doc.get('title', '')} ({status})")

        body = (doc.get("content_text") or "").replace("\r\n", "\n")
        if not body:
            body = (doc.get("summary") or "").replace("\r\n", "\n")
        if not body:
            continue

        doc_prior = float(doc.get("score") or 0.0)
        for p_idx, c_start, c_end, quote in _extract_candidate_chunks(body):
            score, matched = _score_chunk(quote, raw_query, query_terms, doc_prior)
            if score <= 0.0:
                continue
            candidates.append(
                {
                    "doc": doc,
                    "paragraph_index": p_idx,
                    "char_start": c_start,
                    "char_end": c_end,
                    "quote": quote,
                    "matched_terms": matched,
                    "relevance_score": score,
                }
            )

    candidates.sort(key=lambda item: item["relevance_score"], reverse=True)

    # Cap per-document citations to 2 so answers reflect broad consensus across documents.
    selected: list[dict] = []
    per_doc_cnt: dict[str, int] = {}
    seen_quotes: set[str] = set()
    for item in candidates:
        doc = item["doc"]
        did = doc["doc_id"]
        norm_quote = re.sub(r"\s+", "", item["quote"][:80])
        if per_doc_cnt.get(did, 0) >= 2 or norm_quote in seen_quotes:
            continue
        per_doc_cnt[did] = per_doc_cnt.get(did, 0) + 1
        seen_quotes.add(norm_quote)
        selected.append(item)
        if len(selected) >= max_citations:
            break

    citations: list[dict] = []
    max_cov = 0.0
    for idx, item in enumerate(selected, start=1):
        doc = item["doc"]
        cov = len(item["matched_terms"]) / max(len(query_terms), 1)
        if raw_query and raw_query.lower() in item["quote"].lower():
            cov = max(cov, 1.0)
        max_cov = max(max_cov, cov)

        citations.append(
            {
                "index": idx,
                "doc_id": doc["doc_id"],
                "row_key": doc.get("row_key", ""),
                "title": doc.get("title", ""),
                "site_id": doc.get("site_id", ""),
                "site_name": doc.get("site_name", ""),
                "doc_type": doc.get("doc_type", "html"),
                "doc_kind": doc.get("doc_kind")
                or classify_doc_kind(doc.get("title", ""), doc.get("url", ""), doc.get("doc_type", "html")),
                "published_at": doc.get("published_at"),
                "collected_at": doc.get("collected_at", ""),
                "url": doc.get("url", ""),
                "parse_status": doc.get("parse_status", "complete"),
                "has_local_file": bool(doc.get("has_local_file", False)),
                "quote": item["quote"],
                "paragraph_index": item["paragraph_index"],
                "char_start": item["char_start"],
                "char_end": item["char_end"],
                "matched_terms": item["matched_terms"],
                "relevance_score": item["relevance_score"],
            }
        )

    warnings: list[str] = []
    if not citations:
        warnings.append("未能从当前候选文档正文中匹配到直接支持该问题的原文片段，以下仅展示结构化线索。")
    elif query_terms and max_cov < 0.4:
        warnings.append("最佳引用片段对查询词覆盖率低于 40%，请点击右侧原文或原件仔细核对上下文。")
    if unreadable_titles:
        warnings.append(
            "以下候选文档未提取出完整机器可读正文（如扫描件或前端渲染页）："
            + "、".join(unreadable_titles[:3])
        )
    low_relevance_warning = " ".join(warnings) if warnings else None

    newer_alerts = _collect_newer_alerts(docs)
    related_forms = _collect_related_forms(docs)
    highlights = _extract_highlights(docs)

    mode_req = "llm" if mode == "llm" else "extractive"
    mode_used = "extractive"
    model_name = "local-extractive"
    fallback_reason: str | None = None
    answer_md = ""

    if mode_req == "llm":
        llm_md, llm_model, reason = _call_ustc_llm(raw_query, citations, newer_alerts, related_forms)
        if llm_md:
            answer_md = llm_md
            mode_used = "ustc_llm"
            model_name = llm_model
        else:
            mode_used = "extractive_fallback"
            model_name = "local-extractive"
            fallback_reason = reason
            answer_md = _build_extractive_markdown(
                raw_query, citations, newer_alerts, related_forms, highlights, low_relevance_warning
            )
    else:
        answer_md = _build_extractive_markdown(
            raw_query, citations, newer_alerts, related_forms, highlights, low_relevance_warning
        )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "query": raw_query,
        "terms": query_terms,
        "mode_requested": mode_req,
        "mode_used": mode_used,
        "model": model_name,
        "fallback_reason": fallback_reason,
        "answer_markdown": answer_md,
        "citations": citations,
        "low_relevance_warning": low_relevance_warning,
        "newer_version_alerts": newer_alerts,
        "related_forms": related_forms,
        "highlights": highlights,
        "latency_ms": latency_ms,
    }


def _build_citation_record(idx: int, item: dict) -> dict:
    doc = item["doc"]
    return {
        "index": idx,
        "doc_id": doc["doc_id"],
        "row_key": doc.get("row_key", ""),
        "title": doc.get("title", ""),
        "site_id": doc.get("site_id", ""),
        "site_name": doc.get("site_name", ""),
        "doc_type": doc.get("doc_type", "html"),
        "doc_kind": doc.get("doc_kind")
        or classify_doc_kind(doc.get("title", ""), doc.get("url", ""), doc.get("doc_type", "html")),
        "published_at": doc.get("published_at"),
        "collected_at": doc.get("collected_at", ""),
        "url": doc.get("url", ""),
        "parse_status": doc.get("parse_status", "complete"),
        "has_local_file": bool(doc.get("has_local_file", False)),
        "quote": item["quote"],
        "paragraph_index": item["paragraph_index"],
        "char_start": item["char_start"],
        "char_end": item["char_end"],
        "matched_terms": item["matched_terms"],
        "relevance_score": item["relevance_score"],
    }


def synthesize_feed(
    topic_label: str,
    topic_query: str,
    docs: list[dict],
    *,
    mode: str = "extractive",
    max_citations: int = 6,
) -> dict:
    """Build a verified topic-level conclusion banner without false search-miss warnings."""
    t0 = time.perf_counter()
    query_terms = list(dict.fromkeys(tokenize_text(topic_query, for_query=True)))

    selected: list[dict] = []
    seen_quotes: set[str] = set()
    for doc in docs:
        if len(selected) >= max_citations:
            break
        body = (doc.get("content_text") or "").replace("\r\n", "\n")
        if not body:
            body = (doc.get("summary") or "").replace("\r\n", "\n")
        if not body:
            continue

        chunks = _extract_candidate_chunks(body)
        if not chunks:
            continue

        best_item: dict | None = None
        for p_idx, c_start, c_end, quote in chunks:
            score, matched = _score_chunk(quote, "", query_terms, float(doc.get("score") or 0.0))
            if _DEADLINE_LINE_RE.search(quote):
                score += 0.6
            if best_item is None or score > best_item["relevance_score"]:
                best_item = {
                    "doc": doc,
                    "paragraph_index": p_idx,
                    "char_start": c_start,
                    "char_end": c_end,
                    "quote": quote,
                    "matched_terms": matched,
                    "relevance_score": round(score, 4),
                }
        if best_item is None:
            continue
        norm_quote = re.sub(r"\s+", "", best_item["quote"][:80])
        if norm_quote in seen_quotes:
            continue
        seen_quotes.add(norm_quote)
        selected.append(best_item)

    citations = [_build_citation_record(idx, item) for idx, item in enumerate(selected, start=1)]
    newer_alerts = _collect_newer_alerts(docs)
    related_forms = _collect_related_forms(docs)
    highlights = _extract_highlights(docs)

    mode_req = "llm" if mode == "llm" else "extractive"
    mode_used = "extractive"
    model_name = "local-extractive"
    fallback_reason: str | None = None

    if mode_req == "llm":
        llm_md, llm_model, reason = _call_ustc_llm(
            f"{topic_label}（{topic_query}）",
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
            answer_md = _build_extractive_markdown(
                topic_label, citations, newer_alerts, related_forms, highlights, None
            )
    else:
        answer_md = _build_extractive_markdown(
            topic_label, citations, newer_alerts, related_forms, highlights, None
        )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "query": topic_label,
        "terms": query_terms,
        "mode_requested": mode_req,
        "mode_used": mode_used,
        "model": model_name,
        "fallback_reason": fallback_reason,
        "answer_markdown": answer_md,
        "citations": citations,
        "low_relevance_warning": None,
        "newer_version_alerts": newer_alerts,
        "related_forms": related_forms,
        "highlights": highlights,
        "latency_ms": latency_ms,
    }
