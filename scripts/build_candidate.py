"""Build a private candidate from a complete reparse cache and compare retrieval."""
from __future__ import annotations
import argparse, collections, hashlib, json, os, statistics, time
from pathlib import Path
from datetime import date
from dataclasses import asdict
from ustc_know.corpus.snapshot import verify_snapshot, build_snapshot, encoded, digest
from ustc_know.corpus.candidate import choose,to_raw,has_text,atomic_once,parser_fingerprint,selected_for_reparse
from ustc_know.knowledge.files import inventory,build_inventory
from ustc_know.knowledge.parsing import Budget
from ustc_know.knowledge.index import build_knowledge,Knowledge
from ustc_know.knowledge.evidence import Evidence,check_evidence
from ustc_know.retrieval.sqlite import build_index,verify_index,SQLiteRetrieval
from ustc_know.retrieval.contract import Query
from ustc_know.retrieval.analyzer import normalize, matches

QUERIES=("保研","推免","转专业","选课","退课","大研","GPA","绩点","郭沫若奖学金","寒假","体测","图书馆座位","医保报销","校车",
         "奖学金申请表","申请材料","培养方案","课程开设申请表","基层就业资助","助学项目")
def rows(path):return [json.loads(x) for x in (path/"documents.jsonl").read_text().splitlines()]
def stats(recs):
    attachments=[r for r in recs if r["format"]!="html"]
    return {"documents":len(recs),"attachments":len(attachments),"attachments_with_text":sum(has_text(r["body"]) for r in attachments),
            "attachment_chars":sum(len(r["body"]) for r in attachments),"parse_status":dict(collections.Counter(r["parse_status"] for r in attachments))}
