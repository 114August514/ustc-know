# Restricted semantic review for the offline synthetic pilot

`semantic-review-4` tests whether a checked proposal follows from the authorized
query and document under a small Chinese policy grammar. It does not run a
model or retrieve documents. Its output is diagnostic. It cannot create an
event, authorize export, grant AI Verified or Gold, or measure real user
relevance. A receipt must match the exact validator version. Reproduce the
[retired classification experiment](phase2/README.md) only on its pinned
revision under its original grant. Its version 3 receipts cannot be reissued
by this implementation. New selection studies require fresh validation.

## Order of operations

1. The public entry point reopens the exact current local grant. The host
   checks the proposer identity and ledger. The policy reader receives
   **only** the projected query, filters, as-of date and document. It has no
   input for a proposed grade, rationale, confidence, actor, retrieval rank,
   reference answer or evaluation split.
2. The reader parses the complete available text and checks subject, audience,
   conditions, time, version and hard filters. It derives an answer, a rubric
   grade when possible, and decisive spans. Unresolved conflicts retain both
   locations. The same reading is used for all proposed answers to this view.
3. The checker snapshots the proposal and replays the literal verifier. It
   rejects a supplied diagnostic that differs from the recomputed one. It then
   tests the **whole** rationale against the previously derived answer and
   separately tests the grade. A confidence value never overrides either test.
4. Support requires a resolved reading and an intact citation for each
   decisive clause. Reordering detached words cannot recover a premise,
   even when their union covers every character. A counterexample can lie
   outside the proposed quotations. The host
   revalidates the grants on completion. Replay performs the same work again
   and compares the entire receipt with strict JSON types.

For example, a query of `能否申请？` and the complete body
`本项目不接受申请。` resolve to a negative answer with grade 3.
The proposal `不能申请。` at grade 3 can be supported. Changing just the
rationale to `可以申请。` contradicts the rule. Changing only the grade to 0
contradicts the rubric. All three can have the same perfect literal citations.

## API

```python
from ustc_know.evaluation.judgment.semantic import (
    check_semantic_review, replay_semantic, verify_semantic,
)
from ustc_know.evaluation.judgment.verification import verify_evidence

diagnostics = verify_evidence(view, proposal)
receipt = verify_semantic(view, proposal, diagnostics)
replay_semantic(view, proposal, diagnostics, receipt.to_dict())

# The trusted host obtains a separate blind proposal on the same task.
review = check_semantic_review(view, proposal, diagnostics, reviewer_view, reviewer_proposal)
replay_semantic(
    view, proposal, diagnostics, review.to_dict(),
    reviewer_view=reviewer_view, reviewer_proposal=reviewer_proposal,
)
```

Both proposals use the existing `JudgeProposal` contract. Each actor must be
separately authorized for the identical projection, pair, manifest, fields and
ledger revision. The checker matches both actor and grant identifiers.
A reviewer receives the ordinary judgment request independently of the
proposer. The host must enforce this separation, authenticate executions
and check model artifacts. Distinct actor names and prompt hashes cannot attest
to blinding, model independence or uncorrelated errors. The method name
`independent_review` identifies the two-input protocol.

Both answers face the same blind source check. Agreement cannot turn an
unrecognized answer into support. If a supported primary answer faces a
contradictory reviewer, the combined verdict is `disputed`. An invalid or
inconclusive review withholds support. An independently proved contradiction
of the primary answer remains a contradiction even if both models repeat it.
The order is intentional. No model vote overrides source evidence.

The internal `_review_projection` helper exists for synthetic conformance
tests. It does not perform authorization. Never admit its result to an event
or export without replay through the public entry point.

## Receipt interpretation

| Field | Meaning |
| --- | --- |
| `literal` | Structural, fingerprint and exact quotation checks from evidence diagnostics. |
| `body_coverage` | Original diagnostic coverage of all non-whitespace body characters. |
| `context` | Decisive clauses are cited and the interpretation preserves their meaning. A clipped exception can leave this unknown. A contrary interpretation fails. |
| `applicability`, `scope` | Per-dimension match, mismatch, unknown or not applicable, plus the aggregate applicability result. Explicit exclusion can directly answer eligibility. An established scope mismatch can support a grade-0 or grade-1 explanation that acknowledges it. |
| `rationale`, `grade` | Separate results for the proposed claim and relevance grade. |
| `derived_grade` | The reader's diagnostic rubric result, or null. It never fills in an abstained judgment. |
| `supporting`, `counterevidence` | Decisive source locations for the proposal, including the original field hash, paragraph and half-open Unicode code-point offsets. Roles are assigned by the reader. |
| `verdict` | `supported`, `contradicted`, `unknown` or `disputed`. Only this field combines the checks. |
| `reviewer_verdict` | The independent proposal's source check when present. |

The receipt contains no quotations, query text, free-form explanation, names
or authority to change trust layers. It binds the view, ledger, canonical
proposal, diagnostics and blind reading by SHA-256. Model review also binds
the reviewer proposal and diagnostics. These digests enable integrity checks
and do not authenticate origin. Retain receipts privately. Replaying a receipt
requires the original authorized inputs. A missing canonical proposal digest
precludes replay. Revoked or expired grants fail before use.

