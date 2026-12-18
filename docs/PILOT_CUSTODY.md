# Offline pilot custody

Use one trusted Linux account and one persistent, independently administered
state directory for every formal evaluation. The default is
`$XDG_STATE_HOME/ustc-know/custody`, falling back to
`~/.local/state/ustc-know/custody`. Keep the state home fixed across jobs
and separate from experiment roots. The optional `custody_dir` argument is
for trusted host configuration and isolated tests. A candidate or experiment
must never select it.

## Before opening

1. The custodian independently obtains the expected seal digest and checks
   the run plan, preflight, code and model artifacts. The experiment root
   contains `seal/manifest.json`. Call `benchmark_custody.describe(root,
   seal_sha256)` to read four values without generating any materials.
2. Record those values in an independently retained registration, including
   an external reference and timestamp. Keep the credential and its digest
   outside the experiment. A public issue-comment identifier can serve as
   the reference. The custody module never contacts that service.
3. The trusted command host verifies the credential file against its
   independently supplied digest before parsing and passing the dictionary
   to the module. Never construct the credential from the current run during
   opening or replay.

The credential contains exactly six string fields.

| Field | Meaning |
| --- | --- |
| `seal_sha256` | SHA-256 of the exact canonical manifest bytes |
| `plan_sha256` | SHA-256 of `corpus.snapshot.encoded(manifest["plan"])` |
| `holdout_sha256` | SHA-256 of the canonical object containing benchmark `version` and the holdout's `anchor_sha256` and `assignment_sha256` |
| `frozen_at` | Exact timestamp from the original seal |
| `registered_at` | Offset-aware registration timestamp from freeze through the current trusted host time |
| `registration_id` | Stable external reference, e.g. `issue-101#issuecomment-202` |

## Separate operations

Import `ustc_know.evaluation.judgment.benchmark_custody`. Every operation
below takes `(root, seal_sha256, credential)`.

- **Register** using `register`. It creates the private state directory when
  needed, binds one external ID to one exact registration and returns the
  registration file digest. Registration is exclusive. Further checks never
  update the pin.
- **Open once** using `open_registered`. It verifies the pin, then creates
  and synchronizes an exclusive claim keyed by the holdout fingerprint
  **before** calling the local benchmark opener. It rechecks the original
  seal, claim and local consumption marker before recording release and
  returning the cases to the trusted runner. Run all registered candidates
  under this single opening.
- **Replay** using `verify_replay`. It reads the same credential, seal,
  external-ID mapping, registration, claim, local consumption marker and
  release record. It verifies their digest chain and chronology. The returned
  hashes include `registration_sha256` and `consumption_sha256` for the
  global records, and `marker_sha256` for the run-local marker. Compare
  these with the archived run receipt. Replay never creates state, invokes
  an opener, regenerates cases or dispatches a model.

Changing the plan, freeze time, external ID or directory name cannot mint
a second claim for the same batch. A copied run can carry its original
receipts for verification. Removing a run leaves the global claim intact.
After interruption, a partial claim or missing release receipt is terminal.
Preserve the records for an audit and use genuinely new material next time.

## Trust boundary

The directory and records are owner-private (0700 and 0600). Registration
and claiming use directory locks, exclusive file creation and filesystem
synchronization. Use a local filesystem that implements those operations.
Back up the state alongside independently pinned receipt digests.

The account, state location, clock and host software are trusted. A privileged
owner can rewrite files, change the state home or call a lower-level API.
These local hashes cannot authenticate an approver or prove nonrepudiation.
The module cannot verify an external statement offline. No model, worker or
candidate process should have access to custody files or credential inputs.
