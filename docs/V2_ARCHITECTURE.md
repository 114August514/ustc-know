# V2 architecture decisions

> Historical foundation architecture. For the current React client, see [ADR-009](adr/009-frontend.md). [ADR-020](adr/020-v2-main.md) supersedes the migration condition in step 6. V2 uses `main` and the V1 baseline is `v1-final`.

- V1 baseline: 0096e5e303521430062448a2ab4d095a3e60b3d5. Historical source and tests are available via Git. V2 has no runtime imports from V1; reuse vetted algorithms individually.
- One-way import of raw corpus, not compatibility with old indexes. Preserve validated URL-derived identity to retain attachment linkage; change field names/contract freely. All snapshots private until a separate release audit.
- Immutable snapshot identity from schema version, kind, source SHA-256, canonical corpus SHA-256 and actual counts. Smoke/full are separate. Staging plus verification before publishing a snapshot directory. No active pointer yet.
- Every derived HDFS/Parquet/Hive/HBase/SQLite artifact MUST bind the same snapshot ID; use unique run targets and explicit verification. Never overwrite full with smoke. Kafka delivery and offset completeness, ID-set and content verification mandatory before publishing.
- Single query specification and tokenizer for both backends; full candidate recall before filters/order/paging, deterministic tie-breakers; exact filtered counts. HBase postings sharded, not truncated. Score parity is not required but query semantics and identity are.
- Resolve backend and snapshot once, pass explicit context through search/feed, document, attachments, synthesis, analysis and MCP. Reject inconsistent versions. No silent evaluation fallback. Summary citations must come from selected IDs/current result snapshot.
- Extract structured deadlines, forms and source context at indexing; treat ambiguous dates as unknown; separate audience and event type. Use one normalized text/offset contract. LLM is optional, bounded, validated, and never a source of truth.
- Separate ingestion network policy, parser resource limits, privacy audit and release gates. Do not export credentials, personal records or restricted source content without review.
- Retain Kafka, Hadoop, Spark, HBase, Hive, SQLite, Lit and Material Web as course/product requirements. Keep original source config and design specification as reference, not active application.
- V1 data and runtime read-only during V2 development. Local commits only unless explicitly agreed to publish. V2 uses its own ignored data directory and environments.

## Development sequence

1. Corpus contracts and immutable snapshots (initial implementation).
2. Shared analyzer, SQLite reference index, exact filters/pagination and document identity.
3. Kafka/HDFS batch validation, Spark/HBase/Hive snapshot-specific artifacts and explicit evaluation.
4. Knowledge/document services and typed API; restore validated V1 parser/preview/version rules.
5. Lit UI state controllers and full browser contract tests.
6. Compare both backends on real data, privacy review, course delivery and migration of main only after acceptance.
