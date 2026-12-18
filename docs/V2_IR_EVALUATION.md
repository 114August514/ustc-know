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
      --knowledge data/knowledge/full/SNAPSHOT_ID/knowledge-8.json \
      --output data/ir-eval/silver-60

Current generator version: silver-rules-14. Dataset ID:
ustc-campus-silver-60-v14. It contains 60 queries (36 Dev / 24 Held-Out),
ten per family and a fixed 6/4 split within each family. It has 280 qrel
entries: grade 1 = 10, grade 2 = 93, grade 3 = 177. The qrel family counts
are known-target 10, policy-question 10, oral-synonym 124, recency 20 and
multi-condition 116. The ten no-answer queries have no qrels.

### Identifying an evaluation run

`metadata.json` records `queries_sha256` for `queries.jsonl` and
`qrels_sha256` for `qrels.txt`. The generator writes both files in UTF-8
with LF line endings. For each digest, decode UTF-8, translate CRLF and
lone CR to LF, then hash the UTF-8 bytes with SHA-256. Keep all other
content, including whitespace, row order and any final newline. Represent
digests as lowercase hexadecimal.

Both evaluation scripts check these digests against the supplied metadata
before accessing a backend. They parse and score the same checked inputs.
Reports include both digests alongside `dataset_id`, `snapshot_id` and
`corpus_sha256`. Compare all five fields when comparing runs. Changing
one query or grade requires fresh metadata even if counts stay the same.
Keep the original metadata from a trusted generation step. Replacing the
files and their metadata together can only be detected by comparing to a
trusted copy or earlier report.

Metadata without either fingerprint is rejected. To migrate an existing
Silver set, rerun the generator above in a **new** output directory and
point all three input paths at that directory. The v14 labeling rules
and dataset ID are unchanged. Gold and mixed datasets also need both
digests computed from their reviewed inputs.

### Saved-run identity and offline re-scoring

A verified `evaluate_dataset` execution now writes a sidecar receipt next to
the TREC run: `<run-file>.manifest.json`. It binds the run bytes to the exact
dataset and snapshot, records the query-plan and analyzer versions, code
revision and dirty-tree state, and includes an execution receipt for every
query (including queries that returned zero documents). The receipt also
records each query's returned-document count and the total candidate count
for no-answer queries. Override its location with `--run-manifest-out` when
needed. Its SHA-256 is an integrity check, not a digital signature or an
authorization grant. Keep the run and sidecar together.

Re-score a saved run without starting SQLite or HBase:

    python scripts/evaluate_ir_saved.py \
      --snapshot data/snapshots/full/SNAPSHOT_ID \
      --queries data/ir-eval/silver-60/queries.jsonl \
      --qrels data/ir-eval/silver-60/qrels.txt \
      --dataset-metadata data/ir-eval/silver-60/metadata.json \
      --run data/ir-eval/silver-60/sqlite.run \
      --report-out data/ir-eval/silver-60/sqlite-rescored-report.json

The command verifies the snapshot and dataset fingerprints, run digest,
manifest identity, complete per-query execution receipt, TREC row identities,
rank continuity, and canonical rank-preserving scores before calculating
metrics with `ir_measures`. A missing run row is accepted as an empty result
only when the sidecar explicitly records that query as executed with zero
returned documents. A run without a sidecar is not silently adopted: historical
reports remain the evidence for runs created before execution receipts existed.

The sidecar records the code revision available at execution time. If the
working tree was modified, that fact is recorded explicitly; a revision hash
alone must not be interpreted as identifying uncommitted source changes.

The separate permission boundary and event contract are documented in
[AI Judgment Pipeline v1](AI_JUDGMENT_PIPELINE.md).

### Provenance and changes of judgment

The ordinary live and saved evaluators keep the input label in
`declared_judgment_type`. A file fingerprint alone cannot certify its
label. For compatibility `judgment_type` stays `silver` for declared Silver
and becomes `unverified` for every other metadata-only claim. These reports
always carry `judgment_provenance = metadata_only` and a null
`verified_judgment_type`. An edited label cannot produce a Gold, human
or verified-model report.

The ordinary saved-run command continues to require the original qrels
fingerprint. To evaluate a new local pilot judgment set, use
[`score_pilot_run` with a frozen trace](V2_PILOT_TRACE.md). This separate
offline API verifies the original query execution, frozen clean revision,
plan and analyzer, then replays an approved export under current permission.
It writes a new diagnostic report with its own rescore receipt and retains
the original ranking, sidecar and qrels. The only admitted pilot source is
`ai_single_judge`. Validating its provenance does not validate its relevance
judgments against people.

