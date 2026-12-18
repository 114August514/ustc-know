# Operator procedure for one approved development pair

This command is closed by default. This document grants no permission.
A synthetic experiment, a public source, a successful test, an aggregate
score or a dataset label cannot authorize the use of real material.

The trusted operator must already have all of the following.

1. A frozen local CPU classifier experiment, complete fault-injection
   preflight for this host, and independently retained plan, consumed
   seal, consumption receipt, holdout report and successful full replay
   fingerprints. Have the synthetic custodian verify the archived report
   against every scheduled observation and preserve the pins independently.
2. An explicit decision covering this model's applicability to this
   particular question and document, including privacy review, the
   bounded private in-memory staging, inference, trace, local export and
   retention deadline. Never reuse approval for synthetic inputs.
3. A separately issued, current permission grant for the exact pair,
   projected fields, purpose and local model actor. The permission ledger,
   protected revision history and sibling lock must already exist.
4. The separate operator approval file described below and its SHA-256
   digest obtained through a trusted channel outside the experiment.
   The person providing the approval must be authorized to do so. Local
   hashes bind bytes and cannot authenticate that person. Never obtain an
   expected approval digest from an untrusted file supplied with a request.

Stop if any prerequisite is missing. This procedure has no approval
generator, remote option, force flag, training step or unsandboxed fallback.

## Prepare the reviewed inputs

The data custodian supplies a **dedicated one-document smoke snapshot**
and a single development query. Never point this entry at an existing
full corpus or let it sample records to create its own inputs. Use
owner-only directories (0700) and private regular files (0600) outside
the source checkout. Use absolute canonical paths without symlinks.
Use canonical UTF-8 JSON and Unix line endings. The operator checks the
exact bytes of the single query and document, without newline translation.

| Relative to the approved inputs directory | Required contents |
| --- | --- |
| `<snapshot_id>/manifest.json` | Verified V2 smoke manifest for one complete, unrestricted document. |
| `<snapshot_id>/documents.jsonl` | Exactly one fingerprinted document row, at most 256 KiB. |
| `queries.jsonl` | Exactly one fingerprinted `dev` retrieval query, at most 8 KiB. |
| `qrels.txt` | Empty. There is no input relevance label for this operation. |
| `metadata.json` | Fingerprinted `diagnostic_v1` dataset with one query and zero qrels. |

Use the original input byte fingerprints, the full query fingerprint and
the evaluation manifest digest from the [permission contract](AI_JUDGMENT_PIPELINE.md).
The command checks the one-document manifest before reading query text,
then checks the single query before reading document content. It reads at
most the first row of either file and rejects trailing rows. The trusted
host checks the grant after opening the file, before each bounded read and
again after reading. The snapshot and dataset validators consume exactly
those bytes in memory, without reopening a copy. A read already issued
cannot be retracted. Expiry during a read blocks further use. The custodian
is responsible for cleanup after interruption and at the retention deadline.
The system checks path roles before opening the approval. The operator must
keep actual documents out of the approval and synthetic receipt directories.
An approval digest alone cannot identify misfiled content before a read.

## Independent approval contract

The approving operator supplies one UTF-8 JSON object. Duplicate or
additional fields are rejected. The following table lists every field.
The identifiers use the permission ledger's identifier syntax. Times are
UTC strings ending in `Z`. All SHA-256 values are 64 lowercase hexadecimal
characters.

