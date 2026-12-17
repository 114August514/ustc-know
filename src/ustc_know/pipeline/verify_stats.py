"""Cross-check raw snapshot, MR and Spark Parquet (plus optional Hive TSV)."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from ustc_know.corpus.snapshot import verify_snapshot, encoded


def expected_stats(snapshot):
    with (snapshot/"documents.jsonl").open() as stream:
        return Counter((r["source_id"],r["format"],r["parse_status"]) for r in map(json.loads,stream))


def parse_tsv(lines):
    rows={}
    for line in lines:
        parts=line.rstrip("\n").split("\t")
        if len(parts)!=4 or tuple(parts[:3]) in rows or int(parts[3])<=0:
            raise ValueError("invalid statistics TSV")
        rows[tuple(parts[:3])]=int(parts[3])
    return rows


def main():
    from pyspark.sql import SparkSession
    p=argparse.ArgumentParser()
    p.add_argument("--snapshot",type=Path,required=True)
    p.add_argument("--spark-output",required=True)
    p.add_argument("--mr-output",required=True)
    p.add_argument("--hive-tsv",type=Path)
    args=p.parse_args()
    m=verify_snapshot(args.snapshot)
    expected=expected_stats(args.snapshot)
    spark=SparkSession.builder.appName("ustc-v2-verify-stats").getOrCreate()
    try:
        sc=spark.sparkContext
        mr=parse_tsv(sc.textFile(args.mr_output.rstrip("/")+"/part-*").toLocalIterator())
        df=spark.read.parquet(args.spark_output.rstrip("/")+"/documents")
        grouped=df.groupBy("source_id","format","parse_status").count().collect()
        stats={(r.source_id,r.format,r.parse_status):r["count"] for r in grouped}
        stored=spark.read.parquet(args.spark_output.rstrip("/")+"/stats").collect()
        stored_stats={(r.source_id,r.format,r.parse_status):r["count"] for r in stored}
        sha=hashlib.sha256()
        count=0
        for row in df.orderBy("document_id").toLocalIterator():
            rec=row.asDict(recursive=True)
            if rec.pop("snapshot_id")!=m["snapshot_id"]:
                raise ValueError("Parquet snapshot mismatch")
            sha.update(encoded(rec))
            count+=1
        if count!=m["document_count"] or sha.hexdigest()!=m["corpus_sha256"]:
            raise ValueError("Parquet identity/content mismatch")
        if mr!=expected or stats!=expected or stored_stats!=expected or len(stored)!=len(expected):
            raise ValueError("MR/Spark statistics mismatch")
        if args.hive_tsv and parse_tsv(args.hive_tsv.read_text().splitlines())!=expected:
            raise ValueError("Hive statistics mismatch")
        print(json.dumps({"snapshot_id":m["snapshot_id"],"documents":m["document_count"],
                          "groups":len(expected),"mr":True,"spark":True,"hive":bool(args.hive_tsv)}))
    finally:
        spark.stop()


if __name__=="__main__":
    main()
