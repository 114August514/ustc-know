"""Immutable release receipt: only after all component checks agree.

This is an evidence record, not a mutable active pointer or a public release.
"""
from dataclasses import asdict
from pathlib import Path
import os
import tempfile
from ustc_know.corpus.snapshot import encoded,digest
from .batch import Run,Receipt
from .hbase import VERSION
from ustc_know.retrieval.analyzer import ANALYZER_VERSION

def release_payload(run:Run,manifest:dict,transfer:Receipt,stats:dict,hbase:dict,sqlite:dict,parity:dict):
    if (run.snapshot_id,run.kind)!=(manifest["snapshot_id"],manifest["kind"]):
        raise ValueError("release run mismatch")
    n=manifest["document_count"]
    if transfer!=Receipt(n,manifest["corpus_sha256"]):
        raise ValueError("transfer mismatch")
    if stats.get("snapshot_id")!=run.snapshot_id or stats.get("documents")!=n or not all(stats.get(k) is True for k in ("mr","spark","hive")) or stats.get("groups",0)<1:
        raise ValueError("statistics gates incomplete")
    if hbase.get("run")!=asdict(run) or hbase.get("manifest")!=manifest or hbase.get("index_version")!=VERSION or hbase.get("analyzer_version")!=ANALYZER_VERSION:
        raise ValueError("HBase gate mismatch")
    if sqlite.get("snapshot_id")!=run.snapshot_id or sqlite.get("document_count")!=n or sqlite.get("verified") is not True:
        raise ValueError("SQLite gate mismatch")
    if parity.get("snapshot_id")!=run.snapshot_id or parity.get("complete_id_sets") is not True or parity.get("queries",0)<1:
        raise ValueError("retrieval gate incomplete")
    return {"version":1,"run":asdict(run),"snapshot":manifest,"transfer":asdict(transfer),
            "stats":stats,"hbase_commit_sha256":digest(encoded(hbase)),
            "hbase_table":run.table,"hbase_rows":hbase["row_count"],
            "sqlite":sqlite,"parity":parity,"distribution":"local_only"}

def publish_release(root:Path,payload:dict):
    data=encoded(payload)
    run=Run(**payload["run"])
    target=root/run.kind/run.snapshot_id/run.attempt/"release.json"
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd,name=tempfile.mkstemp(dir=target.parent,prefix=".release-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        os.link(name,target)
    finally:
        Path(name).unlink(missing_ok=True)
    return target