### Explicit diagnostic protocol

`silver_v14_legacy` remains the default and keeps the original strict v14
grade descriptions in historical reports. The explicit diagnostic protocol
interprets grade 1 as background/weak and grade 3 as a direct answer. Only
the legacy protocol retains the original strict v14
loader: 60-query design, positive qrels for every retrieval query, and
cross-split document isolation. Do not weaken it to import new judgment data.

For exploratory pools and future AI judgments, an explicitly fingerprinted
`diagnostic_v1` dataset can instead be loaded with `--protocol diagnostic_v1`
on `evaluate_ir.py` or `evaluate_ir_saved.py` (and `--ir-protocol` in the
standalone HBase harness). It permits zero-only retrieval queries, queries
with no qrel rows, and document reuse across Dev/Held-Out. It still rejects
qrels for no-answer queries, duplicate query/document pairs, unknown qids,
invalid document IDs and grades outside 0–3.

A qrel row with grade 0 is a judged irrelevant pair; no qrel row means
unjudged. Reports expose positive-qrel, zero-only and unjudged query counts,
and list/count cross-split document reuse. nDCG, RR and Recall are unavailable
for a slice with no positive judgments; `Judged@50` remains a separate coverage
measure. Cross-split reuse is a diagnostic warning, not a Gold holdout claim.
This protocol is a data-loading and scoring boundary only: it does not create
judgment events, authorize model processing, or promote AI labels to Gold.

### Labeling rules

The generator excludes restricted and knowledge-excluded documents. It uses
retrieval's own document-deduplication key (source_id, normalized title,
body_sha256) and keeps the same canonical dated representative the backends
would return. A document may support multiple queries within the same split;
only cross-split qrel reuse is forbidden. This avoids suppressing valid
query-specific evidence merely because the document was already judged for
another query in the same split. Recency labels use valid publication dates (not future-dated or
otherwise invalid metadata), six distinct dated document families, exact
quoted family-title queries and source/format filters. Oral-synonym labels
use explicit title aliases; the only body-only labels are curated GPA guide
sections and course-withdrawal policy phrases. Some synonym queries also use
explicit source allowlists; candidates outside those sources or without the
curated evidence remain unjudged, not irrelevant. Multi-condition labels are
title-anchored 申请表 attachments with a source filter. Generic body
substring matches are not accepted as relevance evidence.

**Validity limitation:** this is heuristic Silver, not human or LLM Gold.
Policy queries are intentionally easy because their wording is derived from
policy titles. The multi-condition family uses the same lexical query text
`申请表` in both splits with different source/attachment filters; its Held-Out
slice tests source/filter generalization, not unseen query-language
generalization. Query groups and qrel documents remain split-isolated,
but this is not an unbiased human test set because query and qrel generation
are automatic. Do not use these scores alone to claim product relevance
quality, and do not tune against Held-Out.

TREC qrels contain only judged documents. A document missing from qrels is
unjudged, not implicitly irrelevant. This is why Judged@50 is reported beside
Recall@50. Gold judgments from the blinded pool are still required before
using relevance metrics as a release-quality gate.

## Metrics

- Normalized discounted cumulative gain (`nDCG@10`) uses the 0–3 grades.
  Mean reciprocal rank (`RR(rel=2)@10`) uses the first result graded at
  least 2. Recall (`R@50`) uses all positive judgments. These three metrics
  retain the historical denominator of queries with a positive judgment,
  given by `positive_qrel_queries`.
- Strong recall (`R(rel=2)@50`) uses only queries with at least one grade
  of 2 or 3. Its denominator is `strong_positive_qrel_queries`. It is null
  when no such query exists.
- The standard `Judged@50` metric averages over queries represented in the
  qrels, including zero-only queries. See `judged_queries`,
  `unjudged_queries` and `zero_result_queries` for the relevant populations.
  A query can have both no judgment and no result.
- The pair rates `top5_judged_rate` and `top50_judged_rate` divide judged
  pairs by **all** retrieval pairs returned at that depth, including those
  from queries with no judgments. The matching `_judged_pairs` and
  `_returned_pairs` fields give both counts. An empty denominator gives null.
- `top5_grade1_rate_among_judged` counts grade 1 among judged results in
  the top five. It replaces the historical stale-rate name. Grade 1 also
  covers useful background and cannot establish staleness.
