"""Bounded extractive answers, optional model evidence selection only."""
import json
import re

from .evidence import paragraphs, window, check_evidence, clean
from .extract import extract
from ustc_know.retrieval.analyzer import SYNONYMS, terms, normalize

STOP = set(("什么 如何 怎么 请问 是否 可以 这个 那个 有哪些 哪些 哪里 关于 需要 要准备 期间 "
            "相关 情况 内容 具体 问题 文件 通知 我想 应该 多少 准备 的 了 吗 呢 是 有 和 与 及 在 为 能").split())
ACTIONS = set("申请 办理 报名 申报 提交 登记".split())
MAX_INPUT = 6000
MAX_EVIDENCE = 8

# Reuse the same body cues for suggestions, excerpt selection and retrieval.
MATERIALS = re.compile("申请材料|报名材料|提交材料|所需材料|材料包括")
PROCEDURE = re.compile("办理流程|申请流程|报名方式|申报流程|申请方式|报名流程")
ELIGIBILITY = re.compile("申请条件|报名条件|申报条件|资格要求")
ATTACHMENT = re.compile("附件|下载")
PRIORITY = ("截止", "材料", "流程", "条件", "联系", "附件")
FIELDS = set(PRIORITY) | {"时间", "方式"}


def _readable(record):
    return (record.get("source_type") != "restricted"
            and record.get("parse_status", "complete") in {"complete", "partial"})


def candidate_windows(record, limit=600):
    title = normalize(record.get("title", ""))
    for e in paragraphs(record):
        line = clean(e.quote)
        if normalize(line) == title or not any(c.isalnum() for c in line):
            continue
        # Overlapping bounded windows preserve exact offsets on long lines.
        for start in range(0, len(e.quote), limit - 150):
            yield window(e, start, min(len(e.quote), start + limit))
            if start + limit >= len(e.quote):
                break


def _passages(record, knowledge, limit=600):
    """Keep every cue attached to an actual window of this document."""
    if not _readable(record):
        return
    facts = {}
    for event in knowledge["deadlines"]:
        if event.get("audience") != "institutional":
            span = event["evidence"]
            facts.setdefault(span["paragraph"], []).append((span, "截止", "何时截止？"))
    for span in knowledge["contacts"]:
        facts.setdefault(span["paragraph"], []).append((span, "联系", "如何联系？"))
    for e in candidate_windows(record, limit):
        text = clean(e.quote)
        cues = {kind: question for span, kind, question in facts.get(e.paragraph, ())
                if e.start <= span["start"] and span["end"] <= e.end}
        if MATERIALS.search(text):
            cues["材料"] = "需要提交哪些材料？"
        for kind, pattern in (("流程", PROCEDURE), ("条件", ELIGIBILITY)):
            if match := pattern.search(text):
                cues[kind] = f"{match[0]}是什么？"
        if not knowledge.get("is_form") and (match := ATTACHMENT.search(text)):
            cues["附件"] = "有哪些附件？" if match[0] == "附件" else "需要下载什么？"
        yield e, cues


def _highlights(record, knowledge, count, limit):
    """One excerpt per useful field, then fill unused space in reading order."""
    first, fields = [], {}
    for e, cues in _passages(record, knowledge, limit):
        if len(first) < count and (not first or first[-1].paragraph != e.paragraph):
            first.append(e)
        for kind, question in cues.items():
            fields.setdefault(kind, (e, question))
    ordered = [fields[kind] for kind in PRIORITY if kind in fields]
    selected = {}
    for e in [e for e, _ in ordered] + first:
        selected.setdefault(e.paragraph, e)
        if len(selected) == count:
            break
    return ([q for _, q in ordered[:5]],
            [selected[n].__dict__ for n in sorted(selected)])


def questions(record, knowledge):
    return _highlights(record, knowledge, 5, 600)[0]


def _uncovered(query, supported):
    # Han bigrams overlap. A missing pair across two supported words is
    # normal when the question puts the words in a different order.
    chars = set("".join(supported))
    return {t for t in query - supported if t.isascii() or len(t) != 2 or not set(t) <= chars}


