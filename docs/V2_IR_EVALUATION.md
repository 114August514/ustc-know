# V2 information-retrieval evaluation (ADR-003 / ADR-004)

This harness uses mature TREC file formats and the ir-measures package.
It evaluates the existing SQLite FTS5 BM25 baseline and the independent HBase
backend without changing their scoring semantics.

## Local Silver dataset

The real-corpus evaluation data is deliberately generated under ignored
data/ir-eval/; query text, document IDs, qrels and run files are not committed.
Generate a snapshot-bound set:

    uv sync --locked --extra eval
    python scripts/build_ir_silver.py \
      --snapshot data/snapshots/full/SNAPSHOT_ID \
      --knowledge data/knowledge/full/SNAPSHOT_ID/knowledge-1.json \
      --output data/ir-eval/silver-60

The current local dataset has 60 queries, 36 Dev / 24 Held-Out, and ten
queries in each of six families: known target, policy question, oral synonym,
version/recency, multi-condition filters, and no-answer negatives. It has
82 Silver qrels: grade 1 = 12, grade 2 = 17, grade 3 = 53. Restricted-source
documents are excluded. The qrels provenance sidecar records the deterministic
rule that assigned each label.

**Important validity limitation:** this first set is heuristic Silver, not
human or LLM relevance judgments. Known-target labels derive from selected
public titles; policy labels from title categories; synonym labels from
deterministic alias matching; recency labels from the current version-family
graph; multi-condition labels from source/attachment matches; no-answer
queries use corpus-absent tokens. Held-Out is split away from Dev and
cross-split qrel documents are rejected, but it is not an unbiased human
benchmark because query and qrel generation are automatic. Do not use these
scores alone to claim product relevance quality or tune against Held-Out.

The TREC qrels file contains only judged documents. Missing documents are
unjudged, not implicitly judged irrelevant. This is why Judged@50 is reported
alongside Recall@50. A low Judged@50 warns that Recall/NDCG are estimates over
an incomplete judgment pool. Add human Gold judgments from pooled candidates
before using the benchmark as a release-quality gate.

## Metrics

- nDCG@10: graded ranking quality using the 0–3 relevance scale.
- RR(rel=2)@10: mean reciprocal rank of the first document judged relevant
  (grade >=2); reported as the operational MRR@10 threshold.
- Recall@50: recall against currently judged relevant documents.
- Judged@50: fraction of the returned top 50 with any qrel judgment.
- Top-5 stale rate among judged: grade-1 old/weak shell documents divided by
  judged results in the top five. Also report Top-5 judged coverage.
- No-answer nonempty rate: share of negative queries that return any result.
  This is a retrieval nonempty rate, **not** a calibrated answer-confidence
  or false-answer rate.

The report is split into Dev and Held-Out. Only Dev is available for tuning;
Held-Out is reserved for a final comparison. Run scores are rank-preserving
monotonic scores in the six-column TREC format, so metrics reflect the actual
backend ordering even when its internal score ties.

## Run the same dataset against SQLite

    python scripts/evaluate_ir.py \
      --backend sqlite \
      --snapshot data/snapshots/full/SNAPSHOT_ID \
      --index data/indexes/full/SNAPSHOT_ID/sqlite-1.sqlite \
      --queries data/ir-eval/silver-60/queries.jsonl \
      --qrels data/ir-eval/silver-60/qrels.txt \
      --dataset-metadata data/ir-eval/silver-60/metadata.json \
      --run-out data/ir-eval/silver-60/sqlite.run \
      --report-out data/ir-eval/silver-60/sqlite-report.json \
      --tag sqlite_fts5_bm25

The evaluator verifies the full snapshot and SQLite index, dataset snapshot
and corpus digest, 60-query design, qrels grades, positive qrels for every
retrieval query, no-answer qrel exclusion, and cross-split qrel isolation.

## Run the same dataset against live standalone HBase

The disposable loopback HBase benchmark accepts the same query/qrels files and
evaluates HBase before stopping its isolated server:

    python scripts/bench_hbase_local.py \
      --runtime "$HBASE_RUNTIME" --root data/hbase-bench/ir-run \
      --snapshot data/snapshots/full/SNAPSHOT_ID \
      --postings data/spark-local/POSTINGS_DIR \
      --index data/indexes/full/SNAPSHOT_ID/sqlite-1.sqlite \
      --ir-queries data/ir-eval/silver-60/queries.jsonl \
      --ir-qrels data/ir-eval/silver-60/qrels.txt \
      --ir-metadata data/ir-eval/silver-60/metadata.json \
      --ir-run-out data/ir-eval/silver-60/hbase.run \
      --ir-report-out data/ir-eval/silver-60/hbase-report.json