## Grammar and conservative limits

- A usable heading must be part of the authorized projection. The reader
  accepts neutral document labels and bounded headings anchored in the
  question and operative text. A background description about a different
  project requires the exact subject of its source sentence, after checking
  any effective period separately. A lookup can match a limited vocabulary
  of administrative instruments (such as a study plan) repeated at the
  start of the body. Repetition of an arbitrary title is insufficient.
  A missing, withdrawn, superseded or unrecognized heading leaves the version
  unresolved, even when both models agree and the entire body was quoted.
  The caller cannot fetch extra fields to repair a restricted grant. This
  closed grammar can abstain on genuine but unfamiliar notices.
- When an eligibility clause says only “this project”, the exact subject
  in a recognized eligibility title is a decisive premise. Each actor
  must cite both the complete title and the operative body clause. The
  title carries its own field fingerprint and offsets. Its paragraph is
  null because physical line numbers belong only to body evidence.

- The reader recognizes a restricted set of question openings, alternative
  word orders and ordinary ways of asking about a second channel. It extracts
  project, action, audience, campus, cause, approving office and period from
  clauses before checking the claim. Named subjects must match at the slot
  boundary. A shared prefix or a reference to another project's history
  cannot establish a different scope by itself.
- The reader uses complete-clause patterns. It understands a bounded set of
  direct permissions and prohibitions, explicit double negatives, exclusions,
  conjunctions and alternatives, a two-identity campus rule, and an exception
  requiring a reason, named approval and day window. Unsatisfied sufficient
  conditions alone cannot prove a prohibition. A calendar day differs from
  a working day. Different descriptions of a cause cannot establish that
  an exception is unavailable. They leave the result unknown.
- Enrollment status and study stage are separate attributes. Intentional
  vocabulary assumptions include graduate status for masters and doctoral
  students and disjoint full-time and part-time status for one enrollment.
  If a rule explicitly admits full-time graduate students and excludes all
  graduate students, the reader reports a dispute. Possible intersections
  outside the vocabulary remain unknown. “After signing up” is treated as
  participation only in the controlled synthetic activity vocabulary.
- Deadline rows distinguish the action and audience. The reader retains date
  and minute precision. It requires an explicit, unambiguous correction to
  replace an earlier time. A later mention alone cannot win. Publication,
  stated validity intervals and annual scope are separate checks. A question
  asking for both the day and time requires clock precision. A title indicating
  another cutoff or version blocks support. A historical deadline cannot
  establish that applications are currently open. Explicit as-of permission
  questions require a cited effective period covering the requested date.
- Limited multi-part questions cover materials or permission plus a submission
  channel. A complete document answering only one part can be grade 2. A
  partial parse stays unknown. A possible destination inside a list of papers
  prevents a proof that no channel is supplied. Narrow background and subject mismatch patterns
  require examining the whole source. Unrecognized additional clauses withhold
  support, including for grades 0 and 1.
- Supported hard filters use only authorized metadata. A requested publication
  year is distinct from the policy year. A grade-0 year mismatch proof also
  requires a matching publication statement in the cited body. This premise
  is added to the original decisive evidence. A year mismatch cannot remove
  an applicable title, body clause or effective-period requirement. First check
  source completeness, context, applicability and the underlying grammar.
  An unknown clause or unresolved conflict blocks a year-based grade even
  when the metadata alone shows a mismatch. Sort order has no bearing on
  applicability. Missing authorized metadata cannot prove a match.
- Standalone navigation headers, title-linked index entries, label codes and
  narrowly recognized equipment or housekeeping instructions can be left out
  of the decisive evidence. The latter require a structured heading and
  recognized operations without policy cues. Unrecognized rows remain in
  the policy analysis. Offsets always refer to the original text, including
  combining characters and physical line endings. No paragraph is truncated,
  rewritten or recounted.
- Controlled rationales include `按所述条件，允许办理。`,
  `按所述条件，不允许办理。`, `生效的截止时间为2026年5月1日17:00。`
  and `仅回答材料问题，未说明办理渠道。`. The conditional shorthand refers
  to established query conditions. Missing prerequisites must be stated
  explicitly. Arbitrary free prose, extra assertions and guessed synonyms
  can remain unknown even when an expert might accept them.
- Partial sources, missing attachments, unparsed clauses and detected prompt
  instructions withhold support. The grammar refuses more than 512 clauses,
  clauses exceeding 800 code points and query or title strings exceeding 400
  code points. It never truncates a source to make a proof succeed. It is
  neither an unrestricted entailment model nor a general prompt-injection
  detector. Unseen language can still be misinterpreted.

The grammar was developed with public synthetic examples and adversarial
counterexamples. Results on those examples are development diagnostics.
They cannot estimate performance on sealed examples or real campus policy.
The reader has no dependency on the benchmark generator or its answer key.

Run `uv run python -m pytest -p no:cacheprovider tests/test_pilot_semantic.py`
in the project test environment. The fixtures use synthetic documents,
local stub adapters and temporary private ledgers. Passing these tests
establishes conformance to the listed cases only.
