# Phase 03 HBase performance refinement

## Workload and scope
Same local full corpus snapshot ba39fd4d73edc3f2fba627d9007f842512820e9c55293a7ef80ac361b695a4e7:
8,169 documents, 74 actual sources, 365,742 distinct terms and 5,387,632 document-level postings.
No posting truncation, no corpus or vocabulary deletion. The SQLite index vocabulary is unchanged.
These are local measurements, not a claim of globally optimal performance or distributed production SLOs.

## Physical design (hbase-3, breaking schema)
- Fixed 16-byte posting entry: 64-bit document ID, 32-bit title TF, 32-bit body TF. Lossless Zlib compression; bounded decompression and exact count/order validation. Each block contains at most 1024 postings.
- Hash directory: 4096 term buckets. All term descriptors are embedded in the authenticated bucket; terms with df <= 1024 also embed their posting payload, while large terms reference separate chunks. No independent term row round-trip.
- 364,952 terms are inline; 790 terms use 2,307 chunks. 8,169 compressed document rows, 256 document metadata buckets, 1 commit row: 14,829 total.
- A versioned, small campus phrase-evidence vocabulary is calculated from the original normalized body, using the same matching predicate. Exact Han unigram/bigram postings prove literal matches except ambiguous abbreviations. Required clauses and all necessary anchors intersect before document I/O. Metadata filters precede body reads. Arbitrary unresolved phrases still use exact normalized text verification.
- Metadata is authenticated by commit catalog hashes. Immutable catalog LRU (512 buckets) plus an engine-scoped verified-row LRU for posting chunks and compressed document rows. The row cache is keyed by row ID and commit-authenticated expected SHA-256, bounded by 32 MiB estimated object weight and 4,096 entries by default. Weight is 3x canonical JSON bytes to conservatively account for Python object overhead. No result cache: candidate generation, exact phrase checks, filters, ranking, deduplication and pagination still run on every query. Cached rows are immutable for one run/engine; HBase run tables must be write-once after commit. A new engine re-verifies digests. This is not continuous storage scrubbing.
- Full document record is losslessly compressed; direct lookup verifies the compressed row digest and document identity/body fingerprint. Retrieval is lossless.
- Persistent HTTP pool, up to 8 concurrent read requests, 128 row reads per request, writes capped at 256 rows and approximately 2 MiB JSON payload. Every published row is read back and compared. Per-term independent binary SHA-256 accumulators preserve the full posting set. Failure leaves no final commit row.
- REST publication uses fresh run tables, not in-place migration. Actual HBase standalone table is local filesystem based, not a distributed HDFS/HBase cluster. Native HFile bulk-load and multi-region throughput remain options for larger workloads.

## Design selection
Measured distribution of the original full term set: df <=16: 332,261 (90.85%); df <=1024: 364,952 (99.78%). Candidate threshold scan using actual packed values and hashed directories:

| Inline threshold | Estimated total rows (separate high-DF descriptor model) | Bucket p95 KiB | Largest bucket KiB |
| --- | ---: | ---: | ---: |
| 16 | 48,310 | 11.6 | 13.8 |
| 32 | 33,295 | 13.1 | 16.0 |
| 64 | 24,912 | 14.9 | 19.1 |
| 128 | 19,992 | 17.3 | 22.4 |
| 256 | 17,580 | 20.0 | 28.1 |
| 512 | 16,344 | 23.1 | 33.3 |
| 1024 | 15,619 | 28.5 | 44.9 |

Final layout additionally embeds the 790 high-DF descriptors, yielding 14,829 measured rows. This avoids a separate term request. Thresholds are workload-specific; much larger corpora require reassessing bucket sizing and Spark per-term group memory.

## Measurements
| Metric | Initial phase 03 | Adaptive/final |
| --- | ---: | ---: |
| HBase logical rows | 1,660,141 (memory) | 14,829 (live) |
| Spark postings output | ~322.2 MB | ~103.7 MB |
| Spark local full job wall time | 21.91 s | 15.11 s |
| In-memory full publish/verify (before final phrase/doc refinement) | 56.31 s | 22.8 s |
| Live REST PUT calls | not measured (at least 51,880 at 32 rows/batch) | 99 |
| Live REST GET calls during publish | not measured | 147 |
| Live publish/verify wall time | not measured | 32.45 s |
| Live publish PUT JSON bytes | not measured | 167,520,757 |
| Live publish GET JSON bytes | not measured | 167,906,679 |
| Standalone HBase full table data directory bytes after shutdown | not measured | 125,647,159 |

Real HBase 2.6.7 standalone on loopback, JDK 17, isolated V2-only dirs and ports. No V1 runtime services started or modified. Full live publication verified every row. First startup returned 503 before master readiness; readiness gate now waits for nonexistent probe-table schema 404. Probe and both later full publications passed. All benchmark processes stopped afterward.

### Live query measurements
Each query executed four times sequentially; first call uses the cache state left by preceding queries, then median of three repeats. Timings include instrumented client/JSON/hash work; no HTTP API frontend, no concurrent load, no result cache. Both layouts already use anchor intersection/short-posting proof; final additionally uses exact domain phrase evidence and compressed documents. SQLite total checked on every representative query.

