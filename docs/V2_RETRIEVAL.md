# Phase 02 — reference retrieval

## Contract
- Explicit snapshot ID and backend in every result; no silent fallback. Document ID is the primary lookup key for every source. Batch lookup preserves requested order (deduplicated).
- Deterministic NFKC/casefold normalization, Han unigrams + overlapping bigrams and Latin tokens with +/# support, same vocabulary for indexing and retrieval. Lossless FTS token encoding.
- Whitespace-separated unquoted clauses use OR recall, with full clause coverage ranked first; Han phrases are checked against normalized text, quoted clauses are mandatory. Curated campus synonyms and compound queries are explicit. No arbitrary candidate cutoff.
- Metadata filters precede ranking; exact count after exclusion, matching and dedup. Dedupe only same source + normalized title + identical body fingerprint, not title alone. Stable document ID tie-break. Offset paging for fixed query, snapshot and as-of date. Year uses trustworthy published date, not guessed future year.
- Empty query can browse with metadata filters. Attachments means non-HTML indexed records, not guaranteed downloadable originals. Procurement and exact generic titles excluded in current student-facing reference search. Coverage counts include all indexed records.
- Shared final rank/dedupe/page policy; backend lexical scores may differ. HBase implements complete postings and shared final filtering in Phase 03; live standalone query totals match SQLite. Necessary anchors now intersect in both backends. Versioned phrase evidence reduces body I/O without changing match semantics. Distributed cluster validation is not claimed.
- Index stored by snapshot kind and ID. Staged file, SQLite quick check, FTS integrity check during build, row count and canonical-record content hash verified before publish; no overwrite of existing artifact. Local-only.

## Campus service queries (#51)

Five complete unquoted inputs use a small vocabulary in the shared query
planner. For example, searching for 转专业申请表 can find a title such as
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

## Acceptance and remaining work
- #17: correct exact phrase / alias examples, filtered totals, stable pagination, date guard, no global candidate cap, initial navigation and procurement filtering. Navigation detection and relevance tuning are NOT complete; e.g. GPA, 医保报销 and 校车 remain weak on real corpus; require labels/metrics, source/intent and body cleanup.
- #20: SQLite reference covers 2001 documents including unique late candidate. HBase postings implementation and integration tests deferred to Phase 03.
- #23: all 5 source types in synthetic direct ID lookup and batch retrieval; HTTP/file link semantics deferred to later phases.
- #24/#27/#28: independently stored artifacts and actual source counts; cluster isolation and evaluation still open.
- #18: structured form and deadline filtering not yet implemented. Feed is not yet a feature of this phase.
- Local real full index: 8169 docs / 74 sources, ~304 MiB, build ~10.8s. Smoke: 56 docs. Timings single-run, not controlled latency benchmark. Real query relevance is not certified.

Future work: replace heuristic exclusions with explicit domain metadata, improve query intent, use labeled judgments, validate same filtered candidate sets on HBase. No Issue closed by this phase.
