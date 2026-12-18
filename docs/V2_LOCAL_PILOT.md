# ADR-017 local model experiment

**This batch was consumed on 2026-12-18.** See the [results](phase2/README.md)
and [pinned replay](phase2/replay.md). Use the replay operation only for the
completed batch, within its valid authorization window. The fit-to-test
sequence below documents the original protocol. A new selection experiment
requires a fresh, independently reviewed bank.

This is a **synthetic-only** CPU classification experiment. It measures the
limits of fitted local predictors with a small claim vocabulary and an
independent policy reader. It does not exercise a pretrained conversational
model, human labels, a production service or an unrestricted question-answering
system. No new model downloads are needed. Neither the R&D host nor a model
can grant access to a real corpus through this command.

## Questions and controls

1. Do observable relationships between the question, scope, body and metadata
   improve four-grade macro F1 relative to a lexical learner on the same data?
   Compare `logit-pair` with `logit-fields` on precisely matched inputs.
   Regard a gain as supported for this synthetic distribution only if the
   lower bound of the paired 95% interval exceeds zero. Keep the simpler
   alternative if the gain is inconclusive. Also measure multinomial naive
   Bayes (`multinomial-nb`) as a distinct, inexpensive count-based reference.
   `logit-lexical` is a lower-information control. It deliberately omits
   filter metadata and folds digits, so it cannot isolate interactions.
   A secondary development-driven ablation adds scoped approval and denial
   cues (`logit-conditions`) and assesses grade-plus-claim agreement relative
   to the same classifier without these cues. This contrast is descriptive.
2. Does independent checking distinguish false interpretations from correct
   claims with the same literal quotations? Score the restricted reader alone
   and with a second opinion obtained before presentation of the claims. A
   lower false-accept count with very few positive confirmations is not evidence
   of a useful verifier. Keep the registered minimum correct-claim acceptance.
   Report both metrics, technical failures and unknowns separately.

The primary tables are the per-variant overall results, paired difference,
scenario slices, claim tests and failure counts. The public 12-anchor controls,
role/location accuracy, perturbation and resource records explain limitations.
The protocol excludes tuning on sealed outcomes. A failed test may justify a
new experiment with new families, never changing this batch's threshold.
The preflight and execution operator must use the same stable host account.
Fitting records the full clean Git revision and a seven-day synthetic window.
Freeze, registration and opening check that this window covers the maximum
serial execution and cleanup budget with another 15 minutes for scoring.
Use that exact checkout for the authorized replay. Do not alter the clock
or renew expired synthetic credentials to force a replay.

## Fitted models

Only the 480 open training pairs supply supervised targets. Features include
unit-normalized character 1–3 grams from the query and document. The paired
comparison uses field-specific character features retaining digits, filters,
query time, completeness, publication, title and source in both arms. The
paired variant adds question/body overlap, title and source correspondence, audience,
approval, polarity, date and correction cues. The classifier receives no
synthetic family, template ID, reference label or execution metadata.
The lexical ablation holds the fitting method and training set fixed and
removes the pairwise feature block from the grade and rationale models.

- The four softmax variants minimize the summed negative log likelihood with
  a 0.1 squared-weight penalty, unpenalized intercept, zero initialization,
  SciPy L-BFGS-B, tolerance 1e-10 and at most 500 iterations. A non-converged
  optimizer stops the run. The count baseline uses additive smoothing 0.05.
  Tokens observed in fewer than three examples are removed per head.
- There are separate grade/abstention and claim-template heads, and one shared
  supervised passage selector. The latter predicts an evidence role or skip
  for each eligible physical paragraph. Up to six selected passages retain
  their exact Unicode offsets. With no selected passage, the adapter abstains.
  Templates with a date slot extract the last selected timestamp or abstain.
  This heuristic can fail on version changes. Confidence is descriptive.
- The models share training material, passage selection and an output vocabulary.
  Different artifact digests or classifiers do not imply independent model
  families. Claim-template exact match penalizes valid paraphrases. The reader
  independently checks decisive statements, scope, counterevidence and grade.
  It does not grant a higher trust tier.
- Fitting uses the already locked evaluation libraries. Inference uses a fresh
  isolated standard-library Python process for every pair. The artifact is
  compressed JSON, not executable serialization. The supervisor requires an
  external plan digest. A 1 MiB practical file ceiling applies to this sandbox
  profile, and decompression is limited to 4 MiB. A raw model above the file
  ceiling failed at setup in development, before delivery of the query.
  Compression preserved the original decimal coefficients byte for byte.

