# AI Judgment Pipeline v1

Status: Offline judgment foundations, adapter contract, synthetic anchors,
deterministic evidence diagnostics and the opt-in [supervised local worker](LOCAL_JUDGE_RUNTIME.md)
implemented. No production or remote model adapter is enabled.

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
- `src/ustc_know/evaluation/judgment/adapter.py`: runtime-neutral local adapter
  protocol, immutable request projection, proposal validation, and abstention handling.
- `src/ustc_know/evaluation/judgment/judge-proposal-v1.schema.json`: strict
  schema for untrusted adapter responses.
- `src/ustc_know/evaluation/judgment/synthetic-anchor-v1.schema.json`: schema
  for synthetic conformance anchors.
- `tests/fixtures/judgment/synthetic-anchors-v1.jsonl`: 12 synthetic query /
  document anchors covering answer quality, scope, negation, exceptions, time,
  insufficiency, conflicts, and partial parsing.
- `tests/fixtures/judgment/synthetic.events.jsonl`: the 12 reviewed synthetic
  events supplied with the architecture design. No corpus judgments are stored
  in either fixture.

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
caller obtain the exact input view. The gate keeps private read-only indexes
of canonical query and document bytes. It checks and projects the same pair
under the ledger lock. The handle retains the projected bytes and query
fingerprint, without exposing the source records. Each read of `.view` gives
a detached copy. Dispatch, diagnostics and event append recheck the grant ID,
ledger revision fingerprint, approved scope and validity, rebuild the projection
from the gate, and compare its bytes and query fingerprint before use.
The event store rechecks the grant and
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

## Pilot and legacy events

Use [the append-only pilot trace](V2_PILOT_TRACE.md) for supervised proposals.
It binds exact execution receipts and the independent [semantic review](V2_SEMANTIC_REVIEW.md)
to diagnostic decisions. Replays revalidate authorization before reading
private evidence. Export never issues more than AI Single-Judge. The legacy
event store remains separate and is not eligible as pilot export evidence.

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

- `ai_judged` requires at least one model attempt. The legacy v1 record has no
  execution or model artifact receipt. It rejects `independent_model` claims
  in decisions, even when two different names are supplied.
- `human_calibrated` requires a registered human attempt. Human attempts must
  use the `human_reviewer` or `human_adjudicator` role; resolver decisions must
  use `resolver` or `human_adjudicator`; model attempts must use the
  `local_model` role and a local-model grant.
- `gold` requires at least two human attempts, no model parents, and distinct
  underlying person IDs in the trusted reviewer identity registry. A pair of
  aliases for the same person is rejected.
- A new `disputed` v1 decision needs distinct judges and a grade disagreement.
  V1 has no proof of adjudication. Resolvers cannot change the parents' grade
  or supersede a decision across tiers, views, rubrics or permissions.

These checks enforce provenance structure, not the truth of the semantic
judgment, the reviewers' blinding, or their real-world identity. Gold still
requires a separately governed blind-review process and batch-level quality
acceptance.

The event log is append-only through this API, uses an inter-process file lock,
`fsync`, unique event IDs, and idempotent retries. It is not WORM storage and
not a cryptographic signature against the local file owner. SHA-256 values
bind artifacts to bytes; they do not authenticate the person who approved a
grant or wrote an event.

## Local Judge Adapter contract

`adapter.py` defines a synchronous `JudgeAdapter` protocol so the pipeline does not depend on a particular agent runtime, model gateway, or SDK. A host adapter declares an `AdapterIdentity` (`model_id` and prompt SHA-256) and implements `judge(request)`. This identity is host-declared metadata, not cryptographic model attestation.

Call `run_judge(adapter, authorized_view)` only with an `AuthorizedView` created by the permission gate for an exact `local_model` grant. The helper requires the adapter model ID to match the exact granted actor, revalidates the grant and view fingerprint, then holds the shared permission-ledger lock for the complete local inference call so a revocation writer cannot race execution. It supplies an immutable `JudgeRequest`. The adapter receives only the authorized query/document projection and rubric; it does not receive dataset/query/document IDs, split/family/group metadata, retrieval rank, score, or backend identity. Offline human grants and remote-model execution are rejected before the adapter is called.

Adapter responses must satisfy `judge-proposal-v1.schema.json`. Every citation is checked against the exact authorized field using Unicode code-point offsets; body citations must fit inside one verified paragraph. Invalid structure or fabricated offsets fail closed to `unjudged/invalid_output`. Timeouts and exhausted local budgets become explicit `unjudged` outcomes. Other adapter exceptions propagate rather than being silently converted into relevance labels.

The test adapter does not write events or grant trust. The pilot writer uses
the same authorized view, performs its own permission and provenance checks,
and preserves unresolved semantics. Literal matches cannot establish support.

## Synthetic anchor set

`tests/fixtures/judgment/synthetic-anchors-v1.jsonl` contains 12 hand-authored synthetic cases. The set covers the four relevance grades plus explicit abstention for insufficient, conflicting, and partially parsed sources. It is a contract/conformance fixture, not a model-accuracy benchmark, real-corpus sample, Silver dataset, or Gold judgment. Expected evidence quotes are required to occur exactly once in their synthetic source text so tests can validate literal offsets deterministically.