| Query | Result total | Adaptive hbase-2 warm ms | Final hbase-3 first ms | Final warm ms |
| --- | ---: | ---: | ---: | ---: |
| 转专业 | 76 | 188.06 | 60.73 | 6.84 |
| 保研 | 364 | 81.03 | 93.72 | 4.25 |
| 培养方案 | 1696 | 663.99 | 56.55 | 23.19 |
| 申请 + teach + attachments | 72 | 10.17 | 13.53 | 9.72 |
| GPA | 88 | 52.89 | 14.22 | 4.74 |
| 图书馆座位 | 6 | 31.52 | 9.53 | 5.09 |
| cs browse newest | 119 | 6.49 | 5.97 | 5.30 |
| 申请 | 2026 | 17.78 | 19.25 | 18.71 |

All eight final warm queries require zero document body reads; arbitrary non-catalog phrases can still require body reads. Final live publication took 32.45 s vs 29.69 s for hbase-2: modest build-time tradeoff for phrase evidence and document compression. Live wire JSON PUT decreased from 187,293,997 to 167,520,757 bytes; actual full table directory from 140,497,035 to 125,647,159 bytes. Do not compare warm query numbers against the old memory-store-only timings.

## Reproduction
Use new Spark output from current source, not the obsolete fixed-shard format. Run from V2, using the existing binary runtime read-only and explicit fresh ignored data paths. Install optional pipeline dependency into a separate environment. The script is Linux-only, checks process-owned listeners are loopback, probes REST, publishes the explicit local snapshot and stops its own subprocess groups in finally. It never reuses V1 configuration. Logs and data stay local.

```bash
export PYTHONPATH="$PWD/src"
python scripts/bench_hbase_local.py --runtime "$HBASE_RUNTIME" \
  --root "$PWD/data/hbase-bench/new-attempt" --snapshot "$SNAPSHOT" \
  --postings "$SPARK_OUTPUT/postings" --index "$SQLITE_INDEX" --port-base 28380
```

Full canonical Spark output also republished to an in-memory HBase store (24.26 s); all 21 complete paginated result ID sets matched SQLite, covering the 14 #17 queries, explicit quoted phrases, combined constraints, and source-filtered browse. This is stronger than the eight live REST total comparisons, but is not a live REST full-ID-set test.

22 local tests pass, including 1023/1024/1025/2001 block boundaries, truncated compressed payload, corrupt catalog/chunk, wrong df, exact phrase evidence, unknown phrase fallback, 2001-candidate filter parity and full document round-trip.

Outstanding gates: live Kafka/HDFS/Hive end-to-end, distributed region/bulk-load throughput and concurrency p95/p99, global run release manifest, labeled relevance evaluation. Do not close Issues or merge Phase 03 solely on these results.

## Phase 05: bounded verified-row cache (2026-12-17)

### Same-host baseline and after

Re-ran the same disposable HBase 2.6.7 standalone workload against the exact
full snapshot above, with a fresh table, isolated loopback ports, same HBase
runtime, same SQLite index and same eight-query sequence. Each query ran four
times sequentially; reported warm latency is the median of repeats 2–4. These
are instrumented client timings, not a distributed production SLO.

| Query | Total | Before warm ms | Cached warm ms | Change |
| --- | ---: | ---: | ---: | ---: |
| 转专业 | 76 | 8.36 | 1.99 | -76.2% |
| 保研 | 364 | 2.54 | 2.78 | +9.4% |
| 培养方案 | 1,696 | 22.76 | 13.31 | -41.5% |
| 申请 + teach + attachments | 72 | 9.30 | 4.99 | -46.3% |
| GPA | 88 | 4.19 | 1.27 | -69.7% |
| 图书馆座位 | 6 | 4.43 | 1.28 | -71.1% |
| cs browse newest | 119 | 4.84 | 4.39 | -9.3% |
| 申请 | 2,026 | 17.13 | 11.36 | -33.7% |

Warm REST GETs for these eight queries: before, one GET on six queries and
zero on 保研/browse; after, zero on all eight. First-call latencies were
similar (转专业 61.92→59.20 ms; 培养方案 53.85→54.31 ms). This is a warm-read
optimization, not a first-query or index-build optimization. 保研 was 0.24 ms
slower in this run; keep that regression visible rather than claiming every
query improved.

The warm workload ended with 21 cached posting/document rows, 675,240
estimated bytes (~0.64 MiB), 75 cache hits, 14 fetch batches and zero evictions
under the 32 MiB / 4,096-entry default. No result objects or ranked lists are
cached. Full paginated document-ID sets for all eight representative queries
matched SQLite (LIVE_HBASE_OK). Live publication was 33.64 s versus 32.19 s
baseline in these two independent runs; treat this small difference as run
variance, not a read-cache effect.

### Cache integrity and bounds

