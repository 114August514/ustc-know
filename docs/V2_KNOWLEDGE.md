# Phase 04 — snapshot-bound knowledge and document services

The integrated [local demo](../README.md#本机演示) uses the same extractive reader.
Proposed questions come from actual passages. Material, procedure and
deadline questions prioritize excerpts with corresponding cues over
boilerplate and repeated titles. The original offsets and requested document
order are preserved. Scans without text, restricted material and questions
with insufficient lexical support receive no invented answer. Vocabulary
mismatches may still cause abstention. The client must allow direct reading
and label excerpts as excerpts. [ADR-019](adr/019-demo-reading.md) adds an
explicit model-assisted option limited to the fictional course documents.
The historical Phase 04 results below describe the original local flow.

## Contract

Knowledge is a write-once local derived artifact, `data/knowledge/<kind>/<snapshot_id>/knowledge-8.json`. It is bound to corpus fingerprint, document count and snapshot identity, and has its own SHA-256 checksum. It does not modify the original corpus or retrieval index. Smoke and full remain isolated. A single explicit Retrieval instance supplies context and documents; SQLite/HBase domain behavior is tested against a synthetic HBase store. No implicit backend fallback.

- Evidence coordinates are Unicode code-point offsets, half-open `[start,end)`, against the exact immutable body with SHA-256 and physical 1-based line number (CRLF counts once, blank lines retained). Display-clean text strips PUA/control characters and exact navigation lines without changing evidence coordinates. Short lines/table rows are retained. Clients must translate code-point offsets to their own string offsets (e.g. JavaScript UTF-16). New HTML collection removes structural nav/header/footer/aside/script blocks before snapshot ingestion. V1-import bodies and existing FTS/HBase postings remain unchanged until an explicit new snapshot/index release.
- Form is a **candidate**, requiring supported document format, semantic title, at least two distinct field cues, acceptable parse status and no exclusion title. It is not a ground-truth label. Deadline extraction excludes age/eligibility dates, numeric ranges/week counts, reporting statistics and known internal workflow cues. It keeps explicit body years, or transparently infers from one unambiguous year in the title, or from a nearby valid publication date (within 180 days / clear year rollover). Every inferred year carries `certainty` and `year_evidence`. Unresolved dates remain in a separate `undated_deadline` feed. Internal deadlines are retained but excluded from the default user feed; `--include-internal` exposes them. Duplicate harvested copies collapse by body fingerprint and exact event evidence. This remains heuristic; labeled precision/recall is not yet certified.
- Full-corpus deadline candidates: 134 events: 69 explicit body years, 28 title-year inferences, 16 nearby publication-date inferences, 21 unresolved-year events. 21 are classified as institutional/internal. As of 2026-12-17 the default feed contains 6 upcoming dated events and 14 unresolved-year events after duplicate and internal filtering. All six upcoming events were manually spot-checked and appear action-oriented; this is not a statistically representative accuracy estimate.
- Revision edges are candidates only: same source/format, exact normalized family, known source suffix or explicit revision marker, strictly later explicit valid publication date, changed body. No guessed dates, cross-source edges or forced title similarity. Full corpus currently yields zero version edges; do not invent any. Event/form deduplication is scoped to source ID plus content fingerprint to preserve identical notices from independent sources.
- Parent URL is retained even when the parent page is absent from the index. Attachment listing uses natural title order and explicit total/next offset. Selected summary requires exactly 1–12 unique ordered document IDs and rejects missing IDs rather than truncating or rerunning search.
- Ask/analyze are extractive: ranked original spans, bounded input (up to 8 candidates / 6,000 evidence characters, 3 selected citations). Optional caller-provided selector accepts JSON evidence IDs only; invalid output falls back to extractive. It cannot supply unsupported prose, and restricted documents never reach the selector. No actual external LLM integration, async scheduler, HTTP API or network transmission in this phase. Any external transmission requires privacy approval. Suggested questions are body-cue heuristics, not guaranteed answerable questions.
- File inventory is a distinct write-once `files-1.json` artifact. Explicit local root, safe path resolution, exact size and SHA-256 at inventory and access. The legacy snapshot lacks original download digests: this verifies local bytes observed during inventory, not historical origin. Office preview uses unique temp/profile, process-group timeout cleanup, atomic hard-link publication, and snapshot/file fingerprint cache key. Phase 04 historical preview required explicitly trusted local input; superseded by the default sandbox preview below. No real campus Office file was executed for preview. HTTP file serving and cache lifecycle are later work.

## Parser and collector

Optional Python extra: `pip install '.[parsing]'` (OpenPyXL, python-docx, python-pptx, xlrd, httpx). Local PDF extraction uses Poppler `pdftotext`; scanned PDF OCR uses `pdfinfo`, `pdftoppm` and Tesseract with `chi_sim+eng`. OCR defaults to at most 20 pages at 100 DPI with a 60-second worker deadline. A timed-out PDF gets one automatic fallback at 80 DPI, at most 5 pages and 90 seconds; fallback output is always marked partial. Empty OCR pages are not treated as successful text. OCR-derived text is marked with `ocr_applied`; recognition is not equivalent to human transcription.

ZIP files are inspected without path extraction. Supported PDF/Office members are copied to generated temporary names and parsed under member-count, compressed-size, expanded-size, per-file and character budgets. When a file has a RAR/gzip/7z signature despite a ZIP-like source record, `bsdtar` lists and streams supported members to stdout; member names are never used as filesystem paths. Nested archives and unsupported sidecars remain partial/metadata-only. ZIP/RAR paths are never extracted to disk.

Legacy binary DOC/PPT:
- The default untrusted-file path first uses `antiword` (DOC) or `catppt` from `catdoc` (PPT) inside bubblewrap if those binaries are installed. Otherwise it falls back to LibreOffice conversion inside bubblewrap; this path is available on the current host and was exercised against all 588 legacy DOC/PPT files plus two OLE files mislabeled as DOCX.
- The default LibreOffice sandbox has no network, no host home mount, read-only system mounts, a 1 GiB `RLIMIT_DATA`, 128 MiB generated-file cap and a 60-second worker deadline. The input is copied into a temporary work directory. Explicit `--trusted-local` removes the 1 GiB data cap for files the operator has independently trusted, while retaining the sandbox when available.
- If neither a safe text extractor nor bubblewrap/LibreOffice is available, the parser returns metadata-only rather than silently running an untrusted Office file.

DOCX covers body paragraphs and tables; PPTX covers text frames and tables. Headers/footers, embedded images, SmartArt, chart labels, speaker notes, OCR of Office images and some hidden objects are not guaranteed. No claim of extracting every possible object.

Parsers run in isolated child processes with a deadline and POSIX resource limits. Default XLSX/XLS budgets: 128 sheets, 10,000 rows/sheet, 256 columns, 2M characters, 64 MiB input, 256 MiB expanded bytes, 50 archive members, 20 OCR pages, 100 DPI, 60 seconds; a single PDF timeout fallback is 5 pages at 80 DPI / 90 seconds. Actual cutoff sets partial and preserves reasons. XLSX resets producer dimensions, caps materialized columns, preserves formula expressions but does not evaluate them (partial), and treats empty workbooks as metadata-only. Malformed/oversize/timeout states are explicit. Resource limits are defense-in-depth, not a general-purpose hostile-file sandbox.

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

## Runtime and deep verification on the recovery snapshot

The default runtime checks artifact identity and metadata on previously verified, immutable local inputs. Deep verification scans the complete snapshot and index. It is appropriate after a suspected mutation or before release. Runtime checks alone cannot detect arbitrary post-verification changes or authorize distribution.

On recovery snapshot `d053d76c`, six alternating pairs of `knowledge-feed --kind form` runs included process startup and JSON output. With a warm cache and the first pair discarded, five runs per mode produced identical JSON. Median runtime was 113.70 ms with default checks and 1,214.13 ms with `--verify-deep` (10.68× for this command). The measurement applies to the local CLI only.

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

### Full local attachment reparse (2,098 files; after OCR, RAR and sandboxed legacy Office remediation)

| Format | Documents | Complete | Partial | Metadata-only | Unreadable scan | Failed |
| --- | ---: | ---: | ---: | ---: | ---: |
| DOC | 587 | 0 | 585 | 0 | 2 | 0 |
| DOCX | 558 | 554 | 2 | 2 | 0 | 0 |
| PDF | 767 | 758 | 9 | 0 | 0 | 0 |
| PPT | 1 | 0 | 1 | 0 | 0 | 0 |
| PPTX | 32 | 32 | 0 | 0 | 0 | 0 |
| XLS | 45 | 45 | 0 | 0 | 0 | 0 |
| XLSX | 68 | 55 | 13 | 0 | 0 | 0 |
| ZIP / RAR / gzip | 40 | 13 | 20 | 7 | 0 | 0 |
| **Total** | **2,098** | **1,457** | **630** | **9** | **2** | **0** |

Of 130 PDFs that originally had no text layer, the 100-DPI/60-second pass produced 121 complete and 2 partial results; 7 timed out. All 7 then produced text with the 80-DPI/5-page/90-second fallback and were explicitly marked partial. Combined PDF result: 758 complete, 9 partial, zero failed. Of 16 non-ZIP archives, 15 were RAR and one gzip: bsdtar plus sandboxed member parsing yielded 1 complete, 12 partial and 3 metadata-only; combined ZIP/RAR/gzip result is 13 complete, 20 partial and 7 metadata-only. The 588 legacy DOC/PPT files plus two OLE files mislabeled DOCX were converted in the network-isolated LibreOffice sandbox: 588 partial and two DOC scans unreadable by OCR. Of the 588 DOC/PPT files, 586 yielded text; both mislabeled DOCX files yielded text. Two other DOCX files have no extractable body text. XLSX partial reasons overlap: formula_not_evaluated (6), row_budget (3), column_budget (4), character_budget (3). Combined result: 1,457 complete, 630 partial, 9 metadata-only, 2 unreadable scans, zero hard failures. Thus 2,087/2,098 (99.48%) have extractable text; the remaining 11 are explicitly identified as no-text/unsupported rather than false successes.

A local redacted review template was exported to `data/knowledge-review/phase04-review.csv`: 243 form candidates, 125 public-source deadline candidates, 50 form controls and 50 deadline controls (468 rows). Duplicate suppression is scoped to source ID, so identical notices from different sources are not silently collapsed. Restricted-source documents are excluded; email, phone and ID-number patterns are redacted. Ground-truth cells are blank and require human annotation. This file is local-only and is not committed.

Synthetic tests: 63 passing, including exact Unicode/line offsets, eligibility/statistical date rejection, year inference evidence, unresolved-year feed, internal deadline filtering, duplicate dedupe, selected IDs, invalid model output, restricted selector, 23-attachment pagination, immutable inventory/tamper, converter process-group cleanup, OCR page budgets, ZIP member/path limits, 10/11 sheet and 1,500/1,501 row boundaries, 256-column cap, formula status, dynamic download-center quotas, cross-sheet keyword search and same-backend service parity. The real synthetic legacy DOC conversion is exercised through the default bubblewrap network-isolated path with the 1 GiB data limit. CI installs optional Python parser dependencies and uses synthetic data only.

## Acceptance boundary

Refs #18 #19 #22 #23 #25 #26. Do not automatically close original issues. Remaining blockers:
1. Human-labeled form/deadline/recommendation quality evaluation. The <5% false-positive target is not certified.
2. OCR retry is complete: all 130 scanned PDFs now have complete or explicit partial status (121 complete, 9 partial). The 588 legacy DOC/PPT files now use a network-isolated LibreOffice sandbox by default; 586 produced text and two remain unreadable scans. `antiword`/`catdoc` can improve direct text extraction if later installed, but are no longer required for current coverage.
3. Review the 9 metadata-only archive records and two unreadable DOC scans. OCR of embedded Office images and complete extraction of headers/footers/SmartArt/notes are not guaranteed.
4. Build a **new candidate full snapshot** from reparsed content, rebuild SQLite and a real HBase index, and validate cross-backend parity before any release. Original snapshots/indexes remain untouched. No live HBase service was available during this acceptance; HBase parity is synthetic MemoryStore only.
5. Live-site crawler coverage across the actual source list, DNS/private-IP safeguards and rate-limit/backpressure validation.
6. #22/#23 frontend and HTTP integration, request-race handling, preview/highlight/copy, and production file serving belong to the next API/Web phase; they are not completed by this core-service PR.
7. #19 external LLM integration, async scheduling, recommendation quality and privacy approval remain open.

No `contrib/` edits or V1 changes. No issue is auto-closed.

## Candidate snapshot: conservative recovery and local A/B comparison

The recovery candidate is separate from the existing released artifacts. The
parent snapshot is ba39fd4d73edc3f2fba627d9007f842512820e9c55293a7ef80ac361b695a4e7;
candidate d053d76cb69feecb1244bffd07a0e4cb01c6d8ee85a2f8640e6cf6b0d5bb8e69.
Candidate data remains local-only under data/candidates/phase04-250a97c/.
The parser revision is 250a97c, source fingerprint
68782c1fd24e36d0c21bd99a35aefdda8e5e03d31001570501185f66c265d953.
Use scripts/reparse_candidate.py and scripts/build_candidate.py with explicit
snapshot, file root, cache, original index and knowledge paths. Both support
--selection recovery; --selection all requires every attachment checkpoint.
Recovery includes all previously incomplete attachments and all DOCX, XLS,
XLSX, PPTX and archives. Complete nonempty DOC/PDF are preserved. Checkpoints
are private and bound to the file hash, parent snapshot and parser budget;
candidate output records every selection decision. A nonempty reparse must
contain the normalized prior body to replace it; incompatible results are
retained in the private cache for review, not concatenated into canonical text.

Actual recovery run: 944 reparsed, 1,154 not reparsed. 182 empty bodies recovered
(130 PDF, 35 archive, 13 DOC, 2 DOCX, 1 PPTX, 1 PPT); 1 expanded, 190 equivalent,
562 non-superset results retained as prior text, 9 unavailable or empty.
All 8,169 document IDs and 74 source counts retained. Text-bearing attachments
1,907 -> 2,089 / 2,098; characters 8,554,595 -> 12,371,600. Remaining nine:
5 archives, 2 DOC, 2 DOCX. Selected status counts are inherited or candidate
statuses, not an all-format reparse accuracy score.

Candidate SQLite index: 344,875,008 bytes, 12.581s build and verification.
Knowledge and inventory build/verification: 11.136s; 141 deadline and 3,955
contact evidence spans verified. Original snapshot and index reverified.
20 fixed queries in each of two scopes (all documents, attachments only):
12 increased result counts and 8 unchanged in each scope; none decreased.
Median across per-query P50 latency (five alternating sequential repetitions):
all 1.566 -> 2.126ms, attachment 1.241 -> 1.886ms. Worst candidate per-query
P50: 25.543ms all, 11.194ms attachments. Ten body-only recovery probes, selected
from public recovered text, now retrieve the target within ranks 1–4 using
source/format filters. These selected probes establish retrieval of new text,
not representative recall or relevance. Top-ten membership changed for some
queries; no labeled ranking improvement is claimed. Default dated/undated/form
feed counts 6/14/231 -> 7/17/233. Candidate knowledge still needs fresh human
labels; HBase rebuild and actual backend parity remain pending. No release
pointer moved.

## Reuse-first engineering policy

Retain existing SQLite FTS5, Kafka/Hadoop/Spark/HBase and supported parser
libraries. New dependencies require a documented gap, license/security review,
a bounded local test, comparison against the existing baseline and a rollback
path. Do not replace the course-required distributed backend or stable fast
path merely to adopt a new tool.

- Apache Tika / POI is the first alternative to evaluate for legacy Office and
  mixed-format extraction; use a version-pinned local isolated worker.
  https://tika.apache.org/
- Docling is a candidate for difficult PDF layout/table/image cases; benchmark
  local CPU/memory/time and Chinese extraction quality before adoption.
  https://docling-project.github.io/docling/
- Scrapy is the preferred candidate for production crawl scheduling,
  retries, throttling and robots policy; keep campus-specific discovery and
  source rules separate. https://docs.scrapy.org/en/latest/topics/autothrottle.html
- Reuse the existing evaluation contract with independently labeled relevant
  IDs for Hit@5/MRR rather than treating match counts as retrieval quality.
- Keep snapshot identity, privacy boundaries, campus aliases, actionable
  deadline semantics and evidence validation as project-specific contracts.

These alternatives are evaluated candidates, not installed or benchmarked
dependencies. No external document service or corpus upload is authorized.


## Phase 05: default isolated Office preview

Office preview now requires LibreOffice, bubblewrap and util-linux prlimit on a
supported POSIX host. It never falls back to unsandboxed conversion. Missing
tools, converter errors/timeouts and unsupported formats yield no preview;
the original download path remains separate. This is still local-only, not
authorization to serve a campus file. Use:

```sh
python -m ustc_know.cli file-preview DOCUMENT_ID --snapshot "$SNAPSHOT" \
  --index "$SQLITE_INDEX" --knowledge "$KNOWLEDGE" --files-root "$FILES_ROOT" \
  --inventory "$INVENTORY" --cache data/previews
```

Reuse the bubblewrap builder from legacy parsing, with isolated network and
namespaces, cleared environment, no host home or full /etc mount, selected
read-only runtime paths, read-only copied input, writable private work
directory, process-group timeout, 64 MiB input limit, 128 MiB output file limit,
1 GiB data limit, CPU and file-descriptor limits. The sandbox is not a VM;
these are per-process limits, not an aggregate RAM or disk quota. A separate
deployment-level resource boundary is still needed for untrusted public traffic.

Preview cache key includes snapshot, input SHA-256, format, conversion policy
version and actual LibreOffice version. Old trusted-local cache is not reused.
Single-flight file lock bounds concurrent duplicate conversion; lock wait and
conversion have separate bounded timeouts. Output must be a regular non-symlink
file with a PDF header and bounded size before atomic publication. This is not
a full PDF security validation; browser/API integration and cache lifecycle
remain pending. The parser source fingerprint now includes the shared sandbox
and preview module, so future reparses require new cache context; prior
candidate/release evidence is not modified.

Local Arch Linux real synthetic tests: DOC/DOCX/PPT/PPTX/XLS/XLSX each produced
a bounded PDF-header-bearing file in 1.244–1.399s; four concurrent DOCX preview
requests returned one cache result in 1.404s; mocked test confirms one
conversion. No real campus file was used in this test. Security limits and
compatibility on other hosts are not established by these fixtures.
