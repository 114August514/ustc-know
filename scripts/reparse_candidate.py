"""Reparse local attachments into a private checkpoint cache for candidate builds."""
import argparse, collections, concurrent.futures, json, os, time
from pathlib import Path
from dataclasses import asdict
from ustc_know.corpus.snapshot import verify_snapshot, encoded
from ustc_know.corpus.candidate import atomic_once, parser_fingerprint, selected_for_reparse
from ustc_know.knowledge.files import resolve, file_hash
from ustc_know.knowledge.parsing import parse_file, Budget

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--snapshot",type=Path,required=True)
    ap.add_argument("--files-root",type=Path,required=True)
    ap.add_argument("--cache",type=Path,required=True)
    ap.add_argument("--workers",type=int,default=4)
    ap.add_argument("--selection",choices=("all","recovery"),default="all")
    args=ap.parse_args()
    if not 1<=args.workers<=6:raise ValueError("workers must be 1–6")
    os.umask(0o077)
    m=verify_snapshot(args.snapshot)
    rows=[json.loads(x) for x in (args.snapshot/"documents.jsonl").read_text().splitlines()]
    todo=[r for r in rows if selected_for_reparse(r,args.selection)]
    args.cache.mkdir(parents=True,exist_ok=True,mode=0o700)
    budget=Budget()
    atomic_once(args.cache/".context",encoded({"snapshot_id":m["snapshot_id"],"parser_fingerprint":parser_fingerprint(),"budget":asdict(budget)}))
    def one(r):
        key=r["document_id"];p=resolve(args.files_root,r)
        if p is None or p.stat().st_size!=r["file_size"]:
            return {"document_id":key,"status":"unavailable","body":"","reasons":["missing_or_size_mismatch"],"units":0}
        sha=file_hash(p)
        target=args.cache/(key+".json")
        if target.exists():
            cached=json.loads(target.read_bytes())
            if cached["file_sha256"]!=sha or cached["snapshot_id"]!=m["snapshot_id"] or cached["budget"]!=asdict(budget):raise ValueError("cache context mismatch")
            return cached
        out=parse_file(p,r["format"],budget)
        if file_hash(p)!=sha:raise ValueError("file changed during parse")
        result={"document_id":key,"snapshot_id":m["snapshot_id"],"file_sha256":sha,"budget":asdict(budget),**asdict(out)}
        atomic_once(target,encoded(result))
        return result
    counts=collections.Counter();start=time.perf_counter()
    # Start slow OCR and Office work early; all results remain local.
    todo.sort(key=lambda r:(0 if r["format"]=="pdf" and r["parse_status"]=="unreadable_scan" else 1 if r["format"] in {"doc","ppt","zip"} else 2,r["document_id"]))
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs={pool.submit(one,r):r for r in todo}
        for i,job in enumerate(concurrent.futures.as_completed(jobs),1):
            result=job.result();counts[result["status"]]+=1
            if i%100==0 or i==len(todo):print(json.dumps({"done":i,"total":len(todo),"elapsed":round(time.perf_counter()-start,1),"statuses":dict(counts)}),flush=True)
    print(json.dumps({"snapshot_id":m["snapshot_id"],"total":len(todo),"statuses":dict(counts),"elapsed":round(time.perf_counter()-start,1)}),flush=True)

if __name__=="__main__":main()
