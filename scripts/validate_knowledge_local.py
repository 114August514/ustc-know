"""Aggregate-only local acceptance; never commit corpus or file inventory."""
import argparse,collections,hashlib,json,statistics,tempfile,time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from ustc_know.corpus.snapshot import build_snapshot,verify_snapshot
from ustc_know.knowledge.index import build_knowledge,Knowledge
from ustc_know.knowledge.evidence import Evidence,check_evidence
from ustc_know.knowledge.files import build_inventory,load_inventory,Files,resolve
from ustc_know.knowledge.parsing import parse_file
from ustc_know.retrieval.sqlite import build_index,SQLiteRetrieval,verify_index

def emit(**value):
    print(json.dumps(value,ensure_ascii=False,sort_keys=True),flush=True)

def preview_test(root):
    from docx import Document
    with tempfile.TemporaryDirectory(dir=root,prefix=".preview-validation-") as tmp:
        tmp=Path(tmp);source=tmp/"files";(source/"synthetic").mkdir(parents=True)
        url="https://example.edu.cn/synthetic.docx"
        key=hashlib.sha1(url.encode()).hexdigest()[:16]
        p=source/"synthetic"/(key+".docx")
        doc=Document();doc.add_paragraph("Synthetic preview validation");doc.save(p)
        raw={"doc_id":key,"canonical_url":url,"site_id":"synthetic","site_name":"Synthetic","dept_type":"college","doc_type":"docx","title":"Synthetic document","collected_at":"2026-01-02T00:00:00Z","published_at":"2026-01-01","content_text":"Synthetic preview validation","file_size":p.stat().st_size,"parse_status":"complete"}
        inp=tmp/"input.jsonl";inp.write_text(json.dumps(raw)+"\n")
        s=build_snapshot(inp,tmp/"snapshots","smoke");m=verify_snapshot(s)
        svc=Knowledge(build_knowledge(s,tmp/"knowledge"),m,SQLiteRetrieval(build_index(s,tmp/"index"),s.name))
        files=Files(svc,source,load_inventory(build_inventory(s,source,tmp/"knowledge"),m))
        start=time.perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            paths=list(pool.map(lambda _:files.preview(key,tmp/"previews",trusted_local=True),range(4)))
        if paths[0] is None or len(set(paths))!=1 or not paths[0].read_bytes().startswith(b"%PDF-"):
            raise ValueError("actual preview failed")
        emit(preview="real_synthetic_docx",concurrent_requests=4,unique_results=1,seconds=round(time.perf_counter()-start,3))

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--snapshot",type=Path,required=True)
    ap.add_argument("--index",type=Path,required=True)
    ap.add_argument("--artifact-root",type=Path,required=True)
    ap.add_argument("--files-root",type=Path,required=True)
    ap.add_argument("--as-of",type=date.fromisoformat,required=True)
    ap.add_argument("--reparse",action="store_true")
    ap.add_argument("--preview-test",action="store_true")
    args=ap.parse_args()
    s=args.snapshot;m=verify_snapshot(s);verify_index(args.index,m)
    start=time.perf_counter();p=build_knowledge(s,args.artifact_root)
    seconds=time.perf_counter()-start
    svc=Knowledge(p,m,SQLiteRetrieval(args.index,s.name))
    rows=svc.rows.values()
    emit(stage="knowledge",kind=m["kind"],documents=len(rows),seconds=round(seconds,3),bytes=p.stat().st_size,
         form_candidates=sum(r["is_form"] for r in rows),deadline_candidates=sum(len(r["deadlines"]) for r in rows),
         explicit_dates=sum(e["date"] is not None for r in rows for e in r["deadlines"]),
         explicit_times=sum(e["time"] is not None for r in rows for e in r["deadlines"]),
         parent_urls=sum(bool(r["parent_url"]) for r in rows),indexed_parents=sum(bool(r["parent_id"]) for r in rows),
         revision_candidates=sum(len(r["newer_versions"]) for r in rows))
    records=[json.loads(l) for l in (s/"documents.jsonl").open()]
    n=0
    for r in records:
        row=svc.rows[r["document_id"]]
        for e in [x["evidence"] for x in row["deadlines"]]+row["contacts"]:
            if not check_evidence(r,Evidence(**e)):raise ValueError("bad evidence")
            n+=1
    emit(stage="evidence",verified=n)
    for kind in ("deadline","form"):
        times=[]
        for _ in range(30):
            t=time.perf_counter();res=svc.feed(args.as_of,kind);times.append((time.perf_counter()-t)*1000)
        emit(stage="feed",kind=kind,candidates=res["total"],p50_ms=round(statistics.median(times),3),p95_ms=round(sorted(times)[28],3))
    t=time.perf_counter();meta=load_inventory(build_inventory(s,args.files_root,args.artifact_root),m)
    emit(stage="files",matched=len(meta["files"]),missing=meta["missing"],size_mismatch=meta["size_mismatch"],seconds=round(time.perf_counter()-t,3))
    if args.reparse:
        for fmt in ("xlsx","docx","pdf","xls","pptx"):
            selected=[r for r in records if r["format"]==fmt and r["document_id"] in meta["files"]]
            if fmt!="xlsx":selected=sorted((r for r in selected if r["source_type"]!="restricted"),key=lambda r:r["file_size"])[:3]
            counts=collections.Counter();reasons=collections.Counter()
            for r in selected:
                parsed=parse_file(resolve(args.files_root,r),fmt)
                counts[parsed.status]+=1;reasons.update(parsed.reasons)
            emit(stage="reparse",format=fmt,documents=len(selected),status=dict(counts),reasons=dict(reasons))
    if args.preview_test:preview_test(args.artifact_root)

if __name__=="__main__":main()
