# Phase 05: publication candidates and access boundary (ADR-013)

This is a local-only publication preparation contract, not a release, public
HTTP service, data authorization, or campus login proxy. All historical
snapshots remain private. Source IDs and public website reachability do not
constitute approval. No real document has been approved by this implementation.

## Explicit approval input

An authorized operator independently reviews redistribution permission, personal
information, and the exact fields to expose. Keep the approval file private.
Its scope is exactly one previously verified immutable snapshot. Missing entries
are denied, duplicate/unknown entries and malformed or wrong-context policies fail.
Example (synthetic IDs; replace only after actual review):

```json
{
  "version": "publication-1",
  "snapshot_id": "VERIFIED_SNAPSHOT_ID",
  "approvals": [
    {
      "document_id": "0123456789abcdef",
      "scope": "metadata",
      "requires_authentication": true,
      "allow_external_model": false
    }
  ]
}
```

- `metadata`: document identity, canonical URL, source/department, format,
  reviewed title, publication and collection date. No original body, section,
  original access/parse notes, local file size or parent URL. Label authentication
  required or metadata only. Approval means all retained fields were reviewed,
  including the URL and title; the tool cannot verify legal permission itself.
- `body`: also permit the reviewed body and parse status; retain parent URL only
  when the parent is explicitly approved in this candidate. No original local
  file grants; no authenticated originals as public body.
- Restricted legacy source records currently allow only reviewed metadata
  with official authentication required. New evidence of genuinely public
  content would require explicit provenance/classification work, not bypass.
- `allow_external_model`: separate opt-in for reviewed body only. It is recorded
  in a private receipt, not an active model gateway or API grant. Metadata-only
  entries do not authorize model calls. A future provider must enforce the
  exact receipt and user-input privacy checks before sending anything externally.
- No file bytes or file inventory are copied. File grants are empty, pending
  separate review of exact attachment bytes and file-service authorization.

## Build

```sh
python -m ustc_know.cli publication-candidate-build \\
  --snapshot "$SOURCE_SNAPSHOT" --approvals "$REVIEWED_POLICY" \\
  --root data/publication-candidates
```

The result contains a separate snapshot path and an immutable private approval
receipt. The candidate remains `local_only_pending_privacy_review`; the receipt
explicitly says `public_serving_approved=false`. The source is unchanged. The
receipt binds the parent, candidate, corpus digest and canonical policy digest;
different policy decisions with identical projected text can share a candidate
but have distinct receipts. No active release pointer moves. Do not serve the
private source or receipt through public APIs.

The intended public deployment must index this projection rather than search
a private index and redact hits after ranking: unauthorized terms must not
affect result counts, ranking, facets, snippets, feeds, or model evidence.
Both SQLite and HBase must build from the same projected corpus. The separate
API/release work must check a reviewed release receipt, file grants, matching
snapshot and backend, and model/API policy; this PR implements no public server
and no real HBase projection run. The private local CLI remains authorized
operator tooling, not a public service.

## Regression evidence

Synthetic tests verify approved metadata remains searchable while restricted
body terms and unreviewed titles/terms are absent, totals include only the
projected corpus, no private deadline or question evidence appears, file grants
are empty, source bytes stay unchanged, policy order is deterministic and
policy changes produce distinct receipts. Wrong snapshot, duplicate/unknown
IDs, empty policy, malformed booleans and unsafe scopes fail closed.
