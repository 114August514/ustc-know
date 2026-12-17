"""Run a standard TREC/ir_measures evaluation against one explicit V2 backend."""
import argparse
import json
from pathlib import Path

from ustc_know.corpus.snapshot import verify_snapshot
from ustc_know.evaluation.ir import load_dataset,load_diagnostic_dataset,evaluate_dataset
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
    p.add_argument("--protocol",choices=("silver_v14_legacy","diagnostic_v1"),default="silver_v14_legacy")
    p.add_argument("--run-out",type=Path,required=True)
    p.add_argument("--run-manifest-out",type=Path,help="execution receipt path (default: <run-out>.manifest.json)")
    p.add_argument("--report-out",type=Path,required=True)
    p.add_argument("--tag",required=True)
    p.add_argument("--top-k",type=int,default=50)
    args=p.parse_args()
    manifest=verify_snapshot(args.snapshot)
    try:
        loader=load_dataset if args.protocol=="silver_v14_legacy" else load_diagnostic_dataset
        dataset=loader(manifest,args.queries,args.qrels,args.dataset_metadata)
    except ValueError as exc:
        p.error(str(exc))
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
        report=evaluate_dataset(engine,dataset,backend=args.backend,run_path=args.run_out,
            report_path=args.report_out,tag=args.tag,top_k=args.top_k,
            run_manifest_path=args.run_manifest_out)
        print(json.dumps(report,ensure_ascii=False,indent=2))
    finally:
        if store is not None:store.close()

if __name__=="__main__":main()
