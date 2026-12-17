# Phase 03 — isolated distributed pipeline contracts

## Design
Every attempt is unique: Kafka topic ustc.v2.<kind>.<attempt>, HDFS /ustc-v2/<kind>/<snapshot_id>/<attempt>, HBase table ustc_v2_<kind>_<attempt>. No reuse, overwrite or destructive reset. Smoke/full are separate. Raw snapshot duplicates already fail in Phase 01; Kafka transports canonical bytes exactly rather than silently resolving duplicate versions.

Kafka is intentionally single partition (simple precise order for the current corpus), idempotent producer with acks=all; replication factor 1 for course single-node environment. All delivery callbacks and offsets must match. Consumer waits for exact count, rejects wrong offsets/keys/watermarks, verifies SHA-256 and fails on deadline, not idle polls. HDFS writes to fresh path, reads bytes back, validates and writes manifest last. Production durability/multi-partition throughput not claimed.

Spark reads explicit URI and verifies sorted canonical content hash. Output uses error-if-exists, full postings with 16 document-ID prefix shards, Parquet docs/stats. Hadoop Streaming independently counts by source/format/status. HBase publisher verifies every posting against independently computed counts and commutative cryptographic fingerprints, verifies row readback and writes commit last. Term/doc catalogs anchor hashes; missing expected rows fail rather than silently reduce recall. HBase and SQLite share query analyzer and final filter/order/page policy. Lexical scores differ. HBase source attachment counts are derived from the same snapshot. An HBase commit marks only its own artifact, NOT full pipeline release.

Evaluation is fail-closed for backend/snapshot mismatch, error, missing labels or empty cases; reports Hit@5 and MRR@limit. Real relevance judgments and HTTP evaluation still required. No Issue closure yet.

## Running against an isolated cluster
Use V2 working directory; configure separate runtime/services, no V1 storage directories or ports. Install optional pipeline dependency into V2 venv only. Set PYTHONPATH to V2 src (package source must also be distributed to Spark workers when not using local mode). The commands below are integration instructions, not proof of live services.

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

The workflow is deliberately explicit; orchestration, cluster bootstrap and global release manifest still need implementation. Failed attempts remain isolated for diagnosis, not promoted. Do not expose any restricted corpus outside local environment.

## Validation at this PR
- Real Spark 3.5.10 in local mode: smoke 56 docs / 9495 terms / 29264 postings, full 8169 docs / 365742 terms / 5387632 postings. Full ~21.9s process time; smoke ~7.1s. First local attempt hit inherited HDFS config; explicit file:// URI and fs.defaultFS=file:/// resolved it.
- Actual Hadoop Streaming 3.4.3 local mode: 8169 docs; initial composite-key grouping was rejected by cross-check, fixed to encode composite key before first tab. Rerun verified all 334 source/format/status groups exactly match Spark and canonical raw; full Parquet canonical hash matches the input. Hive not run.
- Actual Spark output independently validated through in-memory HBase store: full 1660141 rows including catalogs/documents/commit; full publication verification ~56.3s in memory, not network. Seven query totals match SQLite on each of smoke/full.
- REST transport, real Kafka broker/HDFS/HBase/Hive integration NOT executed; services were stopped. No V1 runtime mutated. No external privacy audit.
- Important scalability limitation: 1.66 million HBase rows with 32-row REST batches is expensive. Adaptive packing/bulk load, catalog sizing, Region splits, real throughput and REST multiget compatibility must be measured before cluster acceptance. Local mode does not establish distributed runtime correctness.

Refs #20 #21 #23 #24 #27 #28. Phase 03 PR is a foundation with actual local compute and fault tests, not complete cluster release. #7 still needs end-to-end real cluster evidence and course delivery.
