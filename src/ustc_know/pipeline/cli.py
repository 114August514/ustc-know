"""Explicit cluster operations; all write targets are isolated by Run."""
import argparse
import json
from pathlib import Path
from dataclasses import asdict

from ustc_know.corpus.snapshot import verify_snapshot
from .batch import Run,kafka_to_hdfs
from .hbase import RestStore,publish,load_postings


def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="command",required=True)
    transfer=sub.add_parser("transfer")
    transfer.add_argument("snapshot",type=Path)
    transfer.add_argument("--bootstrap",required=True)
    transfer.add_argument("--hdfs-bin",type=Path,required=True)
    hbase=sub.add_parser("hbase-publish")
    hbase.add_argument("snapshot",type=Path)
    hbase.add_argument("--attempt",required=True)
    hbase.add_argument("--postings",type=Path,required=True)
    hbase.add_argument("--endpoint",required=True)
    args=parser.parse_args()
    if args.command=="transfer":
        run,receipt=kafka_to_hdfs(args.snapshot,args.bootstrap,args.hdfs_bin)
        print(json.dumps({"run":asdict(run),"receipt":asdict(receipt),"hdfs":run.hdfs,"table":run.table}))
    else:
        m=verify_snapshot(args.snapshot)
        run=Run(m["snapshot_id"],m["kind"],args.attempt)
        store=RestStore(args.endpoint,run.table)
        try:
            meta=publish(store,run,args.snapshot,load_postings(args.postings))
        finally:
            store.close()
        print(json.dumps({"run":asdict(run),"table":run.table,"term_count":meta["term_count"],"posting_count":meta["posting_count"]}))


if __name__=="__main__":
    main()
