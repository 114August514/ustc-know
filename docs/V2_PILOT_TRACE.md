# Local pilot trace and offline rescoring

The pilot records a structured proposal, its actual evidence diagnostics,
a replayable semantic assessment and a derived decision. It runs entirely
offline. The examples and tests use synthetic inputs. Real material needs a
separate authorization, privacy and retention decision. No pilot result
establishes human relevance, model independence or readiness for release.

## What must be trusted

The local operator supplies a verified snapshot, the original fingerprinted
query and relevance judgment files (qrels), an owner-controlled permission
ledger, and a frozen batch of execution receipts. The operator also supplies
an independently held digest of the original ranking sidecar and the
expected clean code revision, query plan and analyzer versions. A hash
computed from the same potentially edited file at verification time is
insufficient.

The batch identity uses SHA-256 over the project's canonical JSON encoding,
including its trailing newline. The host pins each exact execution receipt
separately. It contains `run_id`, `model_id`, `model_sha256`, `prompt_sha256`,
`runner_sha256`, `config_sha256`, `grant_id`, `input_view_sha256`,
`permission_sha256`, `proposal_sha256`, `authorized_at`, `started_at` and
`finished_at`. The host timestamps are ordered from ledger issuance through
authorization, task start, completion and observation. Reacquiring an identical
projection later cannot replace the original grant check in the execution receipt.
The proposal digest covers the
canonical bound proposal, including derived offsets. It differs from the
digest of the decoded adapter response. The model cannot select its receipt,
batch or output tier.

Each `PilotRun` identifies one host execution for one pair. Each batch fixes
the exact order and set of executions. A second run for a pair must name the
primary run through `review_of`. It needs a separate actor, grant, run ID
and model artifact digest, and the same query, document and approved fields.
At most one review may consume a primary. Distinct artifacts can still have
correlated errors. A repeated run cannot vote or substitute a new grade.

## Record and replay

Construct the gate with `EvaluationPermissionGate.from_verified_files`
and use its authorized view for the model and the writer. The host retains
the following inputs privately. This example illustrates a one-pair batch
after an authorized execution. For a multi-pair batch, supply the complete
tuple of runs before appending in that order.

```python
from ustc_know.evaluation.judgment.provenance import PilotBatch, PilotRun, PilotStore

run = PilotRun(
    run_id=execution_id,
    model_id=approved_model_id,
    model_sha256=approved_model_digest,
    prompt_sha256=approved_prompt_digest,
    runner_sha256=approved_runner_digest,
    config_sha256=approved_config_digest,
    receipt_sha256=host_pinned_receipt_digest,
)
batch = PilotBatch(batch_id, approved_manifest_digest, approved_permission_digest, (run,))
store = PilotStore(private_trace_dir, gate=gate, batch=batch)
head = store.append(view, proposal, diagnostics, receipt=host_receipt, semantic=semantic)
```

Retain `head` independently after recording. A retry of an identical
observation returns the current head. The writer rejects a reused ID with
different content, a modified proposal or a mismatching diagnostic or
semantic receipt. Omitting the optional `semantic` argument still runs
the deterministic semantic review. The active permission lock covers
the write. Expiry during proposal storage blocks the event append.

```python
records = store.replay(expected_chain_sha256=approved_head)
export_sha = store.export(private_export_dir, expected_chain_sha256=approved_head)
```

Each private `trace.jsonl` entry links to the previous entry hash, starting
at the batch digest. It contains three linked parts.

1. `proposal_observed` records the exact host receipt, request scope, query
   digest, rubric, authorization time and observation time. Quotes and
   rationale live in a separate private content-addressed proposal file.
2. `verification` binds the observation to recomputed diagnostics, semantic
   evidence positions and any independent review. A review also links to the
   complete primary event digest.
3. `decision` binds the verification receipt to the pair, grade or missing
   state, reason, status source and any admissible tier.

Replay verifies the historical grant and today's permission before reading
the proposal. It rebuilds the projection from the verified snapshot,
rechecks quotes and host bindings, recomputes the diagnostic and semantic
receipts and compares the entire canonical event. It performs no inference.
The returned records omit source text and rationale. An expired grant,
revocation or changed ledger revision blocks replay and export. A new
permission revision requires a new batch. A failed disk sync may leave a
complete event, so keep its proposal and retry idempotently. A partial log
record fails closed.

