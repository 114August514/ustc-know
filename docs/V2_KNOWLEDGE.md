# Phase 04 — snapshot-bound knowledge and document services

## Contract

Knowledge is a write-once local derived artifact, `data/knowledge/<kind>/<snapshot_id>/knowledge-8.json`. It is bound to corpus fingerprint, document count and snapshot identity, and has its own SHA-256 checksum. It does not modify the original corpus or retrieval index. Smoke and full remain isolated. A single explicit Retrieval instance supplies context and documents; SQLite/HBase domain behavior is tested against a synthetic HBase store. No implicit backend fallback.

- Evidence coordinates are Unicode code-point offsets, half-open `[start,end)`, against the exact immutable body with SHA-256 and physical 1-based line number (CRLF counts once, blank lines retained). Display-clean text strips PUA/control characters and exact navigation lines without changing evidence coordinates. Short lines/table rows are retained. Clients must translate code-point offsets to their own string offsets (e.g. JavaScript UTF-16). New HTML collection removes structural nav/header/footer/aside/script blocks before snapshot ingestion. V1-import bodies and existing FTS/HBase postings remain unchanged until an explicit new snapshot/index release.
- Form is a **candidate**, requiring supported document format, semantic title, at least two distinct field cues, acceptable parse status and no exclusion title. It is not a ground-truth label. Deadline extraction excludes age/eligibility dates, numeric ranges/week counts, reporting statistics and known internal workflow cues. It keeps explicit body years, or transparently infers from one unambiguous year in the title, or from a nearby valid publication date (within 180 days / clear year rollover). Every inferred year carries `certainty` and `year_evidence`. Unresolved dates remain in a separate `undated_deadline` feed. Internal deadlines are retained but excluded from the default user feed; `--include-internal` exposes them. Duplicate harvested copies collapse by body fingerprint and exact event evidence. This remains heuristic; labeled precision/recall is not yet certified.
- Full-corpus deadline candidates: 134 events: 69 explicit body years, 28 title-year inferences, 16 nearby publication-date inferences, 21 unresolved-year events. 21 are classified as institutional/internal. As of 2026-12-17 the default feed contains 6 upcoming dated events and 14 unresolved-year events after duplicate and internal filtering. All six upcoming events were manually spot-checked and appear action-oriented; this is not a statistically representative accuracy estimate.
- Revision edges are candidates only: same source/format, exact normalized family, known source suffix or explicit revision marker, strictly later explicit valid publication date, changed body. No guessed dates, cross-source edges or forced title similarity. Full corpus currently yields zero version edges; do not invent any. Event/form deduplication is scoped to source ID plus content fingerprint to preserve identical notices from independent sources.
- Parent URL is retained even when the parent page is absent from the index. Attachment listing uses natural title order and explicit total/next offset. Selected summary requires exactly 1–12 unique ordered document IDs and rejects missing IDs rather than truncating or rerunning search.
- Ask/analyze are extractive: ranked original spans, bounded input (up to 8 candidates / 6,000 evidence characters, 3 selected citations). Optional caller-provided selector accepts JSON evidence IDs only; invalid output falls back to extractive. It cannot supply unsupported prose, and restricted documents never reach the selector. No actual external LLM integration, async scheduler, HTTP API or network transmission in this phase. Any external transmission requires privacy approval. Suggested questions are body-cue heuristics, not guaranteed answerable questions.
- File inventory is a distinct write-once `files-1.json` artifact. Explicit local root, safe path resolution, exact size and SHA-256 at inventory and access. The legacy snapshot lacks original download digests: this verifies local bytes observed during inventory, not historical origin. Office preview uses unique temp/profile, process-group timeout cleanup, atomic hard-link publication, and snapshot/file fingerprint cache key. Preview conversion is only for explicitly trusted local input. It is not a security sandbox and no real campus Office file was executed for preview. HTTP file serving and cache lifecycle are later work.

## Parser and collector

Optional Python extra: `pip install '.[parsing]'` (OpenPyXL, python-docx, python-pptx, xlrd, httpx). Local PDF extraction uses Poppler `pdftotext`; scanned PDF OCR uses `pdfinfo`, `pdftoppm` and Tesseract with `chi_sim+eng`. OCR defaults to at most 20 pages at 150 DPI, with a character budget and worker deadline. OCR-derived text is marked with `ocr_applied`; recognition is not equivalent to human transcription.

ZIP files are inspected without path extraction. Supported PDF/Office members are copied to generated temporary names and parsed under member-count, compressed-size, expanded-size, per-file and character budgets. Nested archives and unsupported sidecars remain partial/metadata-only. ZIP paths are never used as filesystem paths.

