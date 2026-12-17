# AI Judgment Pipeline v1

Status: Phase 1B foundation implemented; no judge adapter is enabled.

This is an offline evaluation subsystem. It is not imported by the production
retrieval or HTTP request path. Its job is to authorize an exact judgment view,
record proposals and decisions as append-only events, and preserve the evidence
and provenance needed to replay an evaluation. It does not establish human
relevance truth by itself.

## Current artifacts

- `src/ustc_know/evaluation/judgment/judgment-event-v1.schema.json`: the
  reviewed JSON Schema 2020-12 event contract.
- `src/ustc_know/evaluation/judgment/evaluation-permissions-v1.schema.json`:
  the v1 exact-scope permission ledger contract.
- `src/ustc_know/evaluation/judgment/permissions.py`: protected ledger loading,
  monotonic ledger updates, default-deny authorization, and authorized view
  construction.
- `src/ustc_know/evaluation/judgment/events.py`: append-only event storage,
  relational lineage checks, and exact evidence verification.
- `tests/fixtures/judgment/synthetic.events.jsonl`: the 12 reviewed synthetic
  events supplied with the architecture design. No corpus judgments are stored
  in this fixture.

The JSON Schema validator is provided by `jsonschema` in the `eval` extra.

## Permission model

Use `EvaluationPermissionGate.from_verified_files(...)` as the entry point. It
verifies the snapshot, loads the fingerprinted dataset through the selected
`silver_v14_legacy` or `diagnostic_v1` loader, and checks the snapshot bytes
again before building its document lookup. The lower-level constructor is not
a supported application entry point.

A grant is exact-scoped to:

- dataset ID and a canonical SHA-256 over the verified snapshot manifest plus
  the fingerprinted dataset metadata;
- source snapshot and evaluation snapshot IDs (v1 requires them to be the same
  verified snapshot);
- query ID and SHA-256 of the complete query record, including filters and
  `as_of`;
- one document ID and an explicit allowlist of fields;
- purpose, actor ID, actor role, and execution location;
- `not_before`, `expires_at`, and the ledger revision that issued the grant.

Use `evaluation_manifest_sha256(snapshot_manifest, dataset_metadata)` and
`query_fingerprint(query_record)` when preparing an approval record; these
helpers define the exact canonical hashes the gate will check. The ledger is
default-deny. A missing ledger means no grants. The ledger and its
parent directory must be owner-controlled (`0600` file, `0700` directory).
Each ledger revision is preserved as a private content-addressed history
snapshot so an event's `permission_sha256` remains resolvable after later
revocations. Grants are immutable and append-only: changing a grant requires
revoking it and issuing a new grant ID. Revocations are also append-only. Use
`write_permission_ledger(path, payload)` to atomically advance the revision;
it serializes with active authorization and event appends. Do not edit the file
in place while the pipeline is running.

Restricted-source documents are quarantined even if a matching grant exists.
Unreadable/metadata-only documents do not create an attempt or a judgment view.
A request for `remote_model` is always denied in v1; permission grants can only
approve `offline` or `local_model`. There is no external API dispatch code in
this package.

An allowed check returns a short-lived `AuthorizedView`. Only then can the
caller obtain the exact input view. The event store rechecks the grant and
holds the shared permission-ledger lock through the append; a revocation writer
uses the exclusive side of that lock. This closes the permission check/use race
for updates made through the provided ledger writer.

## Judgment view

The view contains only the approved document fields, the original query text,
its filters, and its `as_of` date. It deliberately excludes internal document
and query IDs, split, family, group ID, retrieval rank, score, and backend.

Body text is retained in full up to 200,000 Unicode code points, accompanied by
paragraph numbers and original code-point offsets. The canonical serialized
view is capped at 256 KiB and identified by SHA-256. The event store retains the
private view under a content-addressed filename so evidence can be checked
again during replay. Views are owner-only (`0600`) beneath an owner-only
(`0700`) directory.

## Event and lineage rules

`EventStore` accepts three record types:

- `gate`: a minimal permission-denial event; no input view or evidence is
  attached.
- `attempt`: one actual human or model proposal. It has no parent events and
  does not carry a trust tier.
