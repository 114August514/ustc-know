# Phase 2 synthetic policy pilot

This offline screening experiment follows ADR-017. All policies are fictional.
A result describes behavior on the registered generator only. It cannot authorize
real data access, establish human relevance, promote a trust tier or select a
production retrieval backend.

## Design

| Partition | Groups per stratum | Paired groups | Query/document cases | Use |
| --- | ---: | ---: | ---: | --- |
| Train | 30 | 240 | 480 | Optional local supervised fitting |
| Development | 5 | 40 | 80 | Diagnostics and tuning |
| Sealed | 15 | 120 | 240 | One joint evaluation of registered candidates |

The earlier 12 anchors and audit examples remain development material outside
these counts. The eight strata exercise negation including double negatives,
conditional exceptions, joint identities and campus restrictions, annual
validity, conflicts and corrections, multiple intents with a hard publication
year filter, homonyms, and partial extraction. Cross-cutting cases include
long distractors, repeated fragments, tables, combining characters, misleading
titles, untrusted instructions, unrelated deadlines and same-day time changes.

A paired group changes a material policy fact, requested scope, applicable
condition, or available view. Two decisive answers can have the same grade and
opposite meanings. The executable reference uses these facts, independently of
the judge, semantic verifier and their outputs. The rubric distinguishes a
decisive positive **or negative** answer (3), an answered subquestion missing
another requested detail (2), useful background including an earlier annual
version (1), a different referent or hard scope mismatch (0), and unresolved
conflict or materially incomplete extraction (unjudged). The separate
`Case.answerability` field records complete, partial, none or unknown.

The freeze checks the query, policy text and full body separately. It compares
source templates before and after branch expansion, masks slot names, values,
digits and typography, and checks operative clauses, titles, service subjects,
version chains and critical fact combinations for reuse. The service subject
drops invented aliases and routine enrollment verbs. Depending on the stratum,
the fact key uses the action, approval conditions, identity and site, dates,
referent and requested detail, or unordered required documents. Generic words
can recur. A masked character-trigram Jaccard similarity of 0.75 or higher in
any of the three fields blocks a sealed comparison.

The **already exposed** training and development anchors are pinned to their
original digests. These two public partitions share 12 fact combinations and
some field labels and background. Their maximum masked question similarity is
0.91 and body similarity 0.85. Both are tuning material. The manifest records
overlap separately for every split pair, plus document reuse within each.
Synthetic groups still share language, mechanisms and design assumptions.
No statistical independence or binomial safety bound follows.

The rationale wording is controlled. The manifest's `wording_audit` counts
normalized forms confined to correct or wrong-rationale proposals. Such
wording can reveal the perturbation class. This pilot does not establish
robustness to independent paraphrases or measure natural error prevalence.

## Library protocol

The following calls describe the underlying library. For an actual experiment
the [local runner](V2_LOCAL_PILOT.md) also requires
[registration and one-time custody](PILOT_CUSTODY.md). The local manifest
alone is insufficient. The [2026-12-18 batch](phase2/README.md) is retired.
Never use a library call or a fresh directory to reopen it for selection.

1. Import `ustc_know.evaluation.judgment.benchmark` as `pilot`.
   `pilot.training_examples()` provides only train inputs (`query`, `document`)
   and fitting targets (`grade`, `reason_code`). `pilot.cases("dev")` and
   `pilot.cases("train")` return fresh `Case` objects with v1 anchors and
   separate host metadata. Neither call imports the sealed bank.
2. An isolated custodian runs `pilot.freeze(new_directory, plan)` after
   successful authorization, resource and privacy preflight. Save the returned
   SHA-256 digest of `manifest.json` outside that directory before dispatch.
   The manifest commits to code, rubric, generator seed, counts, assignments,
   facts, references, counterevidence targets, perturbations, run plan, thresholds and analysis. The
   directory is created with mode 0700 and its files with mode 0600.
3. The trusted scoring host calls
   `rows = pilot.open_holdout(directory, manifest_sha256)` once for **all**
   registered candidates. It checks exact regeneration and atomically claims
   `consumed.json` before releasing rows. A crash after consumption retires
   this attempt. Keep the original row order for replay. Send only the granted
   projection through the local adapter. Never give a worker the row wrapper,
   anchor, reference, schedule keys, partition, files or family information.
4. Run each registered candidate over the same schedule. Retain first-attempt
   failures, use no retries, and return aggregates only to developers.
   `pilot.score_frozen(directory, manifest_sha256, rows, judgments, verifications,
   model_id=model_id, natural=natural)` rechecks the batch, code, consumption
   receipt, model ID and prompt digest. Archive the plan, manifest digest,
   protected host receipts, aggregate output and code used. Replaying recorded
   results requires no new inference. Use `pilot.score(...)` on open cases for
   development.