Legacy binary DOC/PPT:
- Default untrusted-file path uses `antiword` (DOC) or `catppt` from `catdoc` (PPT), if installed, inside a bubblewrap network-isolated sandbox. Those system packages are **not installed on the current host**, so the 587 DOC and 1 PPT files remain metadata-only for now.
- Explicit `--trusted-local` permits LibreOffice conversion in an isolated network namespace. It is only for files the operator has explicitly trusted; it is not the default for downloaded campus files. The conversion runs with a larger address-space allowance and a strict process timeout.
- If the sandbox or safe text extractor is unavailable, the parser returns metadata-only rather than silently executing untrusted Office content.

DOCX covers body paragraphs and tables; PPTX covers text frames and tables. Headers/footers, embedded images, SmartArt, chart labels, speaker notes, OCR of Office images and some hidden objects are not guaranteed. No claim of extracting every possible object.

Parsers run in isolated child processes with a deadline and POSIX resource limits. Default XLSX/XLS budgets: 128 sheets, 10,000 rows/sheet, 256 columns, 2M characters, 64 MiB input, 256 MiB expanded bytes, 50 archive members, 20 OCR pages, 150 DPI, 30 seconds. Actual cutoff sets partial and preserves reasons. XLSX resets producer dimensions, caps materialized columns, preserves formula expressions but does not evaluate them (partial), and treats empty workbooks as metadata-only. Malformed/oversize/timeout states are explicit. Resource limits are defense-in-depth, not a general-purpose hostile-file sandbox.

`collect_site(client, seeds, allowed_hosts, site, files_root, budget)` is a bounded single-site collector with injectable HTTP client; the destination files root must be new. Page indexing quota is independent of discovery and attachment quotas. Dynamic candidates are confirmed by file signatures/OOXML entries; no JavaScript execution. Embedded iframe/object/attribute/literal download paths are recognized. Redirect host/scheme/port validation, response byte/time budgets and diagnostics are enforced. TLS verification must remain enabled in the supplied client. DNS rebinding/private-IP filtering and a network sandbox are not claimed. No live campus crawl or multi-site scheduler has been run. MockTransport tests exercise page quotas 1 and 2, two real synthetic XLSX attachments, retained parent URL, cross-sheet search and external redirect rejection. Collection returns raw import records for the existing snapshot builder and never mutates a prior snapshot.

## Reproduction

All real corpus and attachment outputs are local-only. Run from V2 using explicit paths.

```bash
export PYTHONPATH="$PWD/src"
python -m ustc_know.cli knowledge-build "$SNAPSHOT" --root data/knowledge
python -m ustc_know.cli file-inventory-build "$SNAPSHOT" --files-root "$FILES_ROOT" --root data/knowledge
python -m ustc_know.cli knowledge-feed --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" --as-of 2026-12-17 --kind deadline
python -m ustc_know.cli knowledge-feed --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" --as-of 2026-12-17 --kind undated_deadline
python -m ustc_know.cli knowledge-feed --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" --as-of 2026-12-17 --kind deadline --include-internal
python -m ustc_know.cli document-analyze --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" "$DOCUMENT_ID"
python -m ustc_know.cli document-ask --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" "$DOCUMENT_ID" '申请材料有哪些？'
python -m ustc_know.cli parse-local "$FILE" --format xlsx
# Trusted local Office conversion only when the operator explicitly trusts the file:
python -m ustc_know.cli parse-local "$FILE" --format doc --trusted-local
# Aggregate-only all-format local reparse, plus synthetic DOCX preview concurrency test:
python scripts/validate_knowledge_local.py --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --artifact-root data/knowledge --files-root "$FILES_ROOT" --as-of 2026-12-17 --reparse --preview-test --parser-workers 4
# Export a redacted review template. Ground-truth cells are intentionally blank:
python scripts/export_knowledge_review.py --snapshot "$SNAPSHOT" --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" --output data/knowledge-review/phase04-review.csv
```

Other CLI operations: document-text, attachments, selected-summary and file-locate. The CLI verifies the explicit snapshot/index before opening knowledge; service instances can be reused without repeated full verification. It is not an HTTP server.

## Actual local acceptance (Dec 17, 2026)

| Metric | Smoke | Full |
| --- | ---: | ---: |
| Canonical documents | 56 | 8,169 |
| Knowledge artifact bytes | 34,833 | 5,961,674 |
| Knowledge build wall seconds | 0.079 | 11.981 |
| Form candidates (before feed dedupe) | 3 | 243 |
| Form feed after source/body/title dedupe | 3 | 231 |
| Deadline events | 0 | 134 |
| Explicit body year / title-inferred / publication-inferred / unresolved | 0 / 0 / 0 / 0 | 69 / 28 / 16 / 21 |
| Upcoming dated feed / undated feed (as-of Dec 17) | 0 / 0 | 6 / 14 |
| Institutional deadline events retained but hidden by default | 0 | 21 |
| Parent URL present (all document formats) | 47 | 8,072 |
| Indexed parent (all document formats) | 25 | 6,205 |
| Revision candidates | 0 | 0 |
| Original date/contact spans verified | 9 | 4,066 |
| Cached files verified by size and inventoried | 23 | 2,098 |
| Missing / size mismatch | 1 / 0 | 0 / 0 |

