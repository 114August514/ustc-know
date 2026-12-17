"""Run a standard TREC/ir_measures evaluation against one explicit V2 backend."""
import argparse
import json
from pathlib import Path

from ustc_know.corpus.snapshot import verify_snapshot
from ustc_know.evaluation.ir import read_queries,read_qrels,evaluate
from ustc_know.retrieval.sqlite import SQLiteRetrieval,verify_index

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--backend",choices=("sqlite","hbase"),required=True)
    p.add_argument("--snapshot",type=Path,required=True)
    p.add_argument("--index",type=Path)
    p.add_argument("--endpoint")
    p.add_argument("--table")
    p.add_argument("--queries",type=Path,required=True)
    p.add_argument("--qrels",type=Path,required=True)
    p.add_argument("--dataset-metadata",type=Path,required=True)
    p.add_argument("--run-out",type=Path,required=True)
    p.add_argument("--report-out",type=Path,required=True)
    p.add_argument("--tag",required=True)
    p.add_argument("--top-k",type=int,default=50)
    args=p.parse_args()
    manifest=verify_snapshot(args.snapshot)
    metadata=json.loads(args.dataset_metadata.read_text(encoding="utf-8"))
    if metadata.get("snapshot_id")!=manifest["snapshot_id"] or metadata.get("corpus_sha256")!=manifest["corpus_sha256"]:
        raise SystemExit("dataset metadata does not match the verified snapshot")
    queries=read_queries(args.queries,strict_design=True)
    qrels=read_qrels(args.qrels,queries,strict_design=True)
    if (len(queries)!=metadata.get("query_count") or len(qrels)!=metadata.get("qrel_count")
        or metadata.get("judgment_type") not in {"silver","gold","mixed"}):
        raise SystemExit("dataset metadata/query/qrels mismatch")
    args.run_out.parent.mkdir(parents=True,exist_ok=True)
    args.report_out.parent.mkdir(parents=True,exist_ok=True)
    store=None
    try:
        if args.backend=="sqlite":
            if args.index is None:raise SystemExit("--index is required for SQLite")
            verify_index(args.index,manifest)
            engine=SQLiteRetrieval(args.index,manifest["snapshot_id"])
        else:
            if not args.endpoint or not args.table:raise SystemExit("--endpoint and --table are required for HBase")
            from ustc_know.pipeline.hbase import RestStore
            from ustc_know.retrieval.hbase import HBaseRetrieval
            store=RestStore(args.endpoint,args.table)
            engine=HBaseRetrieval(store,manifest["snapshot_id"])
        report=evaluate(engine,snapshot_id=manifest["snapshot_id"],backend=args.backend,
            queries=queries,qrels_path=args.qrels,run_path=args.run_out,report_path=args.report_out,
            tag=args.tag,top_k=args.top_k,judgment_type=metadata["judgment_type"],strict_design=True)
        report["dataset_id"]=metadata.get("dataset_id")
        report["corpus_sha256"]=manifest["corpus_sha256"]
        args.report_out.write_text(json.dumps(report,ensure_ascii=False,sort_keys=True,indent=2)+"\n",encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False,indent=2))
    finally:
        if store is not None:store.close()

if __name__=="__main__":main()