The script checks loopback listeners, publishes a fresh run-specific table,
compares complete ID sets to SQLite for its live smoke queries, then runs the
60-query IR benchmark against the live HBase backend. It never falls back to
SQLite. This is a local standalone benchmark, not a distributed multi-region
p95/p99 SLO.

## Candidate pooling for future Gold judgments

    python scripts/pool_ir_runs.py \
      --run data/ir-eval/silver-60/sqlite.run \
      --run data/ir-eval/silver-60/hbase.run \
      --depth 20 \
      --output data/ir-eval/silver-60/pool-audit.jsonl \
      --blind-output data/ir-eval/silver-60/pool-blind.tsv

The audit file records which systems/ranks contributed each candidate. The
blind TSV contains only qid, document ID and an empty relevance cell, without
system identity. It is an annotation input, not qrels until grades are
reviewed and converted to standard TREC qrels. Keep both files local until
privacy and relevance review.

## Initial SQLite FTS5 baseline (current snapshot)

Snapshot: ba39fd4d73edc3f2fba627d9007f842512820e9c55293a7ef80ac361b695a4e7.
Corpus digest: 14c98e6613fce1e8e0bd68e2ae957121856a7f22ae2526063f7ce70f77ec2709.

| Metric | Dev | Held-Out |
|---|---:|---:|
| nDCG@10 | 0.613 | 0.673 |
| RR(rel=2)@10 | 0.607 | 0.640 |
| Recall@50 | 0.867 | 0.900 |
| Judged@50 | 0.133 | 0.196 |
| Top-5 stale rate among judged | 0.296 | 0.211 |
| Top-5 judged coverage | 0.206 | 0.229 |

No-answer nonempty rate was 0/10. Judged@50 is low, so these Silver scores
are diagnostic only. In particular, do not read 0.90 Recall@50 as 90% real
recall over the whole corpus: only a small fraction of retrieved documents
have judgments.

## Automation and Gold/Silver policy

- Silver: deterministic generator for repeatable broad coverage; provenance
  retained per qrel. No external model call and no hidden manual edits.
- Gold: pooled, blinded candidates; a future annotation pass must produce
  explicit reviewed qrels. Do not silently merge Silver and Gold judgments.
- Benchmark version binds to snapshot ID and corpus digest. Never tune on
  Held-Out, never commit real-corpus evaluation artifacts before privacy review.

## Current same-snapshot baseline comparison

Both backends used the same 60-query Silver set, same 82 qrels, same snapshot,
and the same top-50 evaluation protocol. HBase was a fresh HBase 2.6.7
standalone loopback table with 8,169 documents, 365,742 terms and 5,387,632
postings. This compares retrieval rankings, not deployment latency.

| Backend / split | nDCG@10 | RR(rel=2)@10 | Recall@50 | Judged@50 | Top-5 stale rate |
|---|---:|---:|---:|---:|---:|
| SQLite Dev | 0.613 | 0.607 | 0.867 | 0.133 | 0.296 |
| HBase Dev | 0.596 | 0.589 | 0.856 | 0.133 | 0.286 |
| SQLite Held-Out | 0.673 | 0.640 | 0.900 | 0.196 | 0.211 |
| HBase Held-Out | 0.663 | 0.631 | 0.900 | 0.196 | 0.222 |

No-answer nonempty rate was 0/10 for both. These near but non-identical Silver
metrics are consistent with the two backends sharing retrieval semantics while
using independent ranking implementations. They do not establish human
relevance quality or production equivalence. The earlier eight-query live
smoke also compared complete paginated document-ID sets and passed; the 60
query IR run compares graded rankings rather than asserting equal order.

The top-20 union of SQLite and HBase runs produced 809 candidates across 49
queries (the ten negative queries and one query with no hits have no pool).
The blind pool TSV and system/rank audit remain local-only. The 82 Silver
qrels are not expanded automatically to the 809 candidates; Gold judgments
remain outstanding.
