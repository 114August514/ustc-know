# V2 information-retrieval evaluation (ADR-003 / ADR-004)

The evaluation harness uses standard TREC qrels/runs and ir-measures. It
compares the SQLite FTS5 BM25 reference backend with the independent HBase
backend on the same immutable snapshot, query set and judgments.

## Snapshot-bound Silver dataset

Real-corpus evaluation artifacts are deliberately generated under ignored
data/ir-eval/. Query text, document IDs, qrels, runs and pooled candidates
are local-only and are not committed.

Generate the current dataset:

    uv sync --locked --extra eval
    python scripts/build_ir_silver.py \
      --snapshot data/snapshots/full/SNAPSHOT_ID \
      --knowledge data/knowledge/full/SNAPSHOT_ID/knowledge-1.json \
      --output data/ir-eval/silver-60

Current generator version: silver-rules-13. Dataset ID:
ustc-campus-silver-60-v13. It contains 60 queries (36 Dev / 24 Held-Out),
ten per family and a fixed 6/4 split within each family. It has 271 qrel
entries: grade 1 = 10, grade 2 = 84, grade 3 = 177. The qrel family counts
are known-target 10, policy-question 10, oral-synonym 115, recency 20 and
multi-condition 116. The ten no-answer queries have no qrels.

The generator excludes restricted and knowledge-excluded documents. It uses
retrieval's own document-deduplication key (source_id, normalized title,
body_sha256) and keeps the same canonical dated representative the backends
would return. Recency labels use valid publication dates (not future-dated or
otherwise invalid metadata), six distinct dated document families, exact
quoted family-title queries and source/format filters. Oral-synonym labels
use explicit title aliases; the only body-only labels are curated GPA guide
sections and course-withdrawal policy phrases. Multi-condition labels are
title-anchored 申请表 attachments with a source filter. Generic body
substring matches are not accepted as relevance evidence.

**Validity limitation:** this is heuristic Silver, not human or LLM Gold.
Policy queries are intentionally easy because their wording is derived from
policy titles. The Held-Out split prevents query-family/document leakage, but
it is not an unbiased human test set because query and qrel generation are
automatic. Do not use these scores alone to claim product relevance quality,
and do not tune against Held-Out.

TREC qrels contain only judged documents. A document missing from qrels is
unjudged, not implicitly irrelevant. This is why Judged@50 is reported beside
Recall@50. Gold judgments from the blinded pool are still required before
using relevance metrics as a release-quality gate.

## Metrics

- nDCG@10: graded ranking quality using the 0–3 relevance scale.
- RR(rel=2)@10: mean reciprocal rank of the first result judged relevant
  (grade >=2); this is the reported MRR@10 threshold.
- Recall@50: recall against currently judged relevant documents.
- Judged@50: fraction of returned top-50 documents with any qrel judgment.
- Top-5 stale rate among judged: grade-1 old/weak documents divided by
  judged results in the top five. Top-5 judged coverage is also reported.
- No-answer nonempty rate: share of negative queries returning any result.
  This is a retrieval nonempty rate, not calibrated answer confidence or
  a false-answer rate.

The report is split into Dev and Held-Out. Only Dev is available for tuning;
Held-Out is reserved for final comparison. TREC run scores are rank-preserving
monotonic scores, so metrics evaluate the backend's actual returned order.

## Run against SQLite

    python scripts/evaluate_ir.py \
      --backend sqlite \
      --snapshot data/snapshots/full/SNAPSHOT_ID \
      --index data/indexes/full/SNAPSHOT_ID/sqlite-2.sqlite \
      --queries data/ir-eval/silver-60/queries.jsonl \
      --qrels data/ir-eval/silver-60/qrels.txt \
      --dataset-metadata data/ir-eval/silver-60/metadata.json \
      --run-out data/ir-eval/silver-60/sqlite.run \
      --report-out data/ir-eval/silver-60/sqlite-report.json \
      --tag sqlite_fts5_bm25

The evaluator verifies the full snapshot and SQLite index, dataset snapshot
and corpus digest, 60-query design, qrels grades, positive qrels for every
retrieval query, no-answer qrel exclusion and cross-split qrel isolation.

## Run against live standalone HBase

