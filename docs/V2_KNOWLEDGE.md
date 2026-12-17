# Phase 04 — snapshot-bound knowledge and document services

## Contract

Knowledge is a write-once local derived artifact, `data/knowledge/<kind>/<snapshot_id>/knowledge-3.json`. It is bound to the corpus fingerprint, document count and snapshot identity, and contains its own SHA-256 checksum. It does not modify the original corpus or retrieval index. Smoke and full remain isolated. A single explicit Retrieval instance supplies context and documents; SQLite/HBase domain behavior is tested with a synthetic HBase store. No implicit backend fallback.

- Evidence coordinates are Unicode code-point offsets, half-open `[start,end)`, against the exact immutable body with SHA-256 and physical 1-based line number (CRLF counts once, blank lines retained in numbering). Display-clean text strips PUA/control characters and exact navigation lines without changing evidence coordinates. Short lines/table rows retained; clients must translate Unicode code points to their own string offsets (e.g. JavaScript UTF-16). New HTML collection removes structural nav/header/footer/aside/script blocks before snapshot ingestion. Previously indexed V1-import bodies and FTS/HBase postings are unchanged until an explicit new snapshot/index release.
- Form is a **candidate** (file format, semantic title, at least two distinct field cues, parse status, exclusion terms). It is not a ground-truth label. Deadline candidate requires action/deadline cues, filters teacher/procurement/review contexts, preserves explicit date and optional time. Unknown year stays unknown; upcoming feed excludes unknown/past dates and deduplicates same document/date/time. Date-only feed semantics do not infer a time zone or expire within the current day. These are conservative heuristics; labeled precision/recall and target false positives <5% remain final evaluation work.
- Revision edges are candidates only: same source/format, exact normalized family, known source suffix or explicit revision marker, strictly later explicit valid publication date, changed body. No guessed dates, cross-source edges, or forced title similarity.
- Parent URL retained even if absent in the index. Attachment page uses natural title ordering and explicit total/next offset; selected summary requires exactly 1–12 unique ordered document IDs and rejects missing IDs instead of truncating or rerunning search.
- Ask/analyze are extractive: ranked original spans, bounded character budget (up to 8 candidates / 6,000 evidence characters, 3 selected citations). Optional caller-provided selector accepts only JSON evidence IDs; non-JSON/invalid/out-of-range responses fall back to extractive. It cannot supply unsupported prose, and restricted documents never reach the selector. No actual external LLM integration, async scheduler or network transmission in this phase; any later external transmission requires privacy approval. Questions are proposed from body cues, not guaranteed to be answerable.
- File inventory is a distinct write-once `files-1.json` artifact. Explicit local root, safe path resolution, exact size and SHA-256 at inventory and access. The legacy snapshot lacks an original download digest: this verifies local bytes observed during inventory, not their historical origin. Office preview uses unique temp/profile, atomic hard-link publication, snapshot and file fingerprint key; ZIP has no preview. Conversion is only for explicitly trusted local input; it is not an untrusted-file sandbox, and no real campus Office file was executed for preview. HTTP file serving and cache lifecycle are later work.

## Parser and collector

Optional extra `pip install '.[parsing]'` (OpenPyXL, python-docx, python-pptx, xlrd, defusedxml, httpx). PDF uses local pdftotext. Legacy DOC/PPT conversion requires explicit trusted-local flag and returns partial for PDF conversion. ZIP is metadata-only, no extraction. DOCX covers body paragraphs and tables; PPTX covers text frames/tables; no OCR, no claim to extract every drawing, hidden sheet object, header/footer or embedded media.

Parsers run in isolated child processes with a deadline, on POSIX memory/file resource limits and bounded ZIP expanded size. Default XLSX/XLS budgets: 128 sheets, 10,000 rows/sheet, 256 columns, 2M characters, 64 MiB input, 256 MiB expanded bytes, 30 seconds. Actual cutoff sets partial and preserves reasons. XLSX resets declared dimensions, preserves formula expressions but does not evaluate them (partial), empty workbook is metadata-only. Malformed/oversize/timeout states are explicit. Resource limits are not a security sandbox.

