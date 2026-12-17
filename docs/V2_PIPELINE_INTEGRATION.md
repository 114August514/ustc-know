# Phase 03 live single-host integration acceptance

## Scope and reproducibility

Validated the real Kafka 4.2.2 KRaft broker, Hadoop/HDFS 3.4.3 NameNode/DataNode,
Spark 3.5.10, Hadoop Streaming, Hive 4.2.0 and HBase 2.6.7 in one isolated
single-host stack on Dec 17, 2026. Spark and MR compute in local mode over
actual HDFS. HBase uses one local master/regionserver and embedded ZooKeeper
with its root directory on the same HDFS, accessed through real REST.
Hive runs actual Hive MR queries using embedded Hive JDBC and Derby metastore.
This is not a multi-host/YARN test.

Run from V2 with the optional pipeline dependencies and JDK 17/21 available:

```bash
export PYTHONPATH="$PWD/src"
python scripts/validate_pipeline_local.py --runtime "$APACHE_RUNTIME" \
  --root "$PWD/data/e2e/new-attempt" \
  --snapshot "$SMOKE_SNAPSHOT" --snapshot "$FULL_SNAPSHOT" \
  --indexes "$PWD/data/indexes" --port-base 29500
```

The root must be a new directory in V2's ignored data tree. All TCP service
listeners are checked for loopback before loading corpus. Hadoop/Kafka/HBase/
Hive configuration and storage are separate; existing V1 binaries are reused
read-only. The validator owns and stops its process groups; it never formats
existing storage. Local runtime logs and receipts are not committed. It is a
reproducible validation harness, not a persistent service manager.

## Results

Successful root: data/e2e/run-1797481419 (local only).
Smoke run f6686d1884cd46d68454c0a4ea8d3e9e, full run
589a9b0a917b442bb5e8e1e792c7dfed.

| Check | Smoke | Full |
| --- | ---: | ---: |
| Canonical records, Kafka ack/offsets and HDFS readback | 56 | 8169 |
| Kafka/HDFS transfer wall seconds | 6.92 | 5.99 |
| Spark over HDFS wall seconds | 6.28 | 16.75 |
| Hadoop Streaming over HDFS wall seconds | 2.17 | 2.22 |
| Hive, raw, MR and Spark exact statistics groups | 16 | 334 |
| Parquet canonical SHA-256 | matches | matches |
| HBase rows, fully read back | 3806 | 14829 |
| HBase publish/verify wall seconds | 1.63 | 32.32 |
| Live HBase vs SQLite complete paginated ID sets | 11/11 | 11/11 |
| Source stats parity | pass | pass |
| Global release receipt | generated | generated |

The successful full publication also re-read the previous smoke commit and
verified it was unchanged. This checks smoke -> full isolation, not the full
A -> smoke -> changed full B scenario against a live cluster (unit tests
cover independent attempts). Both release receipts were read from disk after
completion; service ports were verified closed; V1 HEAD remains 0096e5e.

Full query totals: 转专业 76, 保研 364, 培养方案 1696, 申请 2026, GPA 88,
图书馆座位 6, 大研 282, 医保报销 1, 申请 + teach + attachments 72,
cs browse newest 119, quoted 转专业 76. Full ID sets equal, ranking may differ.

## Concurrent HBase client benchmark

88 completed requests per concurrency, same 11-query mix with warm immutable
catalog cache and no result cache; timings include HBase REST, validation
and Python ranking. Nearest-rank p95/p99, no network outside loopback.
This is an exploratory small-sample benchmark, not a sustained-load SLO.

| Workers | QPS | p50 ms | p95 ms | p99 ms |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 106.07 | 6.10 | 23.58 | 25.80 |
| 4 | 132.98 | 23.19 | 84.47 | 134.23 |
| 8 | 129.49 | 45.73 | 170.75 | 237.92 |

All responses returned correct totals. Four workers gave the highest
throughput in the tested configuration; eight increased tail latency.
Do not raise server concurrency blindly; Phase 05 should benchmark HTTP
API load and tune admission/backpressure using its actual workload.

## Failure handling / integration findings

- Kafka default JMX opened a wildcard listener. The harness rejected it
  before data transfer; disabling default remote JMX fixed isolation.
- Hive Beeline non-interactive JLine/JDK21 failed before SQL. Direct embedded
  JDBC avoids terminal initialization. Hive MR required JDK module opens for
  Kryo serialization; the final Java helper exits explicitly on success/failure.
- Failed attempts did not generate release receipts. Successful receipt
  requires transfer hash/count, Spark/MR/Hive checks, HBase commit identity,
  verified SQLite index and full result-set parity. It is write-once local
  evidence, not a mutable activation pointer or public distribution approval.
- No source data, runtime directories, logs or receipts in Git.

23 unit tests pass, including immutable receipt creation and rejection of
wrong snapshot/run, transfer hash, missing Hive check and missing parity.

## Acceptance boundary

Single-host end-to-end integration and concurrency checks are complete.
Multi-region and multi-host throughput, sustained/API load, full A -> smoke
-> changed B live isolation, labeled relevance (Hit@5/MRR), privacy review
and course delivery evidence packaging remain Phase 06 gates. The validator
is not a persistent deployment manager; Phase 05 must integrate explicit
run selection. No Issue is automatically closed by this PR.