Rubric v1: grade 3 directly answers the central intent with decisive evidence; grade 2 materially answers it but omits an important requested detail; grade 1 is topical/background only; grade 0 has no meaningful intent/scope match. A decisive negative answer, exception, or eligibility exclusion may still be grade 3 when it directly resolves the query. Use `unjudged` rather than grade 0 for insufficient, ambiguous, conflicting, or incomplete source views. Confidence is descriptive only and is not an acceptance threshold.

## Phase 2.3: conservative evidence diagnostics

`verification.verify_evidence(authorized_view, proposal)` revalidates the exact
local grant, view, ledger fingerprint and adapter actor. `run_judge` now
host-binds proposals (including abstentions) to that view and ledger. The
verifier reconstructs the proposal payload, rechecks Unicode citations and
host-derived field hashes/paragraph offsets, and compares the recorded
canonical response fingerprint for returned proposals, including voluntary
abstention. A returned `timeout` or `budget` is an adapter claim and requires
the same fingerprint as any other response. Only when the host catches
`TimeoutError` or `JudgeBudgetExceeded` does it set `host_exception`. This
host-only field must match the unjudged reason and have no response hash.
Replay rejects legacy no-response records without this marker. The findings
`host_timeout` and `host_budget` distinguish caught exceptions from
`adapter_abstained`. They do not prove that a time or resource limit was enforced.

Diagnostics version `evidence-diagnostics-4` binds the precise grant identifier
to every proposal and rejects cross-grant replay, even within a single ledger
revision. It normalizes in-memory evidence
sequences and JSON arrays to the same canonical bytes before hashing and
validation. It compares derived offsets in that encoding, so a Boolean or
floating-point number cannot stand in for an integer paragraph number.
Metadata citations require a null paragraph. The adapter response and replay
object each allow up to 64 KiB of canonical JSON, 128 values and three levels
below the root. These bounds accommodate six 800-character citations. They
apply to the adapter's returned object, not to model execution or transport.

The diagnostic receipt contains the validator version, input-view hash,
permission-ledger hash, proposal hash, four independent check outcomes,
machine-readable finding codes and a disposition. It contains no source text,
query text, model rationale or evidence quotations. The receipt is an
integrity binding, not authentication or an attestation.

| Check | Conservative v1 semantics |
| --- | --- |
| Literal | Pass only for a valid judged proposal with exact authorized citations and matching response fingerprint; fail on invalid structure/citation. |
| Context | Pass only if all non-whitespace body text is cited and parsing is complete. Otherwise unknown; partial sources and uncited qualifiers are flagged. Coverage is not interpretation. |
| Scope | Always unknown at this layer; flag audience, filter, condition, explicit annual-scope mismatch, future publication and multiple explicit deadline risks for review. |
| Support | Always unknown for literal-valid judged proposals. No general semantic entailment or verified relevance grade is inferred. |

An adapter abstention remains `abstained`, not grade 0. An invalid adapter
output retains `unjudged/invalid_output` on the proposal and produces an
`invalid` diagnostic with `invalid_adapter_output`. A damaged proposal that
cannot be canonicalized produces `invalid` with `noncanonical_proposal` and a
null proposal hash. Never use that missing hash as a cache or replay key.
Authorization failures still raise before inspecting the proposal.
The multiple-deadline flag distinguishes calendar dates only. Different
times on one date do not trigger it. A literal-valid judged proposal is always
`needs_semantic_review`, regardless of its confidence. Rules flag potential
omissions of negation, exceptions, time and conditions, but they do not
automatically demote grades or determine policy applicability. A negative answer
can legitimately be highly relevant; an explicitly stale source may be weakly
relevant. Absence of risk flags does not establish correctness.

The context pass is a deliberately narrow *coverage* assertion, not a semantic
context pass for the event schema. Diagnostic `unknown` support must not be
mapped to event `supported`. This module does not write EventStore decisions,
promote trust tiers or invoke another model. The supervised pilot has a
separate process, bounded semantic review, resource limits and private
observation writer. The synchronous adapter remains a trusted test helper.
The [trial results](phase2/README.md) describe the limits of those controls
and the still outstanding real-material and human-review requirements.

Regression tests exercise all 12 existing synthetic anchors and adversarial
variants: clipped negation/exception, conflicting deadlines, partial source,
metadata-only evidence, scope mismatch, future publication, forged offsets,
changed proposal grade, nonfinite confidence, and revoked or mismatched
authorization. The anchor labels are used only in tests and never by the
verifier. This is diagnostic conformance, not a model accuracy benchmark.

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
    # This offline grant does not authorize inference. The separate local
    # pilot uses an exact local_model grant and a pinned worker.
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
- The ordinary contract tests run without real material or model inference.
  The [opt-in experiment](V2_LOCAL_PILOT.md) fits small classifiers from
  synthetic training data, then runs them offline. The [operator entry
  point](OPERATOR_PILOT.md) requires separate authorization. There is no
  remote model integration.
- No AI judgment can become Gold automatically. Without independently
  verified human review, the Gold layer remains empty.

## Validation

`tests/test_judgment_pipeline.py` exercises the gate, ledger, event store,
lineage, exact evidence offsets, concurrent duplicate appends, revocation
between view creation and append, reviewer identity separation, and refusal to
promote model-only attempts to Gold. It also validates all 12 design-provided
synthetic events against the schema and relational rules.