The disposable loopback HBase benchmark publishes a fresh run-specific table,
checks complete paginated candidate-ID parity against SQLite for every query,
evaluates HBase and then stops its isolated server. It never falls back to
SQLite.

    python scripts/bench_hbase_local.py \
      --runtime "$HBASE_RUNTIME" --root data/hbase-bench/ir-run \
      --snapshot data/snapshots/full/SNAPSHOT_ID \
      --postings data/spark-local/POSTINGS_DIR \
      --index data/indexes/full/SNAPSHOT_ID/sqlite-2.sqlite \
      --ir-queries data/ir-eval/silver-60/queries.jsonl \
      --ir-qrels data/ir-eval/silver-60/qrels.txt \
      --ir-metadata data/ir-eval/silver-60/metadata.json \
      --ir-run-out data/ir-eval/silver-60/hbase.run \
      --ir-report-out data/ir-eval/silver-60/hbase-report.json

This is a local standalone HBase 2.6.7 benchmark, not a distributed
multi-region p95/p99 SLO.

## Candidate pooling for future Gold judgments

    python scripts/pool_ir_runs.py \
      --run data/ir-eval/silver-60/sqlite.run \
      --run data/ir-eval/silver-60/hbase.run \
      --depth 20 \
      --output data/ir-eval/silver-60/pool-audit.jsonl \
      --blind-output data/ir-eval/silver-60/pool-blind.tsv

The audit file records system/rank provenance. The blind TSV contains only
qid, document ID and an empty relevance cell. It is an annotation input, not
qrels until grades are reviewed and converted to standard TREC qrels. Keep
both files local until privacy and relevance review.

## Current v13 baseline (2026-12-17)

Dataset ID: ustc-campus-silver-60-v13.

Snapshot:
ba39fd4d73edc3f2fba627d9007f842512820e9c55293a7ef80ac361b695a4e7

Corpus digest:
14c98e6613fce1e8e0bd68e2ae957121856a7f22ae2526063f7ce70f77ec2709

Both backends used the same 60 queries, 271 qrel entries, snapshot and top-50
protocol. HBase was a fresh standalone HBase 2.6.7 loopback table with 8,169
documents, 365,742 terms and 5,387,632 postings.

| Backend / split | nDCG@10 | RR(rel=2)@10 | Recall@50 | Judged@50 | Top-5 stale rate |
|---|---:|---:|---:|---:|---:|
| SQLite Dev | 0.926 | 0.957 | 0.989 | 0.492 | 0.083 |
| HBase Dev | 0.919 | 0.933 | 0.989 | 0.492 | 0.083 |
| SQLite Held-Out | 0.923 | 0.942 | 1.000 | 0.471 | 0.078 |
| HBase Held-Out | 0.942 | 0.963 | 1.000 | 0.471 | 0.082 |

### Per-family nDCG@10 (SQLite / HBase)

| Query family | Dev SQLite | Dev HBase | Held-Out SQLite | Held-Out HBase |
|---|---:|---:|---:|---:|
| Known target | 0.938 | 0.877 | 0.908 | 1.000 |
| Policy question | 1.000 | 1.000 | 1.000 | 1.000 |
| Oral synonym | 0.742 | 0.829 | 0.707 | 0.711 |
| Recency/version | 1.000 | 1.000 | 1.000 | 1.000 |
| Multi-condition | 0.949 | 0.888 | 1.000 | 1.000 |
| No answer | 0 nonempty | 0 nonempty | 0 nonempty | 0 nonempty |

The recency family now uses six true dated version families after duplicate
content is collapsed. For all six, the current version ranks ahead of the
older version in both backends. Older versions may still appear below it in
the top five, so they remain visible but are not promoted above the current
version.

The oral-synonym Held-Out slice remains the weakest ranking area (nDCG@10
0.707 / 0.711). Its Judged@50 is only 0.205, so much of the returned candidate
pool remains unjudged. Multi-condition and policy scores are also Silver
diagnostics; they are not independent evidence of general natural-language
relevance.

Complete paginated candidate-ID sets matched for all 60 queries (2,990
document appearances). This proves candidate-set parity, not identical
ranking order. The top-20 union of SQLite and HBase runs contains 602
candidates across 50 nonempty query runs; the blind TSV and system/rank audit
remain local-only.

Overall Judged@50 is 49.2% Dev and 47.1% Held-Out. More than half of returned
documents therefore remain unjudged in parts of the benchmark. No-answer
nonempty rate was 0/10 for both backends. These results are a reproducible
Silver baseline, not human relevance quality or a release gate. Gold
annotation and review of the blind pool remain outstanding.