The smoke corpus contains one missing local attachment; this is explicitly recorded, not a fabricated download. Revision rules produce zero edges on this corpus rather than asserting unsupported versions. Form/deadline counts remain heuristic outputs, not labeled accuracy. Full feed timing (30 sequential in-memory calls, no network or LLM): deadline P50 1.098ms/P95 1.353ms; undated P50 0.644ms/P95 1.085ms; form P50 1.509ms/P95 1.649ms. Does not include initial build/load or API latency. File inventory took 3.012s.

### Full local attachment reparse (2,098 files; before legacy extractor installation)

| Format | Documents | Complete | Partial | Metadata-only | Failed |
| --- | ---: | ---: | ---: | ---: | ---: |
| DOC | 587 | 0 | 0 | 587 | 0 |
| DOCX | 558 | 554 | 0 | 2 | 2 |
| PDF | 767 | 731 | 0 | 0 | 36 |
| PPT | 1 | 0 | 0 | 1 | 0 |
| PPTX | 32 | 32 | 0 | 0 | 0 |
| XLS | 45 | 45 | 0 | 0 | 0 |
| XLSX | 68 | 55 | 13 | 0 | 0 |
| ZIP | 40 | 12 | 8 | 4 | 16 |
| **Total** | **2,098** | **1,429** | **21** | **594** | **54** |

Of 130 PDFs that originally had no text layer, 94 were OCR-complete at the initial 150-DPI/20-page pass; 36 exceeded the 30-second worker deadline. A lower-DPI retry of all 130 scanned PDFs (100 DPI, 20 pages, 60-second worker budget) is in progress; 50/130 had completed at the time of this revision. DOCX failures include malformed/non-ZIP files and parse errors; two DOCX files have no extractable body text. XLSX partial reasons overlap: formula_not_evaluated (6), row_budget (3), column_budget (4), character_budget (3). ZIP failures include malformed/non-ZIP archives; partial/metadata-only members are never promoted to complete.

A local redacted review template was exported to `data/knowledge-review/phase04-review.csv`: 243 form candidates, 125 public-source deadline candidates, 50 form controls and 50 deadline controls (468 rows). Duplicate suppression is scoped to source ID, so identical notices from different sources are not silently collapsed. Restricted-source documents are excluded; email, phone and ID-number patterns are redacted. Ground-truth cells are blank and require human annotation. This file is local-only and is not committed.

Synthetic tests: 53 passing, including exact Unicode/line offsets, eligibility/statistical date rejection, year inference evidence, unresolved-year feed, internal deadline filtering, duplicate dedupe, selected IDs, invalid model output, restricted selector, 23-attachment pagination, immutable inventory/tamper, converter process-group cleanup, OCR page budgets, ZIP member/path limits, 10/11 sheet and 1,500/1,501 row boundaries, 256-column cap, formula status, dynamic download-center quotas, cross-sheet keyword search and same-backend service parity. The real synthetic legacy DOC conversion is exercised only with explicit trusted-local opt-in and bubblewrap network isolation. CI installs optional Python parser dependencies and uses synthetic data only.

## Acceptance boundary

Refs #18 #19 #22 #23 #25 #26. Do not automatically close original issues. Remaining blockers:
1. Human-labeled form/deadline/recommendation quality evaluation. The <5% false-positive target is not certified.
2. OCR retry for all 130 scanned PDFs (36 timed out in the first pass); install `antiword` and `catdoc` (system packages) to safely parse the 588 legacy DOC/PPT files by default. The current host does not have these binaries. Explicit trusted-local LibreOffice conversion is available but not the default for downloaded files.
3. Repair/review malformed DOCX and ZIP archives; OCR of embedded Office images and complete extraction of headers/footers/SmartArt/notes are not guaranteed.
4. Build a **new candidate full snapshot** from reparsed content, rebuild SQLite and a real HBase index, and validate cross-backend parity before any release. Original snapshots/indexes remain untouched. No live HBase service was available during this acceptance; HBase parity is synthetic MemoryStore only.
5. Live-site crawler coverage across the actual source list, DNS/private-IP safeguards and rate-limit/backpressure validation.
6. #22/#23 frontend and HTTP integration, request-race handling, preview/highlight/copy, and production file serving belong to the next API/Web phase; they are not completed by this core-service PR.
7. #19 external LLM integration, async scheduling, recommendation quality and privacy approval remain open.

No `contrib/` edits or V1 changes. No issue is auto-closed.