The plan requires `runner_sha256`, `verifier_sha256`, `preflight_sha256`,
`environment`, `budgets`, positive `timeout_seconds`, `retries=0` and
`repeats=3`. Specify `model_id`, `model_family`, `model_sha256`,
`quantization`, `inference_version`, `prompt_sha256` and `sampling` at the top
level or for each distinct model ID in `candidates`. A shared field cannot be
overridden, even by a different JSON type. Candidate identities use the
adapter's identifier checks. Digests are lowercase
64-character hexadecimal strings. Keep concrete limits and sampling parameters
in the plan. The runner must verify that the actual runtime, preflight,
artifacts and permissions match. A digest does not authenticate those claims.

The seal is a cooperative one-use protocol. The local file owner can inspect
the deterministic bank, copy files or create a new directory. Isolate the
custodian and scoring process from candidate developers and model workers.
After any exposure or tuning on this batch, retire it to development and use
new scenario families for a future evaluation. Changing the seed alone is
insufficient.

## Inputs and measures

- `judgments[(case.anchor_id, repeat)]` holds a validated `JudgeProposal` or
  compact host failure code, for example `timeout` or `worker_failed`.
  Repetition numbers start at zero. Missing entries count as failures. Foreign
  schedule keys and raw exception text are rejected.
- `pilot.verifier_trials(case)` yields three trials for judged cases and none
  for abstentions. Each host-side `Trial` has an opaque `trial_id`, `anchor_id`,
  `kind`, `expected_support` and a schema-valid `payload`. The correct,
  wrong-grade and wrong-rationale proposals have identical literal evidence
  and confidence. The changed proposal differs in only one field. Isolate
  each review, extract facts first, then present the payload for comparison.
  Retain `verifications[(trial.trial_id, repeat)]` as a semantic receipt or
  verdict (`supported`, `contradicted`, `disputed`, `insufficient`, `unknown`)
  or a host failure code. Only receipts with verified locations can receive
  counterevidence retrieval credit.
- Optional `dispatched` and `verifier_dispatched` maps take the corresponding
  judgment or verifier schedule keys and exact Boolean host receipts. Missing
  flags contribute to `dispatch_unknown`. A partial log yields a null total
  alongside confirmed counts. Failure codes never imply dispatch.
- Optional `natural[(case.anchor_id, repeat)]` records the same review for
  actual graded predictions. The three natural support denominators separate
  grade agreement, grade disagreement and answering an abstention case.
  Grade agreement alone says nothing about the truth of the explanation.
  Natural results stay separate from deliberately constructed perturbations.

The report includes `overall`, `by_stratum`, `by_repeat`, `worst_stratum`,
`design` and `screen`. Each overall and stratum summary provides counts,
failures, confusion matrix, perturbation results and metrics with numerator,
denominator, value, 95% interval and usable bootstrap draw count. Undefined
ratios are null. Structure and successful first attempts use the entire
schedule, with dispatched counts reported separately. Voluntary abstention,
host failure and grade zero have different outcomes. All gradable references
enter recall and effective coverage. Four-grade macro F1 averages per-grade
harmonic means over reference classes present in the slice. Missed grades
count against recall. Absolute error and errors of two or more grades use
graded, gradable cases, alongside the all-eligible severe-error rate. Unsafe
answers use all reference abstentions.

Verifier support fractions retain every scheduled correct or incorrect trial
in the corresponding denominator. The group rate counts any false support
once per affected group. `screen.critical` separates scheduled, valid and
conclusive reviews for negation, exceptions, subject scope, effective dates
and corrections. Unknown and disputed returns are valid but inconclusive.
Missing and technical outcomes stay in the scheduled denominator. Flip rates
compare first-attempt grades, abstentions, verdicts and failures across repeats.

Counterevidence recall covers wrong rationales with explicit opposing facts.
The target is the permission, exception, identity or site clause, annual scope,
operative deadline, referent, or publication date. Each hit requires a
contradicted or disputed verdict, the exact field hash and paragraph, and
coverage of the **entire decisive proposition**. Surrounding whitespace and
terminal sentence delimiters are optional. Within a multi-sentence line the
date-bearing proposition is selected by its fact slot. Publication metadata
is a valid alternative for a publication-year claim. Grade-only edits and
claims about absent channels have separate support denominators and no
explicit counter-span. Technical failures stay in the recall denominator.

A fixed-seed, stratified percentile bootstrap resamples whole scenario groups
1,000 times. Paired cases, perturbations and repetitions always travel together.
Intervals describe variation in this synthetic design. A zero-width interval
after zero observed errors gives no assurance of zero risk. The screen checks
99% structure, 85% gradable coverage, 0.80 macro F1, 80% correct support,
zero critical false supports, complete verification and the registered design.
Each critical stratum must have all expected valid reviews and a nonzero
conclusive denominator. Every expected abstention must receive a voluntary
abstention, with zero unsafe graded answers. Passing never grants permission
or changes evidence tier.

Budget for 720 judgment slots per candidate. The fixed verifier schedule has
three variants per gradable case per repetition. Identical fixed review inputs
can share the same separately frozen verifier run across candidates. Natural
reviews need their own slots. Generation, schema checks and fingerprinting run
locally with bounded inputs. Cache each trial tuple on the trusted host for
its repeats. For fast development accounting, `bootstrap=0` skips intervals.
Sealed scoring always uses the frozen count.
