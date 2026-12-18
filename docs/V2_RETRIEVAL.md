# Phase 02 — reference retrieval

## Reproduce a local reference query

For the built-in fictional dataset, use the [course demo](../README.md#本机演示). To inspect an independently authorized JSONL source, run these commands from the repository root. Keep input and output private. Use a new destination for each distinct build.

```sh
PYTHONPATH=src uv run --offline --no-sync python -m ustc_know.cli snapshot-build \
  --input "${APPROVED_INPUT:?set APPROVED_INPUT}" --root data/snapshots --kind full
# Use the printed snapshot directory as SNAPSHOT.
PYTHONPATH=src uv run --offline --no-sync python -m ustc_know.cli index-build "$SNAPSHOT" --root data/indexes
# Set INDEX to the returned index path.
PYTHONPATH=src uv run --offline --no-sync python -m ustc_know.cli search \
  --index "$INDEX" --snapshot "$(basename "$SNAPSHOT")" '转专业' --limit 10
```

## Contract
- Explicit snapshot ID and backend in every result; no silent fallback. Document ID is the primary lookup key for every source. Batch lookup preserves requested order (deduplicated).
- Deterministic NFKC/casefold normalization, Han unigrams + overlapping bigrams and Latin tokens with +/# support, same vocabulary for indexing and retrieval. Lossless FTS token encoding.
- Whitespace-separated unquoted clauses use OR recall, with full clause coverage ranked first; Han phrases are checked against normalized text, quoted clauses are mandatory. Curated campus synonyms and compound queries are explicit. No arbitrary candidate cutoff.
- Query planner `query-2`: an unquoted leading `如何办理` or `怎么办理` followed by a Han topic is interpreted as a topic lookup, with or without a separating space and with an optional trailing question mark. Quoted syntax, standalone frames, non-Han topics and other unquoted clauses retain the existing behavior. This is a narrow procedure-question normalization, not general natural-language segmentation. The persisted `ngram-2` vocabulary is unchanged; existing indexes remain compatible. Historical runs must retain their original code revision.
- Metadata filters precede ranking; exact count after exclusion, matching and dedup. Dedupe only same source + normalized title + identical body fingerprint, not title alone. Stable document ID tie-break. Offset paging for fixed query, snapshot and as-of date. Year uses trustworthy published date, not guessed future year.
- Empty query can browse with metadata filters. Attachments means non-HTML indexed records, not guaranteed downloadable originals. Procurement and exact generic titles excluded in current student-facing reference search. Coverage counts include all indexed records.
- Shared final rank/dedupe/page policy; backend lexical scores may differ. HBase implements complete postings and shared final filtering in Phase 03; live standalone query totals match SQLite. Necessary anchors now intersect in both backends. Versioned phrase evidence reduces body I/O without changing match semantics. Distributed cluster validation is not claimed.
- Index stored by snapshot kind and ID. Staged file, SQLite quick check, FTS integrity check during build, row count and canonical-record content hash verified before publish; no overwrite of existing artifact. Local-only.

## Campus service queries (#51; query-3)

Five complete unquoted topics use a small vocabulary in the shared query
planner. Procedure-question normalization runs first, so `如何办理转专业申请表`
and `如何办理 转专业申请表` share the same positional constraints as
`转专业申请表`. HBase derives its exact-title proof from the planned clauses,
not the original question string. For example, searching for 转专业申请表 can find a title such as
转专业学生申请表. The planner requires the topic and the action in the same
field. It accepts either order with up to 16 intervening characters.
A Chinese full stop, exclamation mark, question mark or semicolon after
NFKC normalization breaks the match.
Since normalization folds paragraph breaks into spaces, any whitespace in
the body gap also breaks the match. This conservative rule can miss spaced
forms. The title gap can contain spaces.

Relevance sort puts literal phrases first, then favors title coverage.
Newest sort keeps chronological priority. HBase checks positional evidence
in the candidate body even when postings prove both words separately.
Both backends reuse the existing index. Standalone aliases, quoted input,
multi-clause queries and the 图书馆座位 rule retain their previous behavior.

The six public probes in #51 have the following counts on the 8,169-document
snapshot with the search date fixed at 2026-12-17. The control uses two
independently quoted words and can match across unrelated paragraphs.

| Input | Before | Two required words | After |
| --- | ---: | ---: | ---: |
| 转专业申请表 | 0 | 43 | 9 |
| 推免申请 | 0 | 41 | 13 |
| 医保报销 | 66 | 5 | 66 |
| 奖学金申请表 | 10 | 47 | 11 |
| 宿舍申请 | 0 | 50 | 4 |
| 校车时刻表 | 0 | 0 | 2 |

医保报销 is an unchanged alias control. 校车时刻表 also accepts 校园班车
near 时刻表. Those two hits mention a timetable. Coverage of actual departure
times remains unverified. Counts measure retrieval coverage only.

Run the synthetic SQLite and HBase regression with
`python -m unittest discover -s tests -p test_pipeline.py -k service_phrases`.
See [IR evaluation](V2_IR_EVALUATION.md) for the separate Silver protocol.

### Live query-3 HBase validation (2026-12-17)

A fresh HBase 2.6.7 standalone table was published from the existing full
Spark postings and compared with the existing SQLite index on the same
8,169-document snapshot. In addition to the eight representative workload
queries, the run included all six campus-service probes, three procedure-frame
variants, and a quoted two-clause control. **All 18 complete paginated document
ID sets matched SQLite** (`LIVE_HBASE_OK`). This verifies candidate-set parity,
not relevance labels or ranking equivalence.

| Campus-service query | SQLite / HBase total |
|---|---:|
| 转专业申请表 | 9 |
| 推免申请 | 13 |
| 医保报销 | 66 |
| 奖学金申请表 | 11 |
| 宿舍申请 | 4 |
| 校车时刻表 | 2 |

`如何办理转专业申请表`、`如何办理 转专业申请表` and
`怎么办理转专业申请表？` each returned the same 9 IDs. The quoted
`"转专业" "申请表"` control returned 43 IDs, demonstrating that the new
proximity rule is intentionally narrower than two independently quoted
clauses. The three procedure frames produced identical ordered results.

The run used an isolated configuration, fresh HBase data directory and
loopback-only listeners. It did not modify the V1 runtime or reuse a V1 table.
The benchmark is a local standalone check, not a distributed cluster SLO;
no TREC qrels were used and no relevance or user-quality claim is made.
Detailed publish and latency measurements are in
[V2 HBase performance](V2_HBASE_PERFORMANCE.md).

## Acceptance and remaining work
- #17: correct exact phrase / alias examples, filtered totals, stable pagination, date guard, no global candidate cap, initial navigation and procurement filtering. Navigation detection and relevance tuning are NOT complete; e.g. GPA, 医保报销 and 校车 remain weak on real corpus; require labels/metrics, source/intent and body cleanup.
- #20: SQLite reference covers 2001 documents including unique late candidate. HBase postings implementation and integration tests deferred to Phase 03.
- #23: all 5 source types in synthetic direct ID lookup and batch retrieval; HTTP/file link semantics deferred to later phases.
- #24/#27/#28: independently stored artifacts and actual source counts; cluster isolation and evaluation still open.
- #18: structured form and deadline filtering not yet implemented. Feed is not yet a feature of this phase.
- Local real full index: 8169 docs / 74 sources, ~304 MiB, build ~10.8s. Smoke: 56 docs. Timings single-run, not controlled latency benchmark. Real query relevance is not certified.

Future work: replace heuristic exclusions with explicit domain metadata, improve query intent, use labeled judgments, validate same filtered candidate sets on HBase. No Issue closed by this phase.

## Query planner input-robustness regression

On the existing 8,169-document SQLite index, the six v14 **Dev** policy queries reproduced the reported whitespace defect: target found in top 50 for 6/6 spaced inputs, versus 0/6 joined inputs (all six empty). With `query-2`, spaced, joined and alternate `怎么办理…？` inputs find the known target for 6/6 each and yield identical results across the three forms. The other 30 Dev queries reproduce their saved top-50 ID sequences, including empty runs. The published v14 runs and judgments are untouched; Held-Out is not used to tune or validate this change.

Synthetic SQLite and HBase MemoryStore regression tests cover literal quotes, aliases, unrelated framing text, unknown topics and metadata filters. No live HBase rebuild or new relevance benchmark is claimed. The input-normalization result demonstrates robustness for the defined frame, not general language understanding or improved Gold relevance.