def main():
    ap=argparse.ArgumentParser()
    for arg in ("snapshot","index","knowledge","files-root","cache","output"):
        ap.add_argument("--"+arg,type=Path,required=True)
    ap.add_argument("--parser-revision",required=True)
    ap.add_argument("--selection",choices=("all","recovery"),default="all")
    ap.add_argument("--as-of",type=date.fromisoformat,required=True)
    a=ap.parse_args();os.umask(0o077)
    a.output.mkdir(parents=True,exist_ok=True,mode=0o700)
    base=verify_snapshot(a.snapshot);verify_index(a.index,base)
    old=rows(a.snapshot);files=inventory(a.snapshot,a.files_root)
    if files["missing"] or files["size_mismatch"]:raise ValueError("incomplete file inventory")
    expected={r["document_id"] for r in old if r["format"]!="html"}
    if json.loads((a.cache/".context").read_bytes())!={"snapshot_id":base["snapshot_id"],"parser_fingerprint":parser_fingerprint(),"budget":asdict(Budget())}:raise ValueError("parser cache fingerprint mismatch")
    cached={p.stem for p in a.cache.glob("*.json")}
    required={r["document_id"] for r in old if selected_for_reparse(r,a.selection)}
    if set(files["files"])!=expected or not required<=cached<=expected:raise ValueError("incomplete or excess reparse cache")
    new=[];decisions=[];cache_hash=hashlib.sha256()
    for r in old:
        key=r["document_id"]
        if key not in expected:
            new.append(r);continue
        if key not in cached:
            new.append(r)
            decisions.append(dict(document_id=key,format=r["format"],action="retain_unreparsed_complete",old_status=r["parse_status"],reparse_status=None,selected_status=r["parse_status"],old_chars=len(r["body"]),new_chars=None,selected_chars=len(r["body"]),file_sha256=files["files"][key]["sha256"],old_body_sha256=r["body_sha256"],selected_body_sha256=r["body_sha256"],reasons=[]))
            continue
        raw=(a.cache/(key+".json")).read_bytes();p=json.loads(raw);cache_hash.update(raw)
        if p["snapshot_id"]!=base["snapshot_id"] or p["document_id"]!=key or p["file_sha256"]!=files["files"][key]["sha256"] or p["budget"]!=asdict(Budget()):
            raise ValueError("reparse cache context mismatch")
        selected,action=choose(r,p)
        if any(selected[k]!=r[k] for k in r if k not in {"body","body_sha256","parse_status","parse_note"}):raise ValueError("metadata drift")
        new.append(selected)
        decisions.append(dict(document_id=key,format=r["format"],action=action,old_status=r["parse_status"],reparse_status=p["status"],
            selected_status=selected["parse_status"],old_chars=len(r["body"]),new_chars=len(p["body"]),selected_chars=len(selected["body"]),
            file_sha256=p["file_sha256"],old_body_sha256=r["body_sha256"],selected_body_sha256=selected["body_sha256"],reasons=p["reasons"]))
    source=a.output/"candidate-input.jsonl";atomic_once(source,b"".join(encoded(to_raw(r)) for r in new))
    atomic_once(a.output/"decisions.jsonl",b"".join(encoded(x) for x in decisions))
    print(json.dumps({"stage":"selection","actions":dict(collections.Counter(x["action"] for x in decisions)),"old":stats(old),"candidate":stats(new)},ensure_ascii=False),flush=True)
    t=time.perf_counter();snapshot=build_snapshot(source,a.output/"snapshots",base["kind"]);m=verify_snapshot(snapshot)
    if m["source_counts"]!=base["source_counts"] or m["document_count"]!=base["document_count"]:raise ValueError("identity/coverage drift")
    if rows(snapshot)!=new:raise ValueError("canonical roundtrip mismatch")
    print(json.dumps({"stage":"snapshot","snapshot":str(snapshot),"seconds":round(time.perf_counter()-t,3)}),flush=True)
    t=time.perf_counter();index=build_index(snapshot,a.output/"indexes");verify_index(index,m)
    print(json.dumps({"stage":"index","index":str(index),"bytes":index.stat().st_size,"seconds":round(time.perf_counter()-t,3)}),flush=True)
    t=time.perf_counter();knowledge=build_knowledge(snapshot,a.output/"knowledge");build_inventory(snapshot,a.files_root,a.output/"knowledge")
    old_engine=SQLiteRetrieval(a.index,base["snapshot_id"]);new_engine=SQLiteRetrieval(index,m["snapshot_id"])
    old_k=Knowledge(a.knowledge,base,old_engine);new_k=Knowledge(knowledge,m,new_engine)
    by_id={r["document_id"]:r for r in new};spans=0;contacts=0
    for k,row in new_k.rows.items():
        for event in row["deadlines"]:
            if not check_evidence(by_id[k],Evidence(**event["evidence"])):raise ValueError("invalid evidence")
            spans+=1
        for event in row["contacts"]:
            if not check_evidence(by_id[k],Evidence(**event)):raise ValueError("invalid contact evidence")
            contacts+=1
    print(json.dumps({"stage":"knowledge","path":str(knowledge),"seconds":round(time.perf_counter()-t,3),"verified_deadline_spans":spans}),flush=True)
    results=[]
    for attachments in (False,True):
        for q in QUERIES:
            query=Query(q,attachments_only=attachments,limit=10,as_of=a.as_of)
            o=old_engine.search(query);n=new_engine.search(query)
            times=[[],[]]
            for i in range(5):
                for j,engine in enumerate((old_engine,new_engine) if i%2==0 else (new_engine,old_engine)):
                    t=time.perf_counter();engine.search(query);times[j if i%2==0 else 1-j].append((time.perf_counter()-t)*1000)
            old_ids={h.document_id for h in o.hits};new_ids={h.document_id for h in n.hits}
            results.append(dict(query=q,attachments_only=attachments,old_total=o.total,new_total=n.total,top10_overlap=len(old_ids&new_ids),
                old_top10=[asdict(h) for h in o.hits],new_top10=[asdict(h) for h in n.hits],
                old_p50_ms=round(statistics.median(times[0]),3),new_p50_ms=round(statistics.median(times[1]),3)))
    # Body-only recovery probes; not a human relevance benchmark.
    probes=[];used=set();old_by_id={r["document_id"]:r for r in old}
    def rank(engine,q,rec):
        offset=0
        while True:
            out=engine.search(Query('"'+q+'"',source_id=rec["source_id"],format=rec["format"],limit=100,offset=offset,as_of=a.as_of))
            for j,h in enumerate(out.hits,offset+1):
                if h.document_id==rec["document_id"]:return j
            if out.next_offset is None:return None
            offset=out.next_offset
    for decision in decisions:
        if decision["action"]!="recover_empty":continue
        r=by_id[decision["document_id"]]
        if r["source_type"]=="restricted":continue
        for q in QUERIES:
            n=normalize(q)
            if q in used or matches(n,normalize(r["title"])) or matches(n,normalize(old_by_id[r["document_id"]]["body"])) or not matches(n,normalize(r["body"])):continue
            old_rank=rank(old_engine,q,r);new_rank=rank(new_engine,q,r)
            if old_rank is None and new_rank is not None:
                probes.append(dict(query=q,document_id=r["document_id"],source_id=r["source_id"],format=r["format"],old_rank=old_rank,new_rank=new_rank))
                used.add(q);break
        if len(probes)>=10:break
    # Both old artifacts are reverified after the candidate is built.
    if verify_snapshot(a.snapshot)!=base:raise ValueError("baseline mutated")
    verify_index(a.index,base)
    report=dict(parent_snapshot_id=base["snapshot_id"],candidate_snapshot_id=m["snapshot_id"],candidate_corpus_sha256=m["corpus_sha256"],
        parser_revision=a.parser_revision,selection=a.selection,reparsed_documents=len(cached),parser_fingerprint=parser_fingerprint(),reparse_cache_sha256=cache_hash.hexdigest(),as_of=a.as_of.isoformat(),
        original=stats(old),candidate=stats(new),actions=dict(collections.Counter(x["action"] for x in decisions)),
        recovered_by_format=dict(collections.Counter(x["format"] for x in decisions if x["action"]=="recover_empty")),
        feeds={k:{"old":old_k.feed(a.as_of,k)["total"],"new":new_k.feed(a.as_of,k)["total"]} for k in ("deadline","undated_deadline","form")},
        queries=results,body_only_recovery_probes=probes,verified_deadline_spans=spans,verified_contact_spans=contacts,baseline_reverified=True,
        limitation="Candidate only; no human relevance labels, no HBase, no release; non-superset reparse text retained in private cache for review; previous snapshot text selected instead.")
    # Repeated runs can vary in measured latency: write distinct run reports.
    report_path=a.output/("comparison-"+str(time.time_ns())+".json");atomic_once(report_path,encoded(report))
    print(json.dumps({"stage":"comparison","report":str(report_path),"summary":{k:v for k,v in report.items() if k!="queries"},
        "queries":[{k:v for k,v in r.items() if k not in {"old_top10","new_top10"}} for r in results]},ensure_ascii=False),flush=True)

if __name__=="__main__":main()
