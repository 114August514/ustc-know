"""Permission-bound, replayable semantic diagnostics for the synthetic pilot.

The policy reader gets no model output. A second model, when supplied, must
independently answer the same task and pass the same source checks. Nothing
here issues trust tiers, performs inference, or writes events.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
from typing import Literal

from ustc_know.corpus.snapshot import digest, encoded
from .adapter import JudgeProposal, JudgeRequest, hold_judge_request
from .permissions import AuthorizedView
from .semantic_rules import Location, Reading, Scope, assess_rationale, read_policy
from .verification import Check, EvidenceDiagnostics, _canonical_proposal, _inspect

VALIDATOR_ID = "semantic-review-3"
Verdict = Literal["supported", "contradicted", "unknown", "disputed"]


@dataclass(frozen=True)
class SemanticReceipt:
    """Content-free diagnostic bound to both the blind reading and the proposal."""

    validator_id: str
    method: Literal["policy_rules", "independent_review"]
    input_view_sha256: str
    permission_sha256: str
    proposal_sha256: str | None
    diagnostics_sha256: str
    extraction_sha256: str
    literal: Check
    body_coverage: Check
    context: Check
    scope: Check
    applicability: Scope
    rationale: Verdict
    grade: Verdict
    verdict: Verdict
    derived_grade: int | None
    supporting: tuple[Location, ...]
    counterevidence: tuple[Location, ...]
    findings: tuple[str, ...]
    reviewer_proposal_sha256: str | None = None
    reviewer_diagnostics_sha256: str | None = None
    reviewer_verdict: Verdict | None = None

    def to_dict(self) -> dict:
        """JSON arrays, no source text, rationale, actor names, or tier fields."""
        return json.loads(encoded(asdict(self)))


def _checked(request, proposal, permission_sha, diagnostics=None):
    # Freeze nested citation dictionaries too. Never interpret a different
    # representation from the one that passed the literal and binding checks.
    if not isinstance(proposal, JudgeProposal):
        raise TypeError("semantic review requires a JudgeProposal")
    if (proposal.input_view_sha256 != request.input_view_sha256
            or proposal.permission_sha256 != permission_sha):
        raise PermissionError("proposal binding does not match the review input")
    try:
        proposal = JudgeProposal(**json.loads(_canonical_proposal(proposal)))
    except (TypeError, ValueError, OverflowError, RecursionError):
        # _inspect handles malformed proposals without assigning a replay key.
        pass
    checked = _inspect(request, proposal, permission_sha)
    if diagnostics is not None and (type(diagnostics) is not EvidenceDiagnostics
                                    or diagnostics != checked):
        raise ValueError("evidence diagnostics do not replay")
    return proposal, checked


def _compare(reading: Reading, proposal: JudgeProposal,
             diagnostics: EvidenceDiagnostics) -> SemanticReceipt:
    def report(verdict, *, rationale="unknown", grade="unknown", context="unknown",
               supporting=(), counterevidence=(), findings=()):
        return SemanticReceipt(
            validator_id=VALIDATOR_ID, method="policy_rules",
            input_view_sha256=diagnostics.input_view_sha256,
            permission_sha256=diagnostics.permission_sha256,
            proposal_sha256=diagnostics.proposal_sha256,
            diagnostics_sha256=digest(encoded(asdict(diagnostics))),
            extraction_sha256=digest(encoded(asdict(reading))),
            literal=diagnostics.literal, body_coverage=diagnostics.context,
            context=context, scope=reading.scope.result, applicability=reading.scope,
            rationale=rationale, grade=grade, verdict=verdict, derived_grade=reading.grade,
            supporting=supporting, counterevidence=counterevidence,
            findings=reading.findings + findings,
        )

    if diagnostics.literal != "pass":
        return report("unknown", context="not_checked", findings=(diagnostics.disposition,))
    if reading.conflict:
        return report("disputed", rationale="disputed", grade="disputed",
                      counterevidence=reading.basis)
    if reading.grade is None or not reading.basis:
        return report("unknown")

    # Coverage of the decisive clauses is different from body coverage. A
    # counterexample can lie outside the proposer's selected evidence.
    # Joining detached words can reconstruct exact text while presenting the
    # negation after the action. Require an intact quote for each premise.
    cited = all(any(o["field"] == loc.field and o["field_sha256"] == loc.field_sha256
                    and o["paragraph"] == loc.paragraph and o["role"] != "contradiction"
                    and o["start"] <= loc.start and loc.end <= o["end"]
                    for o in proposal.evidence_offsets) for loc in reading.basis)
    rationale = assess_rationale(reading, proposal.rationale)
    grade = "supported" if proposal.grade == reading.grade else "contradicted"
    findings = []
    if not cited:
        findings.append("uncited_decisive_clause")
    if rationale != "supported":
        findings.append("rationale_" + rationale)
    if grade == "contradicted":
        findings.append("grade_contradicted")
    context = ("fail" if rationale == "contradicted" else
               "pass" if cited and rationale == "supported" else "unknown")
    if "contradicted" in (grade, rationale):
        return report("contradicted", rationale=rationale, grade=grade, context=context,
                      counterevidence=reading.basis, findings=tuple(findings))
    if context == "pass" and reading.scope.result != "unknown":
        return report("supported", rationale=rationale, grade=grade, context=context,
                      supporting=reading.basis)
    return report("unknown", rationale=rationale, grade=grade, context=context,
                  findings=tuple(findings))


def _review_projection(request: JudgeRequest, proposal: JudgeProposal,
                       diagnostics: EvidenceDiagnostics) -> SemanticReceipt:
    """Internal pure helper for synthetic conformance. Does not authorize input."""
    if type(diagnostics) is not EvidenceDiagnostics:
        raise TypeError("semantic review requires EvidenceDiagnostics")
    reading = read_policy(request.view["query"], request.view["document"])
    proposal, checked = _checked(request, proposal, diagnostics.permission_sha256, diagnostics)
    return _compare(reading, proposal, checked)


def _require_binding(view, proposal, diagnostics):
    if not isinstance(proposal, JudgeProposal):
        raise TypeError("semantic review requires a JudgeProposal")
    if type(diagnostics) is not EvidenceDiagnostics:
        raise TypeError("semantic review requires EvidenceDiagnostics")
    if (proposal.model_id != view.decision.request.actor_id
            or proposal.grant_id != view.decision.grant_id
            or diagnostics.permission_sha256 != view.decision.permission_sha256):
        raise PermissionError("review input does not match the granted actor or ledger")


def verify_semantic(authorized_view: AuthorizedView, proposal: JudgeProposal,
                    diagnostics: EvidenceDiagnostics) -> SemanticReceipt:
    """Revalidate authorization, independently read the source, then check a proposal."""
    with hold_judge_request(authorized_view) as request:
        _require_binding(authorized_view, proposal, diagnostics)
        receipt = _review_projection(request, proposal, diagnostics)
    authorized_view.revalidate()
    return receipt


def _require_same_task(primary, reviewer):
    a, b = primary.decision, reviewer.decision
    if (a.request.actor_id == b.request.actor_id or a.grant_id == b.grant_id
            or replace(a.request, actor_id=b.request.actor_id) != b.request
            or a.permission_sha256 != b.permission_sha256
            or primary.gate.manifest_sha256 != reviewer.gate.manifest_sha256
            or primary.query_sha256 != reviewer.query_sha256
            or primary.input_view_sha256 != reviewer.input_view_sha256):
        raise PermissionError("review requires a different granted actor and the same task")


def check_semantic_review(authorized_view: AuthorizedView, proposal: JudgeProposal,
                          diagnostics: EvidenceDiagnostics, reviewer_view: AuthorizedView,
                          reviewer_proposal: JudgeProposal) -> SemanticReceipt:
    """Check a separately obtained blind proposal. Actor IDs do not prove independence.

    The host must isolate inference, authenticate executions and enforce model
    artifact separation. Agreement alone can never establish support.
    """
    with hold_judge_request(authorized_view) as request, hold_judge_request(reviewer_view) as other:
        _require_same_task(authorized_view, reviewer_view)
        _require_binding(authorized_view, proposal, diagnostics)
        if (not isinstance(reviewer_proposal, JudgeProposal)
                or reviewer_proposal.grant_id != reviewer_view.decision.grant_id
                or reviewer_proposal.model_id != reviewer_view.decision.request.actor_id):
            raise PermissionError("reviewer proposal does not match its grant")
        reading = read_policy(request.view["query"], request.view["document"])
        reviewer, review_diagnostics = _checked(
            other, reviewer_proposal, reviewer_view.decision.permission_sha256)
        review = _compare(reading, reviewer, review_diagnostics)
        primary, checked = _checked(request, proposal, diagnostics.permission_sha256, diagnostics)
        result = _compare(reading, primary, checked)
    authorized_view.revalidate()
    reviewer_view.revalidate()

    # A concrete source contradiction stands even if both actors agree. A
    # disagreement without such a proof is a dispute, never a majority vote.
    verdict = result.verdict
    if verdict == "supported" and review.verdict != "supported":
        verdict = "disputed" if review.verdict == "contradicted" else "unknown"
    elif (verdict == "unknown" and checked.literal == review_diagnostics.literal == "pass"
          and primary.grade != reviewer.grade and reading.grade is not None):
        verdict = "disputed"
    return replace(result, method="independent_review", verdict=verdict,
                   reviewer_proposal_sha256=review.proposal_sha256,
                   reviewer_diagnostics_sha256=review.diagnostics_sha256,
                   reviewer_verdict=review.verdict,
                   findings=result.findings + ("reviewer_" + review.verdict,))


def _same_json(value, expected):
    """Walk no deeper or wider than the trusted, freshly derived JSON shape."""
    if type(value) is not type(expected):
        return False
    if isinstance(expected, dict):
        return (len(value) == len(expected) and value.keys() == expected.keys()
                and all(_same_json(value[k], v) for k, v in expected.items()))
    if isinstance(expected, list):
        return len(value) == len(expected) and all(map(_same_json, value, expected))
    return value == expected


def replay_semantic(authorized_view: AuthorizedView, proposal: JudgeProposal,
                    diagnostics: EvidenceDiagnostics, receipt: SemanticReceipt | dict, *,
                    reviewer_view: AuthorizedView | None = None,
                    reviewer_proposal: JudgeProposal | None = None) -> SemanticReceipt:
    """Recompute from authorized source and checked responses, rejecting any drift."""
    if reviewer_view is None and reviewer_proposal is None:
        expected = verify_semantic(authorized_view, proposal, diagnostics)
    elif reviewer_view is not None and reviewer_proposal is not None:
        expected = check_semantic_review(authorized_view, proposal, diagnostics,
                                         reviewer_view, reviewer_proposal)
    else:
        raise ValueError("model review replay requires both reviewer inputs")
    if not expected.proposal_sha256 or (reviewer_view and not expected.reviewer_proposal_sha256):
        raise ValueError("noncanonical proposal cannot serve as a replay key")
    if type(receipt) is SemanticReceipt:
        receipt = receipt.to_dict()
    if not _same_json(receipt, expected.to_dict()):
        raise ValueError("semantic receipt does not replay")
    return expected
