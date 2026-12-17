# Phase 02 — reference retrieval

## Contract
- Explicit snapshot ID and backend in every result; no silent fallback. Document ID is the primary lookup key for every source. Batch lookup preserves requested order (deduplicated).
- Deterministic NFKC/casefold normalization, Han unigrams + overlapping bigrams and Latin tokens with +/# support, same vocabulary for indexing and retrieval. Lossless FTS token encoding.
- Whitespace-separated unquoted clauses use OR recall, with full clause coverage ranked first; Han phrases are checked against normalized text, quoted clauses are mandatory. Curated campus synonyms and compound queries are explicit. No arbitrary candidate cutoff.
- Metadata filters precede ranking; exact count after exclusion, matching and dedup. Dedupe only same source + normalized title + identical body fingerprint, not title alone. Stable document ID tie-break. Offset paging for fixed query, snapshot and as-of date. Year uses trustworthy published date, not guessed future year.
- Empty query can browse with metadata filters. Attachments means non-HTML indexed records, not guaranteed downloadable originals. Procurement and exact generic titles excluded in current student-facing reference search. Coverage counts include all indexed records.
- Shared final rank/dedupe/page policy; backend lexical scores may differ. HBase implements complete postings and shared final filtering in Phase 03; live standalone query totals match SQLite. Necessary anchors now intersect in both backends. Versioned phrase evidence reduces body I/O without changing match semantics. Distributed cluster validation is not claimed.
- Index stored by snapshot kind and ID. Staged file, SQLite quick check, FTS integrity check during build, row count and canonical-record content hash verified before publish; no overwrite of existing artifact. Local-only.

## Acceptance and remaining work
- #17: correct exact phrase / alias examples, filtered totals, stable pagination, date guard, no global candidate cap, initial navigation and procurement filtering. Navigation detection and relevance tuning are NOT complete; e.g. GPA, 医保报销 and 校车 remain weak on real corpus; require labels/metrics, source/intent and body cleanup.
- #20: SQLite reference covers 2001 documents including unique late candidate. HBase postings implementation and integration tests deferred to Phase 03.
- #23: all 5 source types in synthetic direct ID lookup and batch retrieval; HTTP/file link semantics deferred to later phases.
- #24/#27/#28: independently stored artifacts and actual source counts; cluster isolation and evaluation still open.
- #18: structured form and deadline filtering not yet implemented. Feed is not yet a feature of this phase.
- Local real full index: 8169 docs / 74 sources, ~304 MiB, build ~10.8s. Smoke: 56 docs. Timings single-run, not controlled latency benchmark. Real query relevance is not certified.

Future work: replace heuristic exclusions with explicit domain metadata, improve query intent, use labeled judgments, validate same filtered candidate sets on HBase. No Issue closed by this phase.