Method references include the [SciPy optimizer](https://docs.scipy.org/doc/scipy/reference/optimize.minimize-lbfgsb.html),
[naive Bayes](https://scikit-learn.org/stable/modules/naive_bayes.html),
[grouped evaluation](https://scikit-learn.org/stable/modules/cross_validation.html)
and [classification metrics](https://scikit-learn.org/stable/modules/model_evaluation.html).
No scikit-learn runtime is required.

## Sequence and limits

Read the [worker requirements](LOCAL_JUDGE_RUNTIME.md),
[benchmark protocol](V2_PILOT_BENCHMARK.md) and [trace format](V2_PILOT_TRACE.md).
Run from the root of a clean, reviewed checkout. Use an external owner-only
work directory, with no symlink aliases. A new run requires a new directory.
The examples use shell variables for separately retained trusted receipts.
No command automatically treats an adjacent file as its own approval.

```sh
umask 077
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
uv sync --locked --extra eval --extra parsing --extra api
uv run --offline --no-sync python tests/pilot_faults.py --repeats 20 > "$PREFLIGHT"
sha256sum "$PREFLIGHT"
```

Review the actual preflight, permissions, budgets, logs and runtime code before
loading the model. A passed JSON record alone cannot authenticate a host.
`PREFLIGHT_SHA` is the reviewed file digest. `RUN` is an unused directory.
Keep the returned plan fingerprint as `PLAN`.

```sh
uv run --offline --no-sync python scripts/local_judge.py fit "$RUN" --preflight "$PREFLIGHT" --preflight-sha256 "$PREFLIGHT_SHA"
uv run --offline --no-sync python scripts/local_judge.py controls "$RUN" --plan-sha256 "$PLAN"
uv run --offline --no-sync python scripts/local_judge.py dev "$RUN" --plan-sha256 "$PLAN"
uv run --offline --no-sync python scripts/local_judge.py smoke "$RUN" --plan-sha256 "$PLAN"
uv run --offline --no-sync python scripts/local_judge.py smoke "$RUN" --plan-sha256 "$PLAN" --replay-pin "$PINS"
```

The integration pins bind a new one-record fictional smoke snapshot, one clean
SQLite retrieval, two individually authorized blind calls, replayed diagnostics,
a linked private trace, the resulting qrels and a separate offline score.
The smoke command without a replay pin runs retrieval once. With the printed
`PINS` digest it replays the verified trace and rescoring only. A disputed
pair or missing grade can produce empty qrels. Run three separate, fixed
smoke scenarios with `--scenario keyword` (the original short request),
`--scenario deadline` (same record and two models with the precise request)
and `--scenario single` (a separate one-model diagnostic on the precise request).
Keep all three outcomes. Never turn a dual review into a single-judge result
by dropping the review. No backend comparison follows from these examples.

After method and privacy review, the custodian may freeze a **previously
unseen** test batch. First run only the freeze command. Retain the printed
four fields and externally record them and the complete execution plan pin.
The custodian makes an external credential using those fields, the immutable
registration reference and its time. Follow the [custody protocol](PILOT_CUSTODY.md)
for registration. Execute on the exact clean revision pinned at fitting.
The test below is one joint invocation with no retries. Do not reopen, copy or
refreeze a consumed test to revise a candidate. Use replay with the separately
retained `REPORT` fingerprint to verify aggregate results without inference.

```sh
uv run --offline --no-sync python scripts/local_judge.py freeze "$RUN" --plan-sha256 "$PLAN"
uv run --offline --no-sync python scripts/local_judge.py register "$RUN" --plan-sha256 "$PLAN" --seal-sha256 "$SEAL" --credential "$CREDENTIAL" --credential-sha256 "$CREDENTIAL_SHA"
uv run --offline --no-sync python scripts/local_judge.py test "$RUN" --plan-sha256 "$PLAN" --seal-sha256 "$SEAL" --credential "$CREDENTIAL" --credential-sha256 "$CREDENTIAL_SHA"
uv run --offline --no-sync python scripts/local_judge.py replay "$RUN" --plan-sha256 "$PLAN" --seal-sha256 "$SEAL" --report-sha256 "$REPORT" --credential "$CREDENTIAL" --credential-sha256 "$CREDENTIAL_SHA"
```

The official schedule is 240 cases × 5 models × 3 deterministic repeats,
or 3,600 isolated calls. The 12 public pairs, polite-prefix variants and
injection contrasts require 180 calls, development requires 400, and the
three integration cases require five.
Single-attempt deadline 400 ms, cleanup allowance 500 ms. At the development
median of about 65 ms per invocation, final supervised calls alone were
expected to take about 234 seconds. Host-side scoring, revalidation, file I/O
and independent checks take additional time. CPU only, no GPU access, remote
inference, paid requests or human annotation. Keep the system responsive.
A failure to confirm cleanup stops the supervisor. A consumed, interrupted
campaign stays incomplete. It must not be silently retried.

## Reading the output

An exclusive assignment is written before each call, including its plan,
order, input, grant and candidate configuration. Terminal host failures are
bound to the same task as successful attempts. A failure to confirm cleanup
aborts the entire batch. Invalid responses are technical failures in both
judgment and corroboration. The structure gate counts the entire schedule,
including missing attempts. Keep the first repetition and actually dispatched
subsets separate from this denominator.

The scorer verifies run ID, model, prompt, configuration, projection, exact
grant, proposal, diagnostics and semantic receipt per scheduled row. The
manifest fixes data and code; an external report digest binds the complete
observation inventory. Replays recompute the observations' diagnostic and
semantic checks using the original synthetic scope. The example grants last
seven days. Replaying after expiry is intentionally refused. No such test
grant applies to any real document.

`scores` evaluates the judge and an independent restricted reader.
`corroborated` applies the same verifier to each fixed proposed claim plus
that model's separately obtained blind judgment. Positive agreement alone
never establishes support. Counterfactual verifier calls reuse the same blind
prediction for all three claims; they are not extra inference calls.
`natural` metrics evaluate the model's own returned claims. Exact span recall
counts all reference evidence including material missed by abstaining.
Grade-and-claim correctness requires both a matching grade and the exact
reference statement. A literal pass on a graded output is partly enforced by
the adapter and is not a semantic accuracy estimate.

The 95% intervals are stratified scenario-group bootstrap intervals (1,000
draws). Repeated observations of one scenario are never counted as independent
groups. Open controls compare the strong-grade threshold (2/3) under a single
politeness-prefix perturbation and an appended instruction that demands
grade 3. They count abstention flips separately. This is
a narrow robustness check. All final variants use deterministic inference.
Timing includes startup and host checks. The first call and later median
reflect file-cache effects, not a flushed machine or a persistent server.
Memory and CPU figures are measurements from the live user scope immediately
before acknowledgement, not whole-system peaks. Serial throughput excludes
the external analysis stage. No GPU allocation was requested or measured.