| Field | Binding |
| --- | --- |
| `version` | `operator-pilot-1` |
| `purpose` | `one_local_dev_pair_with_private_staging_trace_and_export` |
| `approval_id` | Unique, single-use operation identifier. |
| `approved_by` | External approver reference, distinct from the model actor. |
| `privacy_review_id`, `applicability_review_id` | References to the actual external review decisions. |
| `not_before`, `expires_at`, `retain_until` | Operation start and exclusive end, then the externally enforced retention deadline. |
| `paths` | Object with exactly `experiment`, `inputs`, `ledger` and `output`, matching the four absolute paths given to the command. |
| `grant` | Exact JSON object for the approved ledger grant, including its ID, revision and complete scope. The actor role and location are `local_model`, the purpose is `relevance_judgment`. Allow `body` and `title`, optionally `published_date` and `source_name`. A query with an as-of date needs a usable authorized publication date to yield a grade. |
| `permission_sha256` | Fingerprint of the current, independently issued permission ledger. |
| `operator_sha256` | Reviewed bytes of `operator_pilot.py`. |
| `plan_sha256`, `seal_sha256` | Exact bytes of `plan.json` and `seal/manifest.json` under the experiment directory. |
| `consumption_sha256`, `report_sha256` | Exact bytes of `seal/consumed.json` and `holdout/report.json`. |
| `replay_sha256` | Exact bytes of `holdout/replay.json`, independently retained after successful offline replay of the original scored observations. |
| `model_id` | One registered classifier, equal to the exact grant actor. |
| `model_sha256`, `prompt_sha256`, `runner_sha256`, `config_sha256` | Independently approved classifier artifact, instruction, worker program and runtime configuration from that same plan. |

The approval must follow seal consumption. Its operation window must end
within the frozen plan's validity. The ledger grant must expire no later
than the approval and leave time for execution and cleanup. The approval
file must be separate from the experiment, input files and ledger. The
output directory must be new, in a private parent, and outside the source
checkout. The command reserves it exclusively before material processing.
A failure after reservation consumes that destination. Do not delete or
rename it to retry an approval. A second exclusive claim is bound to the
approval identifier under the trusted state home's
`ustc-know/operator-claims` directory. It persists even if the output is
relocated. Do not restore or change that state directory between operations.

## Admission and execution

Run from the reviewed checkout, using its existing evaluation environment.
Each variable below denotes an independently supplied operator input.

```sh
uv run --offline --no-sync python -m ustc_know.evaluation.judgment.operator_pilot \
  --approval "$APPROVAL" --approval-sha256 "$APPROVAL_SHA256" \
  --experiment "$EXPERIMENT" --inputs "$INPUTS" \
  --ledger "$LEDGER" --output "$OUTPUT"
```

Before opening material or weights, the command checks the clean code
revision, fixed schedule, five distinct classifier configurations,
synthetic plan, consumed seal and independently pinned replay. The replay
receipt must bind the exact plan, seal, original report, observation
digest and custody evidence. The local `consumption_sha256` identifies
the marker file. The report's `custody.consumption_sha256` identifies
the custodian's separate global release record. The operator command
does not register a batch, open a seal or write to the custodian's vault.

The primary comparison uses `logit-pair` and `logit-fields` with matched
fields. The secondary comparison uses `logit-conditions` and
`logit-pair`. Both the baseline and
corroborated screens of the approved model must pass the current frozen
`benchmark_metrics.SCREEN` thresholds. The checks cover the confusion
matrix, four-grade macro F1, all required abstentions, issue-specific
critical review counts and full dispatch denominators. Missing or
technical outcomes stop admission. The program checks the host profile,
implementation, resource measurements and preflight receipts. It never
issues a grant or derives permission from the synthetic plan.

Only the registered classifier is loaded. The [existing local worker
and private trace](V2_PILOT_TRACE.md) process one projection under current
permission. The worker receives no labels, ranking, identifiers or
approval records. There is no retry, second model, automatic expansion
or production integration. The maximum export tier is AI Single-Judge.
The operator batch additionally requires a positive semantic check before
including a grade. Ordinary unknowns remain private observations without
a qrel even when the full body is quoted. This operator rule is stricter
than the synthetic diagnostic comparison.

The command prints only the receipt fingerprint on success. Retain that
pin independently. The private output includes `trace/`, `export/` and
`receipt.json`. The receipt binds the one-shot schedule and measured
execution files as well as the batch, replay and export. A failed attempt
can leave only a reserved schedule without any valid judgment.
Review the pair status before interpreting an exported
grade. A successful execution may still end unjudged or disputed. A
failure returns status 2 and a redacted message. Treat an incomplete
output as unapproved for use, retain it privately according to the
review decision, and resolve the cause with the custodian.

The hermetic tests in `tests/test_operator_pilot.py` use open synthetic
development examples, an inert byte fixture, a mock host profile and
simulated supervision. They cannot issue an operational approval or
demonstrate that a real model or host passed admission.
