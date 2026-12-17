"""Spark computation: canonical JSONL -> Parquet documents, full postings and statistics.

Run with spark-submit and PYTHONPATH=src (ship source to workers in a cluster).
No Spark import at module load in normal library usage.
"""
import argparse
import json
from pathlib import Path

from ustc_know.corpus.snapshot import encoded
from ustc_know.pipeline.postings import contributions, pack_shard, pack_term, shard_key, term_key


def main():
    from pyspark.sql import SparkSession
    from pyspark.sql.functions import lit
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if not all(v.startswith(("file://", "hdfs://")) for v in (args.input,args.output)):
        raise ValueError("explicit file:// or hdfs:// URI required")
    m = json.loads(args.manifest.read_text())
    spark = SparkSession.builder.appName("ustc-v2-index").getOrCreate()
    sc = spark.sparkContext
    output = args.output.rstrip("/")
    try:
        # Input is already verified at Kafka/HDFS gate; recompute canonical hash
        # independently here, using sorted IDs and streaming driver iterator.
        docs = sc.textFile(args.input).map(json.loads).keyBy(lambda r: r["document_id"]).persist()
        import hashlib
        sha = hashlib.sha256()
        prev = None
        count = 0
        for key, rec in docs.sortByKey().toLocalIterator():
            if key == prev:
                raise ValueError("duplicate document")
            prev = key
            count += 1
            sha.update(encoded(rec))
        if count != m["document_count"] or sha.hexdigest() != m["corpus_sha256"]:
            raise ValueError("Spark input differs from snapshot")
        frame = spark.read.json(args.input).withColumn("snapshot_id", lit(m["snapshot_id"]))
        frame.write.mode("errorifexists").parquet(output+"/documents")
        # Bounded by shard, never truncate postings; no driver-wide collect.
        shards = docs.values().flatMap(contributions).groupByKey().mapValues(pack_shard).persist()
        term_refs = shards.map(lambda kv: (kv[0][0], (kv[0][1],kv[1]))).groupByKey().mapValues(pack_term)
        shard_rows = shards.map(lambda kv: (shard_key(*kv[0]), kv[1]))
        term_rows = term_refs.map(lambda kv: (term_key(kv[0]), kv[1]))
        shard_rows.union(term_rows).map(lambda kv: encoded({"key":kv[0],"value":kv[1]}).decode().rstrip("\n")).saveAsTextFile(output+"/postings")
        stats = frame.groupBy("source_id","format","parse_status").count()
        stats.write.mode("errorifexists").parquet(output+"/stats")
        if stats.agg({"count":"sum"}).first()[0] != count:
            raise ValueError("Spark stats count mismatch")
        print("USTC_V2_SPARK_OK",m["snapshot_id"],count)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
