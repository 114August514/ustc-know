"""TREC-compatible, snapshot-bound IR evaluation with explicit Silver/Gold separation."""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from io import StringIO
from pathlib import Path

from ustc_know.corpus.snapshot import digest
from ustc_know.retrieval.contract import Query

QID_RE=re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
DOCID_RE=re.compile(r"^[0-9a-f]{16}$")
FAMILIES={"known_target","policy_question","oral_synonym","recency","multi_condition","no_answer"}
FILTERS={"source_id","department_type","format","year","attachments_only","sort"}
JUDGMENT_TYPES=("silver","gold","mixed")

def read_queries(path,*,strict_design=False):
    return _parse_queries(Path(path).read_text(encoding="utf-8"),strict_design=strict_design)

def _parse_queries(text,*,strict_design):
    rows=[];seen=set();groups={}
    for line_no,line in enumerate(text.splitlines(),1):
        if not line.strip():continue
        try:item=json.loads(line)
        except json.JSONDecodeError as exc:raise ValueError(f"invalid query JSONL line {line_no}") from exc
        required={"qid","split","family","group_id","kind","query","filters","as_of"}
        if not isinstance(item,dict) or set(item)!=required:raise ValueError(f"invalid query fields on line {line_no}")
        qid=item["qid"]
        if not isinstance(qid,str) or not QID_RE.fullmatch(qid) or qid in seen:raise ValueError(f"invalid or duplicate qid: {qid}")
        if item["split"] not in {"dev","held_out"} or item["family"] not in FAMILIES:raise ValueError(f"invalid split/family for {qid}")
        if item["kind"] not in {"retrieval","no_answer"} or (item["kind"]=="no_answer")!=(item["family"]=="no_answer"):
            raise ValueError(f"invalid query kind for {qid}")
        if not isinstance(item["group_id"],str) or not item["group_id"]:raise ValueError(f"invalid group_id for {qid}")
        previous=groups.setdefault(item["group_id"],item["split"])
        if previous!=item["split"]:raise ValueError(f"group crosses Dev/Held-Out boundary: {item['group_id']}")
        if not isinstance(item["query"],str) or not item["query"].strip() or len(item["query"])>300:raise ValueError(f"invalid query text for {qid}")
        if not isinstance(item["filters"],dict) or set(item["filters"])-FILTERS:raise ValueError(f"invalid filters for {qid}")
        for field,limit in (("source_id",128),("department_type",64),("format",16)):
            if field in item["filters"] and (not isinstance(item["filters"][field],str) or not item["filters"][field] or len(item["filters"][field])>limit):
                raise ValueError(f"invalid {field} filter for {qid}")
        if "year" in item["filters"] and (type(item["filters"]["year"]) is not int or not 1900<=item["filters"]["year"]<=2100):raise ValueError(f"invalid year filter for {qid}")
        if "attachments_only" in item["filters"] and type(item["filters"]["attachments_only"]) is not bool:raise ValueError(f"invalid attachment filter for {qid}")
        if item["filters"].get("sort","relevance") not in {"relevance","newest"}:raise ValueError(f"invalid sort for {qid}")
        try:date.fromisoformat(item["as_of"])
        except (TypeError,ValueError):raise ValueError(f"invalid as_of for {qid}")
        seen.add(qid);rows.append(item)
    if not rows:raise ValueError("empty query set")
    if strict_design:
        if len(rows)!=60:raise ValueError("strict benchmark requires 60 queries")
        splits={s:sum(r["split"]==s for r in rows) for s in ("dev","held_out")}
        if splits!={"dev":36,"held_out":24}:raise ValueError("strict benchmark requires 36 Dev / 24 Held-Out")
        counts={f:sum(r["family"]==f for r in rows) for f in FAMILIES}
        if any(counts.get(f,0)!=10 for f in FAMILIES):raise ValueError("strict benchmark requires 10 queries per family")
        for family in FAMILIES:
            if sum(r["family"]==family and r["split"]=="dev" for r in rows)!=6 or sum(r["family"]==family and r["split"]=="held_out" for r in rows)!=4:
                raise ValueError(f"strict benchmark requires 6 Dev / 4 Held-Out for {family}")
    return rows

def read_qrels(path,queries,*,strict_design=False):
    """Read canonical four-column TREC qrels and enforce 0..3 grades."""
    return _parse_qrels(Path(path).read_text(encoding="utf-8"),queries,strict_design=strict_design)

