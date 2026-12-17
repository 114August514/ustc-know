# Phase 03 — isolated distributed pipeline contracts

## Design
Every attempt is unique: Kafka topic ustc.v2.<kind>.<attempt>, HDFS /ustc-v2/<kind>/<snapshot_id>/<attempt>, HBase table ustc_v2_<kind>_<attempt>. No reuse, overwrite or destructive reset. Smoke/full are separate. Raw snapshot duplicates already fail in Phase 01; Kafka transports canonical bytes exactly rather than silently resolving duplicate versions.

Kafka is intentionally single partition (simple precise order for the current corpus), idempotent producer with acks=all; replication factor 1 for course single-node environment. All delivery callbacks and offsets must match. Consumer waits for exact count, rejects wrong offsets/keys/watermarks, verifies SHA-256 and fails on deadline, not idle polls. HDFS writes to fresh path, reads bytes back, validates and writes manifest last. Production durability/multi-partition throughput not claimed.

Spark reads explicit URI and verifies sorted canonical content hash. Output uses error-if-exists, full postings with adaptive compact 1024-entry blocks and hash directories, Parquet docs/stats. Hadoop Streaming independently counts by source/format/status. HBase publisher verifies every posting against independently computed counts and commutative cryptographic fingerprints, verifies row readback and writes commit last. Term/doc catalogs anchor hashes; missing expected rows fail rather than silently reduce recall. HBase and SQLite share query analyzer and final filter/order/page policy. Lexical scores differ. HBase source attachment counts are derived from the same snapshot. An HBase commit marks only its own artifact, NOT full pipeline release.

Evaluation is fail-closed for backend/snapshot mismatch, error, missing labels or empty cases; reports Hit@5 and MRR@limit. Real relevance judgments and HTTP evaluation still required. No Issue closure yet.

## Running against an isolated cluster
Use V2 working directory; configure separate runtime/services, no V1 storage directories or ports. Install optional pipeline dependency into V2 venv only. Set PYTHONPATH to V2 src (package source must also be distributed to Spark workers when not using local mode). The commands below are integration instructions, not proof of a live end-to-end cluster.

```bash
export PYTHONPATH="$PWD/src"
# SNAPSHOT, KAFKA, HDFS, HBASE_REST, SPARK_SUBMIT and HADOOP must be explicit.
python -m ustc_know.pipeline.cli transfer "$SNAPSHOT" --bootstrap "$KAFKA" --hdfs-bin "$HDFS"
# From JSON receipt set RUN_PATH and ATTEMPT; use fully qualified HDFS URIs.
"$SPARK_SUBMIT" src/ustc_know/pipeline/spark_job.py --input "hdfs://$NN$RUN_PATH/documents.jsonl" --manifest "$SNAPSHOT/manifest.json" --output "hdfs://$NN$RUN_PATH/spark"
"$HADOOP" jar "$STREAMING_JAR" -D mapreduce.job.reduces=1 -files "$PWD/src/ustc_know/pipeline/mr_stats.py" -input "$RUN_PATH/documents.jsonl" -output "$RUN_PATH/mr" -mapper 'python3 mr_stats.py map' -reducer 'python3 mr_stats.py reduce'
# Copy postings into a fresh local ignored directory, then publish HBase.
"$HDFS" dfs -get "$RUN_PATH/spark/postings" "$LOCAL_POSTINGS"
python -m ustc_know.pipeline.cli hbase-publish "$SNAPSHOT" --attempt "$ATTEMPT" --postings "$LOCAL_POSTINGS" --endpoint "$HBASE_REST"
# Execute pipelines/hive/analytics.sql with validated table/location hivevars.
# Export the grouped query alone as TSV (no header) to HIVE_TSV.
"$SPARK_SUBMIT" src/ustc_know/pipeline/verify_stats.py --snapshot "$SNAPSHOT" --spark-output "hdfs://$NN$RUN_PATH/spark" --mr-output "hdfs://$NN$RUN_PATH/mr" --hive-tsv "$HIVE_TSV"
```

The workflow is deliberately explicit. A reproducible single-host validation harness now bootstraps isolated services, orchestrates the stages and creates a write-once local release receipt. Persistent service management and active deployment selection remain separate work. Failed attempts remain isolated for diagnosis, not promoted. Do not expose any restricted corpus outside local environment.

## Validation at this PR
- Real Spark 3.5.10 local mode: smoke 56 docs and full 8169 docs. Final adaptive full build: 365742 terms, 5387632 postings, ~15.1s. Initial fixed-shard output is obsolete.
- Actual Hadoop Streaming 3.4.3 local mode: 8169 docs; corrected composite-key grouping and all 334 source/format/status groups match Spark and raw; full Parquet canonical hash matches input.
- Actual isolated HBase 2.6.7 standalone: final full 14829 rows, every row read back, ~32.45s publication, 8 representative query totals match SQLite. Full posting fingerprints verified independently. See [HBase performance](V2_HBASE_PERFORMANCE.md) for methodology and reproducible benchmark.
- 23 local unit tests pass. Actual isolated Kafka/HDFS/Spark/MR/Hive/HBase smoke and full runs, cross-checked release receipts, and 1/4/8-worker HBase benchmarks passed. See [live integration](V2_PIPELINE_INTEGRATION.md). Multi-region/multi-host correctness and sustained load still unverified. No V1 runtime mutated.
- Native HFile bulk loading is unnecessary for the measured 14829-row standalone workload (99 REST PUTs), but larger-scale and concurrent performance still need measurement.

Refs #20 #21 #23 #24 #27 #28. Single-host pipeline and local release gates are complete; #7 still requires delivery evidence packaging and final system acceptance. Multi-host/YARN and sustained-load validation are explicitly out of the single-host acceptance scope.
