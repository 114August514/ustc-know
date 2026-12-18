# GitHub issue acceptance matrix

The [course delivery checklist](COURSE_DELIVERY.md) and [ADR-020](adr/020-v2-main.md) separate source promotion, course submission and production access.

The historical matrix remains evidence and regression requirements. New priorities, architecture choices and merge/release gate separation follow [V2 Blueprint](V2_BLUEPRINT.md); no open issue is automatically closed.

Source: https://github.com/114August514/ustc-know/issues (21 issues: 14 open, 7 closed at kickoff). Open issues remain open; these are acceptance gates, not completion claims.

| Issue | Priority | V2 acceptance gate |
| --- | --- | --- |
| #7 | P0 delivery | Real full snapshot cluster evidence, same-batch report, demo, package; preserve V1 deadline path |
| #17 | P0 | Symmetric tokenization, campus synonyms and phrase semantics; clean result set, exact filtered counts, stable paging, valid dates, same backend context |
| #18 | P0 | Semantic forms, <5% false positives on labeled set, actionable deadlines, clean body, conservative version chains and full attachment pagination |
| #19 | P0 | Useful recommended questions; exact Unicode/paragraph offsets, valid evidence IDs and bounded LLM input, non-JSON fallback, nonblocking feed, safe preview concurrency |
| #20 | P0 | 1999/2000/2001 postings tests; full recall under site/attachment filters and newest sort; shard high-frequency postings |
| #21 | P0 | Delivery acknowledgments, partition offsets, explicit failure, newest duplicate resolution, HDFS identity/checksum verification and rerun isolation |
| #22 | P1 | Exact selected IDs for feed/search synthesis, explicit selection limits, A→B→A stale response protection |
| #23 | P0 | Direct doc_id lookup including 4 extra sources, consistent backend/snapshot for links and files, ordered batch retrieval |
| #24 | P0 | Full A → smoke → full B isolation; A unchanged, B no stale postings; artifact validation and region verification |
| #25 | P1 | Dynamic/embedded attachment discovery under quotas; parent URL retained even when parent not indexed; site diagnostics |
| #26 | P1 | All sheets within budget, 10/11 sheets and 1500/1501 rows tests, explicit partial parsing and reason |
| #27 | P1 | Configured vs actual covered sources, source kinds, attachment counts from same snapshot; 4-site and 1-site fixtures |
| #28 | P0 | Explicit HBase evaluation and expected snapshot, fail on 503/fallback/wrong batch, relevance judgments and Hit@5/MRR |
| #29 | P1 | Summary uses actual selected/visible result IDs, complete URL round-trip including filters and sorting; honest download wording |

Closed issues #1, #3–#6, #13, #15 are functional regression requirements. #15 comment additionally requires search tabs to preserve the active query, department filtering and URL state, aligned layout, sort toggle, overview preference and keyboard navigation. PRs are not counted as issues.

Initial snapshot foundation covers part of #24/#27/#28 only; none is closed. Remaining gates require implementation and validation. Do not copy real or restricted corpus into Git; synthetic fixtures in CI.