The historical v1 EventStore remains a separate structural record. It
cannot prove independent model execution or arbitrate a changed grade.
Its events and its human labels are ineligible as pilot export evidence.
Before this pilot the v1 writer allowed a model label to stand in for an
execution identity, and recorded some decisions with changed parent grades
or differing scopes. The strict writer and its normal read path reject such
records. To inspect a previously reviewed private log under its historical
structural checks, use `store.read_v1_archive(expected_log_sha256=pin)` with
the externally retained original log digest. This returns a
`legacy_unverified` envelope, still checks view bytes, citations, parent
links and original role rules, and cannot append or rescore. Keep that log
intact. Resolve data-access authorization separately before archival inspection.
The operator-only batch pins an extra `require_support` flag and omits
semantically unconfirmed grades. Synthetic diagnostic batches retain
their original identity without this flag.

## Export policy

A complete trace exports three owner-only files. The manifest digest is
returned to the operator for independent retention. Changed artifacts require
a new directory.

| File | Meaning |
| --- | --- |
| `qrels.txt` | Canonical, sorted judged pairs only, including explicit grade 0. |
| `pairs.jsonl` | Every admitted pair with its final state, reason, status source, and event link when an execution occurred. |
| `manifest.json` | Dataset, protocol, snapshot, original and new qrels digests, permission, rubric, batch, log head, pair counts and file digests. |

Only the exploratory `ai_single_judge` view can receive a grade. Each
proposal is screened separately, including the reviewer’s own citations.
The trace preserves the original proposal and the actual diagnostic and
semantic findings even when the final pair has no grade.

- A missing or unresolved title, a partial source, a title-only citation,
  a missing publication date for
  an as-of query, an instruction embedded in the source, a missing premise
  or an uncited decisive clause blocks a judged row. Splitting a premise
  across fragments is insufficient even if the fragments cover every
  character. A second model cannot repair a blocked first proposal, and
  a blocked review cannot ratify a first proposal.
- If the title alone identifies the project in an eligibility rule, each
  actor must cite it in full alongside the body. Neither the title nor the
  applicable part of the body alone can justify an exported grade. Even
  grade zero for a publication-year mismatch retains these obligations.
- Ordinary unknown support remains visible as `unknown`. A proposal may
  retain its exploratory grade only if the sole finding is
  `outside_policy_grammar` or `rationale_unknown`, with full body coverage
  and a supporting body citation. An unparsed promise to publish the
  missing information later also blocks scoring. A recognized partial
  answer can still earn grade 2 for details it actually provides.
- Contradictions, semantic disputes and disagreements between otherwise
  eligible grades remain disputed. Two agreeing models never confer AI
  Verified, Human-Calibrated or Gold.

A technical failure, adapter abstention or invalid output has no grade.
`status_source` distinguishes caught host exceptions from model claims.
Optional `PilotBatch.denied_requests` contains exact local-model
`GateRequest` objects for denied pairs. The gate must reproduce the denial
at export and scoring time. These rows are restricted, have no proposal and
never enter qrels. Unreadable sources without a denial do not generate an
attempt. Missing qrels never silently inherit Silver grades.

## Re-score a saved ranking

Load `original_dataset` through `load_dataset` or
`load_diagnostic_dataset` using the original files. Keep the original
execution manifest, rankings and qrels unchanged. Use independently pinned
values for the following call.

```python
from ustc_know.evaluation.saved import score_pilot_run

report = score_pilot_run(
    original_dataset,
    store=store,
    export_dir=private_export_dir,
    expected_export_sha256=approved_export_digest,
    run_path=original_ranking,
    run_manifest_path=original_sidecar,
    expected_run_manifest_sha256=approved_execution_digest,
    expected_code_revision=approved_revision,
    expected_query_plan_version=approved_plan,
    expected_analyzer_version=approved_analyzer,
    report_path=private_report_path,
)
```

The scorer first verifies the saved ranking against the original dataset,
execution receipt, returned counts and no-answer totals. The frozen
revision must be a full lowercase hexadecimal commit ID from a clean
checkout. Historical executions with unknown revision or dirty state are
ineligible for this path. The scorer replays the entire export under
permission and computes [the diagnostic metrics](V2_IR_EVALUATION.md)
from the verified new qrels. It never opens SQLite or HBase.

The report's `rescore_receipt` binds the ranking, original execution
manifest, original protocol and qrels, export manifest and metrics. Repeating
the same call verifies the existing report byte for byte. A different result
cannot overwrite it. Keep the private parent directory at mode 0700 and
files at 0600. Local hashes and advisory locks do not authenticate the
operator or protect against a privileged owner who can rewrite the trusted
pins.

## Synthetic checks

The full integration and historical-event negative controls are in
`tests/test_pilot_trust.py` and `tests/test_pilot_trust_events.py`.
The ranking fixture creates one local synthetic SQLite execution and uses
a fixed synthetic code identity. The tests exercise pure offline rescoring,
metadata relabeling, edited evidence, receipt substitution, missing parents,
revocation, expiry, disk sync failure, concurrent retries, disagreement and
all-abstention exports. No model weights or real corpus are needed.
