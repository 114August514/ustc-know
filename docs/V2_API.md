# Phase 05: FastAPI / Pydantic contract

## Course demonstration

Run `PYTHONPATH=src uv run --offline --no-sync python scripts/serve_demo.py`
after installing the locked API dependencies. It listens on 127.0.0.1:8000.
If `web/dist` exists, it serves that build at the same origin. The separate
demo entry point only accepts the bundled fictional fixture, checks its
digest and exact snapshot identity and verifies the temporary SQLite index.
There is no corpus argument, approval generator or switch on the operator API.
The fixed demonstration date is 2026-12-18. Only this mode returns
`demo: true` and `demo_date` from health. It exports one blank synthetic
form as CSV from its verified text. This never exposes a source file path.
Export the shared schema with `--openapi web/openapi.json`.

### Optional grounded answers

The course app can use the official OpenAI Python SDK and the existing
Qoder loopback gateway. See [ADR-019](adr/019-demo-reading.md). Install
with `uv sync --locked --extra api --extra llm` and start with
`PYTHONPATH=src uv run --offline --no-sync python scripts/serve_demo.py --qoder`.
The operator supplies `QODER_API_KEY` in the environment, never the browser.
The offline option for uv only disables dependency resolution on the network.
The AI buttons use existing credits and send the fictional question and
authorized demo text to a remote model. Never enter personal or real material.
The prompt is bounded, requests are serial, limited to 48 seconds with no
retry and capped at 24 per process. A timeout may still incur credit usage.

Model requests require a user action confirming demo content, the
`X-Demo-Question: confirmed` header and `use_model: true`. The demo rejects
cross-origin browser requests and material outside the pinned readable set.
The usual operator API rejects remote requests even if a key exists. Local
extraction stays available. Responses distinguish `model`, `extractive` and
`extractive_fallback`. Claims refer to one-based entries in `evidence`.
Empty claims from the model mean insufficient evidence. Each accepted
quotation must match the supplied text uniquely, including punctuation.

## Operator status and release boundary

The V2 HTTP adapter is implemented in `src/ustc_know/api/app.py`. It accepts
only one explicitly configured retrieval backend, one immutable snapshot, the
matching knowledge artifact and a publication receipt whose
`public_serving_approved` flag is explicitly true. The default candidate
builder always writes this flag as false. No real campus dataset has been
approved by this implementation.

The receipt SHA-256 is an integrity binding, not a digital signature. The
operator must protect the approval file and separately authorize its contents.
Changing the flag and recomputing the digest is not a substitute for legal,
privacy or institutional approval. Metadata-only records return an empty body
and retain the `requires_authentication` access note. Restricted originals
are never proxied through campus login. External-model calls are not implemented.
No file bytes, preview or download endpoints are exposed; file grants must be
separately reviewed and are required to remain empty in this API version.

The supported CLI binds only to `127.0.0.1` or `::1`. Do not place it behind
a public/LAN reverse proxy. A public deployment still requires independent
authentication/authorization, rate limiting, audit and privacy-safe logging,
TLS, deployment resource limits, file authorization, and a reviewed release
process. This API is an operator integration gate, not the production public
service.

## Context and consistency

The process is configured with exactly one backend (`sqlite` or `hbase`) and
one snapshot. Every data request must also provide the same `backend` and
64-hex `snapshot_id` query parameters. A mismatch returns 409
(`context_mismatch`); the app never silently changes backend or snapshot.
An unavailable selected backend fails with 503. Responses include the exact
`backend` and `snapshot_id`.

Search uses `offset` / `limit` with `next_offset`. Limit is 1–100; query
length is at most 300 characters. Pagination is stable only against the same
immutable snapshot, backend and query/filter/sort configuration. Clients must
discard the offset when any of those change. The retrieval contract keeps
stable document IDs and deterministic tie-breaking.

## OpenAPI routes

| Endpoint | Purpose |
|---|---|
| `GET /healthz` | Process readiness and configured backend/snapshot |
| `GET /api/v2/sources` | Source coverage |
| `GET /api/v2/search` | Search, filters, relevance/newest sort and paging |
| `GET /api/v2/documents/{document_id}` | Approved document metadata/body |
| `GET /api/v2/documents/{document_id}/attachments` | Stable parent/attachment relation and paging |
| `GET /api/v2/documents/{document_id}/analysis` | Knowledge fields, suggested questions and evidence excerpts |
| `POST /api/v2/documents/{document_id}/questions` | Single-document question and sources |
| `POST /api/v2/selection/questions` | Question over exactly the selected documents, with ordered IDs and evidence |
| `POST /api/v2/selection/summary` | Exact ordered 1–12 distinct document IDs |
| `GET /api/v2/feed` | Deadline, undated deadline or form feed |

Search and feed accept `q`, `source_id`, `department_type`, `format`, `year`,
`attachments_only`, `offset`, `limit`. Feed requires `as_of` and intersects
the complete matching IDs before ordering, deduplication and paging.
Broad filters may require multiple retrieval calls. Search also accepts
`sort`. For each search page a single ordered batch loads display fields
including the source, bounded snippet and first still-upcoming explicit deadline
(otherwise last past explicit deadline). Links to newer candidates are hints
only. A related blank form and the document's own form status are separate.
Metadata-only results never return snippets. No remote model request is made.
Every data endpoint also requires `backend` and `snapshot_id`.

Errors use a uniform envelope with `error.code`, `error.message` and
`request_id`; successful responses carry `X-Request-ID`. Evidence includes
document ID, body SHA-256, paragraph number and exact Unicode code-point
start/end offsets. Selected summary preserves the exact requested ID order,
does not silently clip or re-search, and rejects duplicate IDs.

## Run locally

Install the committed dependency lock and extras:

```sh
uv sync --locked --extra api --extra parsing
```

Build a local candidate and separately complete the authorized approval process
for its exact receipt. The default generated receipt is deliberately not
serveable. Start the API only after an authorized receipt is available:

```sh
uv run ustc-know api-serve --backend sqlite \\
  --snapshot "$APPROVED_PROJECTION" --index "$SQLITE_INDEX" \\
  --knowledge "$KNOWLEDGE" --publication-receipt "$APPROVED_RECEIPT" \\
  --host 127.0.0.1 --port 8000
```

For HBase, replace `--index` with `--endpoint http://127.0.0.1:8080
--table "$HBASE_TABLE"`. The HBase commit row must match the same snapshot.
Use `--verify-deep` to rescan the full snapshot and SQLite index; default
startup checks immutable artifact identities and the publication receipt.

Open `http://127.0.0.1:8000/docs` for the generated OpenAPI UI. Example:

```sh
curl --get 'http://127.0.0.1:8000/api/v2/search' \\
  --data-urlencode 'q=转专业' --data-urlencode 'backend=sqlite' \\
  --data-urlencode "snapshot_id=$SNAPSHOT_ID" --data-urlencode 'limit=10'
```

The API does not serve the original private corpus, file bytes, previews,
downloads, or external model requests. Those are separate authorization and
integration gates.