def _parse_qrels(text,queries,*,strict_design):
    qids={q["qid"]:q for q in queries}
    from ir_measures import read_trec_qrels
    qrels=list(read_trec_qrels(StringIO(text)))
    seen=set();positive=defaultdict(int)
    for q in qrels:
        if q.query_id not in qids or qids[q.query_id]["kind"]!="retrieval":
            raise ValueError(f"qrels reference unknown or no-answer query: {q.query_id}")
        if not DOCID_RE.fullmatch(q.doc_id) or type(q.relevance) is not int or not 0<=q.relevance<=3:
            raise ValueError("qrels require 16-hex doc IDs and 0..3 relevance grades")
        key=(q.query_id,q.doc_id)
        if key in seen:raise ValueError("duplicate qrel")
        seen.add(key)
        if q.relevance>0:positive[q.query_id]+=1
    for q in queries:
        if q["kind"]=="retrieval" and not positive[q["qid"]]:
            raise ValueError(f"retrieval query lacks a positive qrel: {q['qid']}")
    if strict_design:
        # Reuse across queries in one split is valid; only cross-split reuse leaks.
        split_by_doc={}
        for q in qrels:
            split=qids[q.query_id]["split"]
            previous=split_by_doc.setdefault(q.doc_id,split)
            if previous!=split:raise ValueError("qrel document crosses Dev/Held-Out boundary")
    return qrels

def input_fingerprints(queries_text, qrels_text):
    """Hash UTF-8 with universal newlines (LF), preserving all other content."""
    def fingerprint(text):
        return digest(text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8"))
    return {"queries_sha256": fingerprint(queries_text), "qrels_sha256": fingerprint(qrels_text)}


@dataclass(frozen=True)
class VerifiedDataset:
    queries: list[dict]
    qrels: list
    metadata: dict


def load_dataset(manifest, queries_path, qrels_path, metadata_path):
    """Verify and parse the same input buffers before either backend is accessed."""
    metadata = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
    if not isinstance(metadata, dict) or any(
        metadata.get(key) != manifest[key] for key in ("snapshot_id", "corpus_sha256")
    ):
        raise ValueError("dataset metadata does not match the verified snapshot")
    dataset_id = metadata.get("dataset_id")
    if not isinstance(dataset_id, str) or not dataset_id.strip():
        raise ValueError("missing dataset_id")
    if metadata.get("judgment_type") not in JUDGMENT_TYPES:
        raise ValueError("invalid judgment type")
    queries_text = Path(queries_path).read_text(encoding="utf-8")
    qrels_text = Path(qrels_path).read_text(encoding="utf-8")
    for key, actual in input_fingerprints(queries_text, qrels_text).items():
        if key not in metadata:
            raise ValueError(f"missing {key}; regenerate the dataset with fingerprints")
        if metadata[key] != actual:
            raise ValueError(f"{key} mismatch against dataset metadata")
    queries = _parse_queries(queries_text, strict_design=True)
    qrels = _parse_qrels(qrels_text, queries, strict_design=True)
    for key, expected in (("query_count", len(queries)), ("qrel_count", len(qrels))):
        if type(metadata.get(key)) is not int or metadata[key] != expected:
            raise ValueError(f"{key} mismatch against dataset metadata")
    return VerifiedDataset(queries, qrels, metadata)


def build_query(item,limit=50):
    filters=item["filters"]
    return Query(text=item["query"],source_id=filters.get("source_id"),
        department_type=filters.get("department_type"),format=filters.get("format"),
        year=filters.get("year"),attachments_only=filters.get("attachments_only",False),
        sort=filters.get("sort","relevance"),offset=0,limit=limit,
        as_of=date.fromisoformat(item["as_of"]))


def compare_candidate_sets(left,right,queries,*,page_size=100):
    """Compare complete matching document-ID sets across backends, before ranking."""
    if left.context.snapshot_id!=right.context.snapshot_id:
        raise ValueError("candidate-set comparison requires the same snapshot")
    if type(page_size) is not int or not 1<=page_size<=100:raise ValueError("invalid page size")
    compared=0;documents=0
    for item in queries:
        base=build_query(item,page_size)
        def collect(engine):
            first=engine.search(base)
            if first.context!=engine.context:raise ValueError("candidate result context mismatch")
            total=first.total;ids=[h.document_id for h in first.hits]
            if len(ids)!=len(set(ids)):raise ValueError("duplicate document across candidate page")
            offset=first.next_offset
            while offset is not None and offset<total:
                page=engine.search(replace(base,offset=offset))
                if page.context!=engine.context or page.total!=total:raise ValueError("candidate page context/total drift")
                page_ids=[h.document_id for h in page.hits]
                if not page_ids or set(ids).intersection(page_ids):raise ValueError("invalid candidate pagination")
                ids.extend(page_ids);offset=page.next_offset
            if len(ids)!=total:raise ValueError("candidate pagination did not cover total")
            return total,set(ids)
        left_total,left_ids=collect(left);right_total,right_ids=collect(right)
        if left_total!=right_total or left_ids!=right_ids:
            raise ValueError(f"backend candidate-set mismatch for {item['qid']}: {left_total} vs {right_total}, intersection={len(left_ids&right_ids)}")
        compared+=1;documents+=left_total
    return {"queries_compared":compared,"matching_documents_across_queries":documents,
            "candidate_set_parity":True,"comparison":"complete paginated IDs before ranking"}

def write_trec_run(path,run_rows,tag):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}",tag):raise ValueError("invalid TREC run tag")
    lines=[]
    for qid,docid,rank in run_rows:
        score=100000-rank
        lines.append(f"{qid} Q0 {docid} {rank} {score:.6f} {tag}\n")
    Path(path).write_text("".join(lines),encoding="utf-8")