- `decision`: a resolver outcome derived from completed attempts. It never
  overwrites its parents; corrections append a new decision and use
  `supersedes` to identify the earlier decision.

Every parent must already exist and share the exact dataset, manifest,
snapshot, query, document, input-view, permission-ledger, and rubric context.
Evidence quotes are checked against the stored input view with exact Unicode
start/end offsets; body citations must also pass the existing paragraph-aware
`knowledge.evidence.check_evidence` validator.

Tier rules enforced by the event store:

- `ai_judged` requires at least one model attempt. If the evidence support method
  is `independent_model`, two distinct model IDs must be represented. Distinct
  IDs do not prove independent training data or model families.
- `human_calibrated` requires a registered human attempt. Human attempts must
  use the `human_reviewer` or `human_adjudicator` role; resolver decisions must
  use `resolver` or `human_adjudicator`; model attempts must use the
  `local_model` role and a local-model grant.
- `gold` requires at least two human attempts, no model parents, and distinct
  underlying person IDs in the trusted reviewer identity registry. A pair of
  aliases for the same person is rejected.
- `disputed` requires at least two completed attempts and recorded disagreement.

These checks enforce provenance structure, not the truth of the semantic
judgment, the reviewers' blinding, or their real-world identity. Gold still
requires a separately governed blind-review process and batch-level quality
acceptance.

The event log is append-only through this API, uses an inter-process file lock,
`fsync`, unique event IDs, and idempotent retries. It is not WORM storage and
not a cryptographic signature against the local file owner. SHA-256 values
bind artifacts to bytes; they do not authenticate the person who approved a
grant or wrote an event.

## Example orchestration

```python
from ustc_know.evaluation.judgment.permissions import EvaluationPermissionGate
from ustc_know.evaluation.judgment.events import EventStore

# `snapshot_path`, queries, qrels and metadata must be frozen local artifacts.
gate = EvaluationPermissionGate.from_verified_files(
    snapshot_path=snapshot_path,
    queries_path=queries_path,
    qrels_path=qrels_path,
    metadata_path=metadata_path,
    ledger_path=private_permissions_path,
    protocol="diagnostic_v1",
)
store = EventStore(private_event_store_path, identity_registry=trusted_reviewer_registry)

decision = gate.authorize_pair(
    query_id=query_id,
    document_id=document_id,
    actor_id=trusted_actor_id,
    actor_role=trusted_actor_role,
    execution_location="offline",  # or explicitly granted local_model
    fields=("body", "title", "source_name", "published_date"),
)
if not decision.allowed:
    if decision.event is not None:
        store.append(decision.event, gate_decision=decision)
    # No judgment view, attempt, or model dispatch is created.
else:
    authorized_view = gate.build_view(decision)
    # A future local adapter may consume authorized_view.view here.
    # No adapter is enabled in this phase.
```

A completed attempt/decision event must be appended with the same
`authorized_view`. Event construction must use its `input_view_sha256` and
`permission_sha256`, and evidence offsets must cite exact fields in that view.

## Trust boundaries and non-goals

- `actor_id` and `actor_role` are claims supplied by the trusted host. This
  module does not authenticate users or service identities.
- The permission ledger is a protected local operator input, not a signed
  approval token. The reviewer identity registry is also trusted input.
- A privileged local owner can rewrite files; the current store is not a remote
  audit vault, WORM medium, or signed event ledger.
- The current gate supports one verified snapshot for both source and
  evaluation data. Cross-snapshot/public-projection authorization needs a
  separately reviewed extension.
- No production corpus, real judgment data, model weights, API key, or model
  request is used by these tests. No model adapter or remote API integration is
  implemented.
- No AI judgment can become Gold automatically. Without independently
  verified human review, the Gold layer remains empty.

## Validation

`tests/test_judgment_pipeline.py` exercises the gate, ledger, event store,
lineage, exact evidence offsets, concurrent duplicate appends, revocation
between view creation and append, reviewer identity separation, and refusal to
promote model-only attempts to Gold. It also validates all 12 design-provided
synthetic events against the schema and relational rules.