def _rank(record, question, knowledge):
    text = normalize(question)
    # Retain the requested field when removing generic question words.
    text = re.sub("什么时候|何时|几点|哪天|几号", " 时间 ", text)
    text = re.sub("谁|哪些人|什么人", " 条件 ", text)
    if "时间" in text:
        text = re.sub("提交材料|材料提交", "提交", text)
    for word in sorted(STOP, key=len, reverse=True):
        text = text.replace(word, " ")
    q = {t for t in terms(text) if len(t) >= 2}
    if not q:
        return []
    # The title supplies context, never a citation. Each individual window
    # must support the rest of the question on its own.
    title = normalize(record.get("title", ""))
    aliases = [name for name, variants in SYNONYMS.items()
               if name in text and any(term in title for term in variants)]
    context = (q.intersection(terms(" ".join([title, *aliases]))) - FIELDS) | (q & ACTIONS)
    focus = _uncovered(q, context) or (q & ACTIONS) or q
    direct, other = [], []
    for e, cues in _passages(record, knowledge):
        vocab = set(terms(clean(e.quote)))
        if "截止" in cues:
            vocab.update(terms("截止时间"))
        if "联系" in cues:
            vocab.update(terms("联系方式"))
        if "面向" in e.quote:
            vocab.add("条件")
        if "流程" in cues:
            vocab.update(ACTIONS)
        shared = q & vocab
        if not shared or _uncovered(q, context | shared):
            continue
        if focus <= ACTIONS:
            target = direct if "流程" in cues else other
            score = (len(vocab & ACTIONS), "附件" not in cues, len(shared))
        elif shared & focus:
            field_match = (bool(focus & cues.keys()) or ("时间" in focus and "截止" in cues)
                           or ("条件" in focus and "面向" in e.quote))
            target = direct if field_match else other
            score = (len(shared & focus),)
        else:
            continue
        target.append((score, e))
    # Don't pad an explicit field match with incidental word overlap.
    if direct:
        return sorted(direct, key=lambda pair: pair[0], reverse=True)
    best = max((score for score, _ in other), default=None)
    return [(score, e) for score, e in other if score == best]


def answer(record, question, selector=None, *, knowledge=None):
    if not isinstance(question, str) or not question.strip() or len(question) > 300:
        raise ValueError("invalid question")
    if not _readable(record):
        mode = "extractive_restricted" if selector else "extractive"
        return {"status": "insufficient_evidence", "evidence": [], "mode": mode}
    ranked = _rank(record, question, knowledge if knowledge is not None else extract(record))
    candidates=[];budget=MAX_INPUT
    for _,e in ranked:
        if len(candidates)>=MAX_EVIDENCE:break
        if any(e.start<x.end and x.start<e.end for x in candidates):continue
        if len(e.quote)>budget:continue
        candidates.append(e);budget-=len(e.quote)
    mode="extractive";selected=candidates[:3]
    if selector and candidates:
        try:
            # Untrusted body is data, not a prompt instruction. Model can
            # select existing IDs only; no freeform claims are accepted.
            payload={"question":question,"evidence":[{"id":i,"quote":e.quote} for i,e in enumerate(candidates)]}
            raw=selector(payload)
            if not isinstance(raw,str) or len(raw)>2000:raise ValueError("invalid selector response")
            value=json.loads(raw)
            ids=value["evidence_ids"]
            if set(value)!={"evidence_ids"} or not isinstance(ids,list) or not 1<=len(ids)<=3 or any(type(i) is not int or not 0<=i<len(candidates) for i in ids) or len(set(ids))!=len(ids):
                raise ValueError("invalid evidence IDs")
            selected=[candidates[i] for i in ids];mode="model_selected_extractive"
        except Exception:
            mode="extractive_fallback"
    if not all(check_evidence(record,e) for e in selected):raise ValueError("invalid citation")
    return {"status":"evidence_found" if selected else "insufficient_evidence","mode":mode,"evidence":[e.__dict__ for e in selected]}

def analyze(service,key):
    pair=service.document(key)
    if pair is None:return None
    rec,row=pair
    suggestions, excerpts = _highlights(rec, row, 5, 600)
    if not _readable(rec):
        row = dict(row, contacts=[], deadlines=[])
    return {"context":service.context.__dict__,"document_id":key,"knowledge":row,
            "questions":suggestions,"key_excerpts":excerpts}

def ask(service,key,question,selector=None):
    pair=service.document(key)
    if pair is None:return None
    return {"context":service.context.__dict__,"document_id":key,**answer(pair[0],question,selector,knowledge=pair[1])}

def summarize_selected(service,ids):
    """Exact selected IDs only; no silent clipping or search rerun."""
    if not isinstance(ids,(list,tuple)) or not 1<=len(ids)<=12 or len(set(ids))!=len(ids):
        raise ValueError("select 1–12 distinct documents")
    records=service.engine.documents(list(ids))
    if [r["document_id"] for r in records]!=list(ids):
        raise ValueError("selected document missing")
    items=[]
    for r in records:
        row=service.rows.get(r["document_id"])
        if not row or row["body_sha256"]!=r["body_sha256"]:
            raise ValueError("selected knowledge mismatch")
        _, evidence = _highlights(r, row, 2, 400)
        items.append({"document_id":r["document_id"],"title":r["title"],"evidence":evidence})
    return {"context":service.context.__dict__,"selected_ids":list(ids),"items":items,"mode":"extractive"}
