"""Bounded extractive answers, optional model evidence selection only."""
import json,re
from .evidence import paragraphs,bounded,window,check_evidence,clean
from ustc_know.retrieval.analyzer import terms,normalize

STOP=set("什么 如何 怎么 请问 是否 可以 这个 那个 有哪些 哪些 关于 需要 相关 情况 内容 具体 问题 文件 通知 的 了 吗 呢 是 有 和 与 及 在 为".split())
MAX_INPUT=6000
MAX_EVIDENCE=8

def candidate_windows(record):
    for e in paragraphs(record):
        # Overlapping bounded windows preserve exact offsets on long lines.
        for start in range(0,len(e.quote),450):
            yield window(e,start,min(len(e.quote),start+600))

def questions(record,knowledge):
    suggestions=[]
    if any(e.get("audience")!="institutional" for e in knowledge["deadlines"]):suggestions.append("申请或提交的截止时间是什么？")
    if knowledge["contacts"]:suggestions.append("如何联系相关负责部门？")
    body="\n".join(clean(e.quote) for e in paragraphs(record))
    for pattern,q in [(r"申请条件|报名条件|申报条件|资格要求","申请资格和条件是什么？"),
                      (r"申请材料|报名材料|提交材料|所需材料","需要提交哪些材料？"),
                      (r"办理流程|申请流程|报名方式|申报流程","具体办理流程是什么？"),
                      (r"附件|下载","原文有哪些附件或下载说明？")]:
        if re.search(pattern,body) or (q.startswith("原文") and knowledge.get("attachments")):suggestions.append(q)
    return suggestions[:5]

def answer(record,question,selector=None):
    if not isinstance(question,str) or not question.strip() or len(question)>300:raise ValueError("invalid question")
    # Remove generic question words before indexing, not after splitting into Han grams.
    text=normalize(question)
    for word in sorted(STOP,key=len,reverse=True):text=text.replace(word," ")
    q=set(terms(text))-STOP
    if not q:return {"status":"insufficient_evidence","evidence":[],"mode":"extractive"}
    ranked=[]
    for e in candidate_windows(record):
        vocab=set(terms(clean(e.quote)))
        shared=q&vocab
        # A single generic character does not support a useful response.
        strong={t for t in shared if len(t)>=2}
        if not strong:continue
        ranked.append((len(strong)*3+len(shared),e))
    ranked.sort(key=lambda x:(-x[0],x[1].start))
    candidates=[];budget=MAX_INPUT
    for _,e in ranked:
        if len(candidates)>=MAX_EVIDENCE:break
        if any(e.start<x.end and x.start<e.end for x in candidates):continue
        if len(e.quote)>budget:continue
        candidates.append(e);budget-=len(e.quote)
    mode="extractive";selected=candidates[:3]
    if selector and candidates and record.get("source_type")!="restricted":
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
    if selector and candidates and record.get("source_type")=="restricted":mode="extractive_restricted"
    if not all(check_evidence(record,e) for e in selected):raise ValueError("invalid citation")
    return {"status":"evidence_found" if selected else "insufficient_evidence","mode":mode,"evidence":[e.__dict__ for e in selected]}

def analyze(service,key):
    pair=service.document(key)
    if pair is None:return None
    rec,row=pair
    return {"context":service.context.__dict__,"document_id":key,"knowledge":row,
            "questions":questions(rec,row),"key_excerpts":[bounded(e).__dict__ for e in paragraphs(rec)[:5]]}

def ask(service,key,question,selector=None):
    pair=service.document(key)
    if pair is None:return None
    return {"context":service.context.__dict__,"document_id":key,**answer(pair[0],question,selector)}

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
        evidence=[bounded(e,400).__dict__ for e in paragraphs(r)[:2]]
        items.append({"document_id":r["document_id"],"title":r["title"],"evidence":evidence})
    return {"context":service.context.__dict__,"selected_ids":list(ids),"items":items,"mode":"extractive"}