- The no-answer nonempty rate uses the total hit count in each negative
  query's execution receipt. Model abstentions have no effect on this rate.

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

## Historical v13 baseline (2026-12-17)

The private v13 Silver set contained 60 queries (36 Dev, 24 Held-Out) and 271 qrels (10 grade 1, 84 grade 2, 177 grade 3). Labels used title aliases, selected body-policy evidence, valid publication dates and the retrieval deduplication key. Restricted and excluded documents were outside the label pool.

SQLite Dev/Held-Out nDCG@10 was 0.926/0.923 and standalone HBase 2.6.7 scored 0.919/0.942. Judged@50 was 49.2%/47.1%. Both returned nonempty results for 0/10 no-answer probes. The oral-synonym Held-Out family was the weakest slice. These are proxy measurements. See the v14 correction and reused candidate sets below before comparing results.

## Current v14 baseline (2026-12-17)

Dataset ID: ustc-campus-silver-60-v14.

Snapshot:
ba39fd4d73edc3f2fba627d9007f842512820e9c55293a7ef80ac361b695a4e7

Corpus digest:
14c98e6613fce1e8e0bd68e2ae957121856a7f22ae2526063f7ce70f77ec2709

Both backends used the same 60 queries, 280 qrel entries, snapshot and top-50
protocol. The v14 correction adds nine grade-2 same-split judgments to the
`退课` Dev query; query text, filters, run files and candidate-set parity are
unchanged from v13. Metric changes below reflect corrected qrel coverage, not
a retrieval-code or ranking improvement. The HBase run was produced by the
previously completed standalone HBase 2.6.7 loopback benchmark over 8,169
documents, 365,742 terms and 5,387,632 postings. Because v14 leaves all 60
queries and filters byte-for-byte unchanged, the saved SQLite/HBase runs and
60/60 candidate-set parity evidence were reused; metrics were recomputed
offline against v14 qrels, without rerunning HBase.

| Backend / split | nDCG@10 | RR(rel=2)@10 | Recall@50 | Judged@50 | Top-5 grade-1 share among judged |
|---|---:|---:|---:|---:|---:|
| SQLite Dev | 0.936 | 0.957 | 0.989 | 0.499 | 0.082 |
| HBase Dev | 0.937 | 0.933 | 0.989 | 0.499 | 0.080 |
| SQLite Held-Out | 0.923 | 0.942 | 1.000 | 0.471 | 0.078 |
| HBase Held-Out | 0.942 | 0.963 | 1.000 | 0.471 | 0.082 |

### Per-family nDCG@10 (SQLite / HBase)

| Query family | Dev SQLite | Dev HBase | Held-Out SQLite | Held-Out HBase |
|---|---:|---:|---:|---:|
| Known target | 0.939 | 0.877 | 0.908 | 1.000 |
| Policy question | 1.000 | 1.000 | 1.000 | 1.000 |
| Oral synonym | 0.793 | 0.919 | 0.707 | 0.711 |
| Recency/version | 1.000 | 1.000 | 1.000 | 1.000 |
| Multi-condition | 0.949 | 0.888 | 1.000 | 1.000 |
| No answer | 0 nonempty | 0 nonempty | 0 nonempty | 0 nonempty |

### Held-Out family diagnostics (SQLite / HBase)

| Query family | nDCG@10 | RR(rel=2)@10 | Recall@50 | Judged@50 |
|---|---:|---:|---:|---:|
| Known target | 0.908 / 1.000 | 0.875 / 1.000 | 1.000 / 1.000 | 0.688 |
| Policy question | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 0.053 |
| Oral synonym | 0.707 / 0.711 | 0.833 / 0.813 | 1.000 / 1.000 | 0.205 |
| Recency/version | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 0.550 |
| Multi-condition | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 0.858 |

The policy-question slice illustrates why nDCG must be read with Judged@50: its
Held-Out nDCG is 1.0, but each query has only one title-derived qrel and the
family Judged@50 is just 5.3%. The oral-synonym family is also underjudged;
source allowlists and curated evidence rules leave plausible cross-source
results unjudged. These are annotation-coverage limits, not proof that every
unjudged result is irrelevant.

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

Overall Judged@50 is 49.9% Dev and 47.1% Held-Out. More than half of returned
documents therefore remain unjudged in parts of the benchmark. No-answer
nonempty rate was 0/10 for both backends. These results are a reproducible
Silver baseline, not human relevance quality or a release gate. Gold
annotation and review of the blind pool remain outstanding.