`collect_site(client, seeds, allowed_hosts, site, files_root, budget)` is a bounded single-site collector with injectable HTTP client; new files_root required. A page indexing quota is independent of discovery and attachment request quotas. Dynamic candidates are confirmed by file signatures/OOXML entries, no JavaScript execution. Embedded iframe/object/attribute/literal download paths recognized. Manual redirect host/scheme/port validation, response byte/time budgets, diagnostics. TLS verification should remain enabled in the supplied client. No live campus crawl, DNS/network sandbox or multi-site scheduler is claimed. MockTransport test exercises page quota 1 and 2: both download two real XLSX files, keep parent URL, indexed parent count 0/2, verify cross-sheet term in SQLite and reject external redirect. New ingestion outputs raw import records for the existing snapshot builder; collection never mutates a prior snapshot.

## Reproduction

All actual data and outputs are local-only. Run from V2 using explicit paths.

```bash
export PYTHONPATH="$PWD/src"
python -m ustc_know.cli knowledge-build "$SNAPSHOT" --root data/knowledge
python -m ustc_know.cli file-inventory-build "$SNAPSHOT" --files-root "$FILES_ROOT" --root data/knowledge
python -m ustc_know.cli knowledge-feed --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" --as-of 2026-12-17 --kind deadline
python -m ustc_know.cli document-analyze --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" "$DOCUMENT_ID"
python -m ustc_know.cli document-ask --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" "$DOCUMENT_ID" '申请材料有哪些？'
python -m ustc_know.cli parse-local "$FILE" --format xlsx
# Aggregate-only, all XLSX and three small samples per other format,
# real preview conversion of a synthetic DOCX (not actual campus Office).
python scripts/validate_knowledge_local.py --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --artifact-root data/knowledge --files-root "$FILES_ROOT" --as-of 2026-12-17 --reparse --preview-test
```

Other CLI operations: document-text, attachments, selected-summary, file-locate. The CLI verifies the explicit snapshot/index before opening knowledge; service instances can be reused without repeated full verification. It is not an HTTP server.

## Actual local acceptance (Dec 17, 2026)

| Metric | Smoke | Full |
| --- | ---: | ---: |
| Canonical documents | 56 | 8169 |
| Knowledge artifact bytes | 34833 | 5953748 |
| Knowledge build wall seconds | 0.046 | 7.54 |
| Form candidates (before feed exclusion) | 3 | 243 |
| Deadline candidates | 0 | 135 |
| Explicit dates / explicit times | 0 / 0 | 73 / 32 |
| Upcoming date-filtered candidates (as-of Dec 17) | 0 | 12 |
| Form feed candidates | 3 | 242 |
| Parent URL present (all document formats) | 47 | 8072 |
| Indexed parent (all document formats) | 25 | 6205 |
| Revision candidates | 0 | 0 |
| Original date/contact spans verified | 9 | 4067 |
| Cached files verified by size and inventoried | 23 | 2098 |
| Missing / size mismatch | 1 / 0 | 0 / 0 |

The smoke corpus contains one missing local attachment; this is explicitly recorded, not a fabricated download. Revision rules produced zero edges on this corpus, rather than asserting unsupported versions. Form/deadline counts are heuristic outputs, not labeled accuracy. Final full feed timing (30 sequential in-memory calls, no network, no LLM): deadlines P50 0.416ms/P95 0.766ms; forms P50 0.343ms/P95 0.572ms. Does not include initial build/load or API latency.

Reparsed all 68 real XLSX: 59 complete, 9 partial (6 formula_not_evaluated, 3 row_budget). Three small public samples each: DOCX 3 complete, XLS 3 complete, PPTX 3 complete, PDF 2 complete/1 unreadable_scan. Actual LibreOffice conversion of generated synthetic DOCX: 4 concurrent requests, one published valid PDF, 0.896s. Original corpus and indexes unchanged; reparse output is not silently promoted or indexed over the already released full snapshot.

40 synthetic tests pass (17 new Phase 04 tests plus prior 23), including exact Unicode/line offsets, date/time and unknown year, conservative forms/versions, selected IDs, invalid model output, restricted selector, 23 attachment pagination, immutable inventory/tamper, mocked preview race, 10/11 sheet and 1500/1501 row boundaries, empty workbook, formula status, real mocked download centre, final sheet keyword search, and same-backend domain service parity. CI installs optional parser dependencies and uses synthetic data only.

## Acceptance boundary

Refs #18 #19 #22 #23 #25 #26. Do not automatically close original issues. Remaining: labeled form/date and recommendation quality, full new corpus cleanup/reparse and rebuilt cross-backend index release, actual live-site crawler coverage, final API/async/backpressure and frontend previews/copy/highlight, live HBase knowledge API integration, final course/privacy/evaluation acceptance. No `contrib/` edits or V1 changes.
