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

The current v2 local dataset has 60 queries, 36 Dev / 24 Held-Out, and ten
queries in each of six families: known target, policy question, oral synonym,
version/recency, multi-condition filters, and no-answer negatives. It has
747 Silver qrels: grade 1 = 12, grade 2 = 559, grade 3 = 176. Restricted-source
documents are excluded. The qrels provenance sidecar records the deterministic
rule that assigned each label.

**Important validity limitation:** this first set is heuristic Silver, not
human or LLM relevance judgments. Known-target labels derive from selected
public titles; policy labels from title categories; synonym labels from
deterministic alias matching; recency labels from same-snapshot dated public
document/attachment families; multi-condition labels from source/attachment
matches; no-answer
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

## Current v2 Silver baseline (2026-12-17)

Dataset ID: ustc-campus-silver-60-v2. Snapshot:
ba39fd4d73edc3f2fba627d9007f842512820e9c55293a7ef80ac361b695a4e7.
Corpus digest:
14c98e6613fce1e8e0bd68e2ae957121856a7f22ae2526063f7ce70f77ec2709.

The v2 generator fixes two weaknesses in the first draft: recency queries now
use six real dated public document/attachment families (not generic website
category pages), and oral-synonym / multi-condition qrels cover up to 50
deterministically matched candidates per query/source rather than only three
synonym hits or one arbitrary attachment. The earlier v1 set (82 qrels) is
superseded and must not be compared numerically with v2.

The current set has 747 qrels: grade 1 = 12, grade 2 = 559, grade 3 = 176.
The 20-query negative set remains separate with no qrels. The top-20 union of
SQLite and HBase runs contains 818 candidates across 49 queries; the blind
TSV and system/rank audit are local-only.

### Overall backend comparison

Both backends use the same 60 queries, 747 qrels, immutable snapshot and top-50
protocol. HBase is a fresh HBase 2.6.7 standalone loopback table with 8,169
documents, 365,742 terms and 5,387,632 postings.

| Backend / split | nDCG@10 | RR(rel=2)@10 | Recall@50 | Judged@50 | Top-5 stale rate |
|---|---:|---:|---:|---:|---:|
| SQLite Dev | 0.838 | 0.967 | 0.758 | 0.466 | 0.030 |
| HBase Dev | 0.807 | 0.933 | 0.755 | 0.463 | 0.030 |
| SQLite Held-Out | 0.845 | 0.883 | 0.789 | 0.461 | 0.026 |
| HBase Held-Out | 0.839 | 0.867 | 0.798 | 0.470 | 0.028 |

No-answer nonempty rate was 0/10 for both. The independent backends remain
close on the same judged corpus, with different rankings. This is diagnostic
Silver evidence, not human relevance quality or a production SLO.

### Per-family nDCG@10 (SQLite / HBase)

| Query family | Dev SQLite | Dev HBase | Held-Out SQLite | Held-Out HBase |
|---|---:|---:|---:|---:|
| Known target | 0.938 | 0.877 | 0.908 | 1.000 |
| Policy question | 1.000 | 1.000 | 1.000 | 1.000 |
| Oral synonym | 0.702 | 0.641 | 0.502 | 0.353 |
| Recency/version | 0.672 | 0.672 | 0.870 | 0.870 |
| Multi-condition | 0.880 | 0.847 | 0.945 | 0.973 |
| No answer | 0 nonempty | 0 nonempty | 0 nonempty | 0 nonempty |

The weakest diagnostic slice is oral synonym on Held-Out (especially HBase).
This is the first candidate area for an analyzer/synonym experiment, but the
heuristic Silver labels still need review. Policy-question scores are
artificially easy because their query strings are derived from policy titles.
The recency family still has 25% / 20% stale documents among judged top-five
results on Dev / Held-Out; inspect version-family promotion before changing
ranking. Multi-condition coverage is now high because its qrels cover the
filtered candidate documents, but it remains source-specific Silver.

Judged@50 is now approximately 46%–47%, better than v1 but still leaves more
than half of returned candidates unjudged. Recall/NDCG are estimates over this
incomplete pool. Do not use them alone as a release-quality gate. Gold labels
from blinded pooled candidates remain outstanding.
