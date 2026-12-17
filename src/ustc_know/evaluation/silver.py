"""Deterministic private Silver-set generator; never writes corpus data into Git."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

from ustc_know.corpus.snapshot import verify_snapshot,digest,encoded
from ustc_know.retrieval.analyzer import normalize
from ustc_know.retrieval.policy import valid_date
from .ir import input_fingerprints,load_dataset

GENERATOR_VERSION="silver-rules-14"
POLICY_WORDS=("办法","规定","通知","细则","条例","实施","申请","管理","资助","奖学金","报销","选课","毕业","学籍")
ORAL_ALIASES=[
    # Query, title aliases, allowed sources, strong body-only evidence.
    ("保研",("保研","推免","推荐免试"),None,()),
    ("绩点",("GPA","平均学分绩点","学分绩点"),None,("study_guide_gpa",)),
    ("大研",("大学生研究计划","大学生研究训练计划"),None,()),
    ("医保报销",("医保政策","基本医疗保险","城镇居民医疗保险","医疗保险须知"),{"hospital"},()),
    ("校车",("校园班车时刻表","校园班车"),{"ustc"},("campus_shuttle",)),
    ("退课",("退课手续","课程退选","退选","放弃课程修读"),{"teach","ugs","sme"},("withdrawal_policy",)),
    ("选课",("选课","选修","课程选择"),None,()),
    ("助学金",("国家助学金","助学金","奖助学金"),{"stuhome"},()),
    ("转专业",("专业调整","转专业","转院系","专业转换"),None,()),
    ("成绩证明",("成绩单办理","成绩单","成绩证明"),{"arch","gradschool"},()),
]

def _available_in_split(document_id, split, assigned_splits):
    """Allow a document to support multiple queries in one split only."""
    return assigned_splits.get(document_id) in (None, split)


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
    eligible_public={k:r for k,r in docs.items() if r["source_type"]!="restricted" and not knowledge.get(k,{}).get("excluded",False)}
    public={k:r for k,r in eligible_public.items() if len(r["body"])>40}
    used={};queries=[];qrels=[];provenance=[]
    as_of="2026-12-17"

    def effective_date(row):
        value=valid_date(row)
        return value if value and value<=as_of else None

    def add(family,group,query,grades,split,filters=None,kind="retrieval"):
        qid=f"{family[:3]}-{sum(x['family']==family for x in queries)+1:02d}"
        item={"qid":qid,"split":split,"family":family,"group_id":group,
              "kind":kind,"query":query,"filters":filters or {},"as_of":"2026-12-17"}
        queries.append(item)
        # Match the retrieval backend's document dedupe key. For duplicate
        # records, retain the same canonical representative that newest-date
        # ordering (or relevance's date tie-break) would return.
        canonical={}
        for doc_id,grade,method in grades:
            if doc_id not in eligible_public:raise ValueError("Silver qrel references non-public document")
            row=eligible_public[doc_id]
            key=(row["source_id"],normalize(row["title"]),row["body_sha256"])
            rank=(effective_date(row) or "",row["collected_at"])
            previous=canonical.get(key)
            if previous is None or rank>previous[3] or (rank==previous[3] and doc_id<previous[0]):
                canonical[key]=(doc_id,grade,method,rank)
        for doc_id,grade,method,_ in canonical.values():
            if doc_id in used and used[doc_id]!=split:
                raise ValueError("Silver qrel document crosses Dev/Held-Out boundary")
            used.setdefault(doc_id,split)
            qrels.append((qid,doc_id,grade))
            provenance.append({"qid":qid,"doc_id":doc_id,"grade":grade,"source":"silver",
                               "method":method,"snapshot_id":manifest["snapshot_id"]})
        return qid

    # Recency family first: use real dated attachment/document families, not
    # generic site/category pages. Labels derive from the same immutable
    # snapshot's published_date, not from the retrieval result.
    dated_families=defaultdict(list)
    for doc_id,row in public.items():
        published=effective_date(row)
        if len(row["body"])<80 or not published:continue
        family=knowledge.get(doc_id,{}).get("family_title") or _clean_title(row["title"])
        if len(family)<8 or re.fullmatch(r"(?:立即下载|附件\s*\d+\s*\.?\w{0,5}|下载中心.*|资料下载|公告通知|新闻通知)",family):
            continue
        quality=sum(word in family for word in ("申请","审批","补办","报考","报名","培养","操作","使用","证明","承诺","手册","表格","指南","计划","贷款","核查"))
        if quality==0:continue
        dated_families[(row["source_id"],family)].append((row,published))
    version_families=[]
    for key,members in dated_families.items():
        # Collapse byte-identical records before assigning version grades.
        unique={}
        for row,published in members:
            dkey=(row["source_id"],normalize(row["title"]),row["body_sha256"])
            rank=(published,row["collected_at"])
            previous=unique.get(dkey)
            if previous is None or rank>previous[2] or (rank==previous[2] and row["document_id"]<previous[0]["document_id"]):
                unique[dkey]=(row,published,rank)
        members=[(row,published) for row,published,_ in unique.values()]
        dates=sorted({published for _,published in members})
        if len(dates)<2:continue
        latest_date=dates[-1]
        latest=[r["document_id"] for r,published in members if published==latest_date]
        older=[r["document_id"] for r,published in members if published<latest_date]
        if not latest or not older:continue
        quality=sum(word in key[1] for word in ("申请","审批","补办","报考","报名","培养","操作","使用","证明","承诺","手册","表格","指南","计划","贷款","核查"))
        version_families.append((key,latest,older,quality,len(dates),len(members)))
    selected_versions=sorted(version_families,key=lambda x:(-x[3],-x[4],-x[5],str(x[0])))[:6]
    if len(selected_versions)<6:raise ValueError(f"need 6 independent dated public document families, found {len(selected_versions)}")
    variant_counts=[2,2,2,2,1,1]
    for i,(family_key,latest,older,_,_,_) in enumerate(selected_versions):
        split="dev" if i<3 else "held_out"
        group="version-"+digest(encoded(list(family_key)))[:12]
        grades=[(x,3,"family_date_latest") for x in latest]+[(x,1,"family_date_older") for x in older]
        title=family_key[1]
        variants=[f'"{title}"',f'最新版本 "{title}"']
        if variant_counts[i]==1:variants=variants[:1]
        formats={eligible_public[x]["format"] for x in latest+older}
        filters={"source_id":family_key[0]}
        if len(formats)==1:filters["format"]=next(iter(formats))
        for query in variants:
            add("recency",group,query,grades,split,filters)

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

    # Oral/synonym navigation. Labels use explicit title aliases by default;
    # body-only labels are restricted to a small set of auditable policy
    # phrases/guide sections, never arbitrary substring occurrence.
    for term,aliases,allowed_sources,body_rules in ORAL_ALIASES:
        i=sum(q["family"]=="oral_synonym" for q in queries)
        split="dev" if i<6 else "held_out"
        candidates=[]
        for r in public.values():
            # A document may support several intents in the same split.
            # Only cross-split reuse would leak qrel documents into Held-Out.
            if not _available_in_split(r["document_id"],split,used):continue
            if allowed_sources is not None and r["source_id"] not in allowed_sources:continue
            title=r["title"].casefold()
            matched=[a for a in aliases if a.casefold() in title]
            method="oral_title_alias"
            if not matched and "study_guide_gpa" in body_rules:
                if (re.search(r"(?:学习指南|学习管理常见问题指南|本科指南)",r["title"])
                    and re.search(r"GPA.{0,24}(?:计算|[≥>=]|排名)|(?:计算|排名).{0,24}GPA",r["body"],re.I)):
                    matched=["GPA guide section"];method="curated_gpa_guide_section"
            if not matched and "withdrawal_policy" in body_rules:
                if any(x in r["body"] for x in ("退课手续","课程退选","退选操作","放弃课程修读")):
                    matched=["course withdrawal policy"];method="course_withdrawal_policy_phrase"
            if not matched and "campus_shuttle" in body_rules:
                if any(x in r["body"] for x in ("增加校车班次","增开班车安排","校园班车时刻表")):
                    matched=["campus shuttle service notice"];method="campus_shuttle_service_context"
            if not matched:continue
            candidates.append((r,matched,method))
        candidates.sort(key=lambda x:(
            0 if any(a.casefold() in x[0]["title"].casefold() for a in aliases) else 1,
            x[0]["source_id"],x[0]["document_id"]))
        if not candidates:raise ValueError("no evidence-backed Silver synonym candidates for "+term)
        grades=[]
        for r,matched,method in candidates[:50]:
            exact=term.casefold() in r["title"].casefold()
            grade=3 if exact else 2
            grades.append((r["document_id"],grade,method))
        add("oral_synonym","oral-"+term,term,grades,split)

    # Multi-condition: use a specific application-form query and a source
    # filter. Only title-anchored application forms are judged relevant; a
    # generic occurrence of "申请" in body text is not enough.
    by_source=defaultdict(list)
    for r in eligible_public.values():
        if r["format"]!="html" and "申请表" in r["title"]:
            by_source[r["source_id"]].append(r)
    count=0
    for source,all_items in sorted(by_source.items(),key=lambda x:(-len(x[1]),x[0])):
        if count==10:break
        split="dev" if count<6 else "held_out"
        items=[r for r in all_items if _available_in_split(r["document_id"],split,used)]
        if not items:continue
        items=sorted(items,key=lambda r:(r["title"],r["document_id"]))[:50]
        grades=[(r["document_id"],3,"application_form_title_match") for r in items]
        add("multi_condition","source-"+source,"申请表",grades,
            split,{"source_id":source,"attachments_only":True})
        count+=1
    if count<10:raise ValueError(f"need 10 independent application-form sources, found {count}")

    # Explicit no-answer queries: unique tokens checked against the corpus.
    corpus_text="\n".join(r["title"]+"\n"+r["body"] for r in public.values()).casefold()
    for i in range(10):
        term=f"zzqzxvnoanswercampus{i:02d}token"
        if term in corpus_text:raise ValueError("generated negative token exists in corpus")
        add("no_answer","negative-"+str(i),term,[],"dev" if i<6 else "held_out",kind="no_answer")

    output.mkdir(parents=True,exist_ok=False)
    queries_path=output/"queries.jsonl";qrels_path=output/"qrels.txt";prov_path=output/"qrels_provenance.jsonl"
    queries_text="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in queries)
    qrels_text="".join(f"{qid} 0 {doc_id} {grade}\n" for qid,doc_id,grade in sorted(qrels))
    queries_path.write_text(queries_text,encoding="utf-8",newline="\n")
    qrels_path.write_text(qrels_text,encoding="utf-8",newline="\n")
    prov_path.write_text("".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in provenance),encoding="utf-8")
    metadata={"dataset_id":"ustc-campus-silver-60-v14","judgment_type":"silver",
        "judgment_method":"deterministic public-title and curated policy-section/source/date-family rules; not human or LLM relevance judgments",
        "generator_version":GENERATOR_VERSION,"snapshot_id":manifest["snapshot_id"],
        **input_fingerprints(queries_text,qrels_text),
        "corpus_sha256":manifest["corpus_sha256"],"query_count":len(queries),
        "split_counts":{"dev":sum(x["split"]=="dev" for x in queries),
                        "held_out":sum(x["split"]=="held_out" for x in queries)},
        "family_counts":{f:sum(x["family"]==f for x in queries) for f in
                         ("known_target","policy_question","oral_synonym","recency","multi_condition","no_answer")},
        "qrel_count":len(qrels),"restricted_source_documents_excluded":True,
        "limitations":["Silver labels are heuristic proxies, not human ground truth.",
            "Held-Out is not an unbiased human test set because queries/qrels are auto-generated.",
            "Review query/qrels privacy and correctness before any Git commit or release decision.",
            "The multi-condition family reuses the lexical query 申请表 across splits; Held-Out tests source/filter combinations, not lexical generalization."]}
    (output/"metadata.json").write_text(json.dumps(metadata,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    load_dataset(manifest,queries_path,qrels_path,output/"metadata.json")
    return metadata