Only p_ posting chunks and d_ compressed document rows are cached. Catalog
buckets keep their existing 512-entry LRU. A cache hit is accepted only for
the exact expected row digest from the immutable run's authenticated catalog.
A changed expected digest forces a fresh read and verification. Oversized rows
are verified but not cached. Both byte and entry limits evict least-recently
used rows. Setting either budget to zero disables the row cache.

A cache is scoped to one HBaseRetrieval instance and one committed snapshot.
The publisher creates fresh run tables and does not mutate them after commit.
Operational permissions must preserve that write-once property. A fresh engine
re-reads and verifies the HBase row; an existing engine is not a continuous
integrity scrubber and can continue serving a previously verified cached value
if the backing row is subsequently deleted or modified. Do not reuse a run
table for mutation or treat this cache as protection against a privileged
HBase writer.

The new regression builds 1,100 documents to force posting chunks, verifies
repeat queries issue no additional HBase reads for cached chunks/document rows,
checks SQLite result totals, and forces LRU evictions under a 4 KiB / four-entry
budget. Corruption/missing-row tests use a fresh engine to assert uncached
committed data fails closed. Existing full-ID-set and parity tests remain.


## High-DF retrieval correctness regression (2026-12-17)

A synthetic regression now exercises a single term at document frequencies
1,999, 2,000 and 2,001. It verifies the published descriptor DF against the
actual posting contributions, checks that the 1,024-entry chunk descriptors
cover every posting, and compares complete paginated candidate-ID sets with
SQLite for unfiltered, source/attachment-filtered and newest-sorted queries.
Removing a required posting chunk must fail closed. Existing 1,023/1,024/1,025
packing-boundary and compressed-payload corruption tests remain in place.

This is an in-memory synthetic correctness test, not a new live HBase corpus
benchmark. It does not justify repeating the 8,169-document standalone HBase
publication. The repeatable `--extra-query` option on `bench_hbase_local.py`
adds plain-text probes to the representative live SQLite/HBase total and
complete-ID-set parity workload; it does not modify the TREC 60-query dataset
or its stored run artifacts.


## Phase 06: query-3 live campus-service parity (2026-12-17)

### Scope and execution

Re-published the existing full Spark postings into a fresh HBase 2.6.7
standalone table using an isolated configuration and new local data directory.
The binary runtime was used read-only; no V1 service, table, configuration or
data directory was changed. Both backends used snapshot
`ba39fd4d73edc3f2fba627d9007f842512820e9c55293a7ef80ac361b695a4e7`, the
existing SQLite index, and the current `query-3` planner. All HBase listeners
were verified as loopback-only and all benchmark processes were stopped by
the harness after completion.

| Publish measurement | Result |
|---|---:|
| Documents | 8,169 |
| Distinct terms | 365,742 |
| Posting contributions | 5,387,632 |
| HBase rows | 14,829 |
| Inline terms | 364,952 |
| Publish + read-back verification | 31.33 s |
| REST PUT / GET calls | 99 / 147 |
| PUT / GET JSON bytes | 167,520,757 / 167,906,679 |

### Campus-service and frame probes

Each query was run four times sequentially. The first-call column is the first
measurement in the shared workload, not a cold process start; warm is the
median of calls 2–4. Earlier queries may already have populated the engine's
verified-row cache. Timings include the local REST client, JSON, hashing and
query work; there was no concurrent load or HTTP frontend.

| Query | Total | First ms | Warm median ms |
|---|---:|---:|---:|
| 转专业申请表 | 9 | 108.18 | 62.67 |
| 推免申请 | 13 | 45.42 | 29.34 |
| 医保报销 | 66 | 48.26 | 17.53 |
| 奖学金申请表 | 11 | 70.69 | 58.85 |
| 宿舍申请 | 4 | 40.20 | 23.13 |
| 校车时刻表 | 2 | 15.76 | 0.89 |
| 如何办理转专业申请表 | 9 | 62.12 | 61.85 |
| 如何办理 转专业申请表 | 9 | 62.04 | 62.07 |
| 怎么办理转专业申请表？ | 9 | 62.03 | 62.26 |
| `"转专业" "申请表"` control | 43 | 61.22 | 62.71 |

The eight standard representative queries also passed complete paginated ID
parity. Across all 18 queries, every HBase result ID set exactly matched
SQLite (`LIVE_HBASE_OK`). The three procedure frames returned identical
ordered results. The quoted control remains broader by design: it can match
the two clauses without the same-field proximity requirement.

At the end of the workload the engine cache held 263 rows / 6,119,205 estimated
bytes, with 1,777 hits, 568 misses, 28 fetch batches and zero evictions under
the existing 32 MiB / 4,096-entry bounds. Cache state is workload-order
dependent; these figures are not a general hit-rate claim.

### Interpretation and limits

This is a live standalone HBase 2.6.7 candidate-set parity and query-latency
check for `query-3`. It is not a TREC relevance evaluation, a ranking-order
parity test, a user relevance assessment, or a distributed HBase throughput
benchmark. It does not replace the separate Silver/Gold evaluation protocol
and does not justify a production SLO. The six service result counts measure
coverage only; the retrieved documents still need authorized relevance review.