def pool_runs(run_paths,output,*,depth=50,blind_output=None):
    """Create an unlabeled, deduplicated pool plus a private system/rank audit."""
    if type(depth) is not int or not 1<=depth<=1000:raise ValueError("invalid pool depth")
    pooled=defaultdict(lambda:{"systems":set(),"ranks":{}})
    for run_path in run_paths:
        path=Path(run_path)
        for line_no,line in enumerate(path.read_text(encoding="utf-8").splitlines(),1):
            fields=line.split()
            if len(fields)!=6:raise ValueError(f"invalid TREC run line {path}:{line_no}")
            qid,_,docid,rank,score,tag=fields
            if fields[1]!="Q0" or not QID_RE.fullmatch(qid) or not DOCID_RE.fullmatch(docid) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}",tag):
                raise ValueError(f"invalid TREC run identity {path}:{line_no}")
            try:r=int(rank);v=float(score)
            except ValueError:raise ValueError(f"invalid TREC run score {path}:{line_no}")
            if r<1 or not math.isfinite(v):raise ValueError(f"invalid TREC run rank/score {path}:{line_no}")
            if r<=depth:
                item=pooled[(qid,docid)];item["systems"].add(tag)
                item["ranks"][tag]=min(r,item["ranks"].get(tag,r))
    rows=[]
    for (qid,docid),data in sorted(pooled.items()):
        rows.append({"qid":qid,"doc_id":docid,"systems":sorted(data["systems"]),
                     "ranks":dict(sorted(data["ranks"].items())),"relevance":None})
    Path(output).write_text("".join(json.dumps(r,sort_keys=True)+"\n" for r in rows),encoding="utf-8")
    if blind_output is not None:
        Path(blind_output).write_text("qid\tdoc_id\trelevance\n"+"".join(
            f"{r['qid']}\t{r['doc_id']}\t\n" for r in rows),encoding="utf-8")
    return {"candidate_count":len(rows),"query_count":len({r["qid"] for r in rows})}

def evaluate(engine,*,snapshot_id,backend,queries,qrels_path,run_path,report_path,tag,
             top_k=50,judgment_type="silver",strict_design=False):
    """Evaluate ad hoc inputs without claiming a verified dataset identity."""
    return _evaluate(engine,snapshot_id=snapshot_id,backend=backend,queries=queries,
        qrels=read_qrels(qrels_path,queries,strict_design=strict_design),
        run_path=run_path,report_path=report_path,tag=tag,top_k=top_k,
        judgment_type=judgment_type,strict_design=strict_design)


def evaluate_dataset(engine,dataset,*,backend,run_path,report_path,tag,top_k=50,candidate_set_parity=None):
    """Evaluate the checked inputs, even if the files change while starting HBase."""
    metadata=dataset.metadata
    fields={key:metadata[key] for key in ("dataset_id","corpus_sha256","queries_sha256","qrels_sha256")}
    if candidate_set_parity is not None:
        fields["candidate_set_parity"]=candidate_set_parity
    return _evaluate(engine,snapshot_id=metadata["snapshot_id"],backend=backend,
        queries=dataset.queries,qrels=dataset.qrels,run_path=run_path,report_path=report_path,
        tag=tag,top_k=top_k,judgment_type=metadata["judgment_type"],strict_design=True,
        report_fields=fields)


