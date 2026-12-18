# Restricted semantic review for the offline synthetic pilot

This component tests whether a checked proposal follows from the authorized
query and document under a small Chinese policy grammar. It does not run a
model or retrieve documents. Its output is diagnostic. It cannot create an
event, authorize export, grant AI Verified or Gold, or measure real user
relevance. A new grammar version requires fresh validation.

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
4. Support requires a resolved reading and citations covering every decisive
   clause. A counterexample can be outside the proposed quotations. The host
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
ledger revision. A reviewer receives the ordinary judgment request independently
of the proposer. The host must enforce this separation, authenticate executions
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

- The reader uses complete-clause patterns. It understands a bounded set of
  direct permissions and prohibitions, explicit double negatives, exclusions,
  conjunctions and alternatives, a two-identity campus rule, and an exception
  requiring a reason, named approval and day window. Unsatisfied sufficient
  conditions alone cannot prove a prohibition. A calendar day differs from
  a working day. Unresolved identities and incomplete predicates stay unknown.
- Deadline rows distinguish the action and audience. The reader retains date
  and minute precision. It requires an explicit, unambiguous correction to
  replace an earlier time. A later mention alone cannot win. Publication,
  stated validity intervals and annual scope are separate checks. A historical
  deadline cannot establish that applications are currently open.
- Limited multi-part questions cover materials or permission plus a submission
  channel. A complete document answering only one part can be grade 2. A
  partial parse stays unknown. Narrow background and subject mismatch patterns
  require examining the whole source. Unrecognized additional clauses withhold
  support, including for grades 0 and 1.
- Supported hard filters use only authorized metadata. A requested publication
  year is distinct from the policy year. A grade-0 year mismatch proof also
  requires a matching publication statement in the cited body. Missing
  metadata cannot prove a match. Sort order has no bearing on applicability.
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

Run `python -m pytest -p no:cacheprovider tests/test_pilot_semantic.py`
in the project test environment. The fixtures use synthetic documents,
local stub adapters and temporary private ledgers. Passing these tests
establishes conformance to the listed cases only.
