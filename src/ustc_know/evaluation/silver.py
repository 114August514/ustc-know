"""Deterministic private Silver-set generator; never writes corpus data into Git."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

from ustc_know.corpus.snapshot import verify_snapshot,digest,encoded
from .ir import read_queries,read_qrels

GENERATOR_VERSION="silver-rules-2"
POLICY_WORDS=("办法","规定","通知","细则","条例","实施","申请","管理","资助","奖学金","报销","选课","毕业","学籍")
ORAL_ALIASES=[
    ("保研",("推免","推荐免试","保研")),
    ("绩点",("GPA","绩点","平均学分绩点")),
    ("大研",("大学生研究计划","大学生研究训练计划","大研")),
    ("医保报销",("医保报销","医疗保险","医疗费用报销","医疗费报销")),
    ("校车",("校车","班车")),
    ("退课",("退课","退选","课程退选")),
    ("选课",("选课","选修","课程选择")),
    ("宿舍报修",("宿舍报修","宿舍维修","维修")),
    ("图书馆座位",("图书馆座位","座位预约","座位")),
    ("助学金",("助学金","困难补助","助学贷款")),
]

def _clean_title(value):
    return " ".join(value.replace("\u00a0"," ").split()).strip()

def build_silver_dataset(snapshot,knowledge_path,output):
    snapshot=Path(snapshot);output=Path(output)
    manifest=verify_snapshot(snapshot)
    wrapper=json.loads(Path(knowledge_path).read_text(encoding="utf-8"))
    payload=wrapper.get("payload")
    if not isinstance(payload,dict) or digest(encoded(payload))!=wrapper.get("sha256"):
        raise ValueError("knowledge artifact integrity failure")
    if payload.get("snapshot_id")!=manifest["snapshot_id"] or payload.get("corpus_sha256")!=manifest["corpus_sha256"]:
        raise ValueError("knowledge/snapshot mismatch")
    knowledge=payload["records"]
    rows=[json.loads(line) for line in (snapshot/"documents.jsonl").read_text(encoding="utf-8").splitlines()]
    docs={r["document_id"]:r for r in rows}
    public={k:r for k,r in docs.items() if r["source_type"]!="restricted" and not knowledge.get(k,{}).get("excluded",False) and len(r["body"])>40}
    used=set();queries=[];qrels=[];provenance=[]

    def add(family,group,query,grades,split,filters=None,kind="retrieval",reuse_group=False):
        qid=f"{family[:3]}-{sum(x['family']==family for x in queries)+1:02d}"
        item={"qid":qid,"split":split,"family":family,"group_id":group,
              "kind":kind,"query":query,"filters":filters or {},"as_of":"2026-12-17"}
        queries.append(item)
        for doc_id,grade,method in grades:
            if doc_id not in public:raise ValueError("Silver qrel references non-public document")
            if doc_id in used and not reuse_group:raise ValueError("Silver query groups overlap documents")
            used.add(doc_id)
            qrels.append((qid,doc_id,grade))
            provenance.append({"qid":qid,"doc_id":doc_id,"grade":grade,"source":"silver",
                               "method":method,"snapshot_id":manifest["snapshot_id"]})
        return qid

    # Recency family first: use real dated attachment/document families, not
    # generic site/category pages. Labels derive from the same immutable
    # snapshot's published_date, not from the retrieval result.
    dated_families=defaultdict(list)
    for doc_id,row in public.items():
        if row["format"]=="html" or len(row["body"])<80 or not row.get("published_date"):continue
        family=knowledge.get(doc_id,{}).get("family_title") or _clean_title(row["title"])
        if len(family)<8 or re.fullmatch(r"(?:立即下载|附件\s*\d+\s*\.?\w{0,5}|下载中心.*|资料下载|公告通知|新闻通知)",family):
            continue
        quality=sum(word in family for word in ("申请","审批","补办","报考","报名","培养","操作","使用","证明","承诺","手册","表格","指南","计划","贷款","核查"))
        if quality==0:continue
        dated_families[(row["source_id"],row["format"],family)].append(row)
    version_families=[]
    for key,members in dated_families.items():
        dates=sorted({r["published_date"] for r in members})
        if len(dates)<2:continue
        latest_date=dates[-1]
        latest=[r["document_id"] for r in members if r["published_date"]==latest_date]
        older=[r["document_id"] for r in members if r["published_date"]<latest_date]
        if not latest or not older or any(x in used for x in latest+older):continue
        quality=sum(word in key[2] for word in ("申请","审批","补办","报考","报名","培养","操作","使用","证明","承诺","手册","表格","指南","计划","贷款","核查"))
        version_families.append((key,latest,older,quality,len(dates),len(members)))
    selected_versions=sorted(version_families,key=lambda x:(-x[3],-x[4],-x[5],str(x[0])))[:6]
    if len(selected_versions)<6:raise ValueError(f"need 6 independent dated public document families, found {len(selected_versions)}")
    variant_counts=[2,2,2,2,1,1]
    for i,(family_key,latest,older,_,_,_) in enumerate(selected_versions):
        split="dev" if i<3 else "held_out"
        group="version-"+digest(encoded(list(family_key)))[:12]
        grades=[(x,3,"family_date_latest") for x in latest]+[(x,1,"family_date_older") for x in older]
        title=family_key[2]
        variants=[title,"最新版本 "+title]
        if variant_counts[i]==1:variants=variants[:1]
        for query in variants:
            add("recency",group,query,grades,split,reuse_group=True)

    # Known-target navigation: exact, public titles, one distinct document each.
    known=[r for r in public.values() if 8<=len(_clean_title(r["title"]))<=90 and len(r["body"])>100
           and not any(x in r["title"] for x in ("下载中心分类","首页","导航","栏目"))]
    known=sorted(known,key=lambda r:(r["source_id"],r["document_id"]))
    for r in [x for x in known if x["document_id"] not in used][:10]:
        i=sum(q["family"]=="known_target" for q in queries)
        add("known_target","target-"+r["document_id"],_clean_title(r["title"]),
            [(r["document_id"],3,"exact_public_title")],"dev" if i<6 else "held_out")

    # Policy questions: title-selected policy documents with natural question framing.
    policy=[r for r in public.values() if len(r["body"])>180 and any(w in r["title"] for w in POLICY_WORDS)
            and 6<=len(_clean_title(r["title"]))<=100]
    policy=sorted(policy,key=lambda r:(r["source_id"],r["document_id"]))
    for r in [x for x in policy if x["document_id"] not in used][:10]:
        i=sum(q["family"]=="policy_question" for q in queries)
        topic=_clean_title(r["title"])
        add("policy_question","policy-"+r["document_id"],"如何办理 "+topic,
            [(r["document_id"],3,"policy_title_rule")],"dev" if i<6 else "held_out")

    # Oral/synonym navigation: use explicit campus alias evidence. Broad terms
    # such as "座位" or "维修" are not sufficient on their own.
    for term,aliases in ORAL_ALIASES:
        candidates=[]
        for r in public.values():
            if r["document_id"] in used:continue
            title=r["title"].casefold();body=r["body"].casefold();text=title+" "+body
            if term=="宿舍报修":
                matched=["宿舍+维修"] if "宿舍" in text and any(x in text for x in ("维修","报修")) else []
            elif term=="图书馆座位":
                matched=["图书馆+座位"] if "图书馆" in text and "座位" in text else []
            else:
                matched=[a for a in aliases if a.casefold() in text]
            if matched:candidates.append((r,matched))
        candidates.sort(key=lambda x:(0 if any(a.casefold() in x[0]["title"].casefold() for a in x[1]) else 1,x[0]["document_id"]))
        if not candidates:raise ValueError("no Silver synonym candidates for "+term)
        selected=candidates[:50]
        grades=[]
        for r,matched in selected:
            exact=term.casefold() in r["title"].casefold()
            grades.append((r["document_id"],3 if exact else 2,"exact_user_term_title" if exact else "known_alias_in_title_or_body"))
        i=sum(q["family"]=="oral_synonym" for q in queries)
        add("oral_synonym","oral-"+term,term,grades,"dev" if i<6 else "held_out")

    # Multi-condition: judge all top candidate attachments from a source,
    # not just one arbitrary document. Grade title matches above body-only hits.
    by_source=defaultdict(list)
    for r in public.values():
        if r["format"]!="html" and r["document_id"] not in used and "申请" in r["body"]+" "+r["title"]:
            by_source[r["source_id"]].append(r)
    source_candidates=sorted(by_source.items(),key=lambda x:(-len(x[1]),x[0]))
    count=0
    for source,items in source_candidates:
        if count==10:break
        items=sorted(items,key=lambda r:(0 if "申请" in r["title"] else 1,r["document_id"]))[:50]
        grades=[(r["document_id"],3 if "申请" in r["title"] else 2,
                 "filtered_title_match" if "申请" in r["title"] else "filtered_body_match") for r in items]
        i=count
        add("multi_condition","source-"+source,"申请",grades,
            "dev" if i<6 else "held_out",{"source_id":source,"attachments_only":True})
        count+=1
    if count<10:raise ValueError(f"need 10 independent attachment sources, found {count}")

    # Explicit no-answer queries: unique tokens checked against the corpus.
    corpus_text="\n".join(r["title"]+"\n"+r["body"] for r in public.values()).casefold()
    for i in range(10):
        term=f"zzqzxvnoanswercampus{i:02d}token"
        if term in corpus_text:raise ValueError("generated negative token exists in corpus")
        add("no_answer","negative-"+str(i),term,[],"dev" if i<6 else "held_out",kind="no_answer")

    output.mkdir(parents=True,exist_ok=False)
    queries_path=output/"queries.jsonl";qrels_path=output/"qrels.txt";prov_path=output/"qrels_provenance.jsonl"
    queries_path.write_text("".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in queries),encoding="utf-8")
    qrels_path.write_text("".join(f"{qid} 0 {doc_id} {grade}\n" for qid,doc_id,grade in sorted(qrels)),encoding="utf-8")
    prov_path.write_text("".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in provenance),encoding="utf-8")
    metadata={"dataset_id":"ustc-campus-silver-60-v2","judgment_type":"silver",
        "judgment_method":"deterministic public-title/body/source/date-family rules; not human or LLM relevance judgments",
        "generator_version":GENERATOR_VERSION,"snapshot_id":manifest["snapshot_id"],
        "corpus_sha256":manifest["corpus_sha256"],"query_count":len(queries),
        "split_counts":{"dev":sum(x["split"]=="dev" for x in queries),
                        "held_out":sum(x["split"]=="held_out" for x in queries)},
        "family_counts":{f:sum(x["family"]==f for x in queries) for f in
                         ("known_target","policy_question","oral_synonym","recency","multi_condition","no_answer")},
        "qrel_count":len(qrels),"restricted_source_documents_excluded":True,
        "limitations":["Silver labels are heuristic proxies, not human ground truth.",
            "Held-Out is not an unbiased human test set because queries/qrels are auto-generated.",
            "Review query/qrels privacy and correctness before any Git commit or release decision."]}
    (output/"metadata.json").write_text(json.dumps(metadata,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    checked=read_queries(queries_path,strict_design=True)
    read_qrels(qrels_path,checked,strict_design=True)
    return metadata