def _evaluate(engine,*,snapshot_id,backend,queries,qrels,run_path,report_path,tag,
              top_k,judgment_type,strict_design,report_fields=None):
    """Execute one immutable backend and report standard TREC metrics per split."""
    if (engine.context.snapshot_id,engine.context.backend)!=(snapshot_id,backend):
        raise ValueError("evaluation backend/snapshot mismatch")
    if type(top_k) is not int or not 50<=top_k<=100:raise ValueError("top_k must be 50..100")
    if judgment_type not in JUDGMENT_TYPES:raise ValueError("invalid judgment type")
    run_rows=[];scored=[];totals={}
    from ir_measures import ScoredDoc
    for item in queries:
        result=engine.search(build_query(item,top_k))
        if result.context!=engine.context:raise ValueError("retrieval result context mismatch")
        if item["kind"]=="no_answer":
            totals[item["qid"]]=result.total
        previous=set()
        for rank,hit in enumerate(result.hits,1):
            if hit.document_id in previous:raise ValueError("duplicate document in retrieval run")
            previous.add(hit.document_id)
            run_rows.append((item["qid"],hit.document_id,rank))
            scored.append(ScoredDoc(item["qid"],hit.document_id,float(100000-rank)))
    write_trec_run(run_path,run_rows,tag)
    from ir_measures import nDCG,RR,Recall,Judged,calc_aggregate
    qrel_by_query=defaultdict(dict)
    for q in qrels:qrel_by_query[q.query_id][q.doc_id]=q.relevance
    run_by_query=defaultdict(list)
    for qid,docid,rank in run_rows:run_by_query[qid].append((docid,rank))
    from ir_measures import nDCG,RR,Recall,Judged,calc_aggregate
    measures=[nDCG@10,RR(rel=2)@10,Recall@50,Judged@50]

    def summarize(selected):
        selected=set(selected)
        selected_qrels=[q for q in qrels if q.query_id in selected]
        selected_run=[r for r in scored if r.query_id in selected]
        result={"retrieval_queries":len(selected),"qrel_count":len(selected_qrels),
                "returned":sum(len(run_by_query[qid]) for qid in selected)}
        if not selected_qrels or not selected_run:
            result["metrics_unavailable"]=True
            return result
        aggregate=calc_aggregate(measures,selected_qrels,selected_run)
        result.update({str(m):float(v) for m,v in aggregate.items()})
        stale=[];judged=[]
        for qid in selected:
            for docid,_ in run_by_query[qid][:5]:
                if docid in qrel_by_query[qid]:
                    judged.append(qrel_by_query[qid][docid])
                    if qrel_by_query[qid][docid]==1:stale.append(1)
        result["top5_stale_rate_among_judged"]=sum(stale)/len(judged) if judged else None
        result["top5_judged_rate"]=len(judged)/max(1,sum(min(5,len(run_by_query[qid])) for qid in selected))
        return result

    metrics={}
    for split in ("dev","held_out"):
        selected={q["qid"] for q in queries if q["split"]==split and q["kind"]=="retrieval"}
        metrics[split]=summarize(selected)
    metrics["by_family"]={}
    for family in sorted({q["family"] for q in queries}):
        metrics["by_family"][family]={}
        for split in ("dev","held_out"):
            selected={q["qid"] for q in queries if q["family"]==family and q["split"]==split}
            if family=="no_answer":
                nonempty=sum(totals.get(qid,0)>0 for qid in selected)
                metrics["by_family"][family][split]={"queries":len(selected),
                    "nonempty_queries":nonempty,
                    "nonempty_result_rate":nonempty/len(selected) if selected else None}
            else:
                metrics["by_family"][family][split]=summarize(selected)
    negative=[q for q in queries if q["kind"]=="no_answer"]
    metrics["no_answer"]={"queries":len(negative),
        "nonempty_result_rate":sum(totals.get(q["qid"],0)>0 for q in negative)/len(negative) if negative else None,
        "nonempty_queries":sum(totals.get(q["qid"],0)>0 for q in negative)}
    report={"snapshot_id":snapshot_id,"backend":backend,"run_tag":tag,"top_k":top_k,
        "query_count":len(queries),"qrel_count":len(qrels),"qrels_grade_scale":"0=irrelevant,1=stale/weak,2=relevant,3=authoritative",
        "judgment_type":judgment_type,"strict_design":strict_design,
        "metrics":metrics,"no_answer_totals":totals}
    if report_fields:report.update(report_fields)
    Path(report_path).write_text(json.dumps(report,ensure_ascii=False,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    return report
