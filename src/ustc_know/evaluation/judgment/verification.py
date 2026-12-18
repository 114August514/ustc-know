"""Conservative evidence diagnostics, not a semantic entailment engine.

Rules can detect literal defects and incomplete context, but cannot establish
general Chinese policy relevance. No result here confers a judgment tier.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import re
from typing import Literal, Mapping

from ustc_know.corpus.snapshot import digest, encoded
from .adapter import (
    AdapterIdentity, JudgeProposal, hold_judge_request, proposal_bytes, validate_proposal,
)
from .permissions import AuthorizedView

VALIDATOR_ID = "evidence-diagnostics-4"
_OFFSET_KEYS = frozenset({"field", "field_sha256", "paragraph", "start", "end", "role"})
Check = Literal["pass", "fail", "unknown", "not_checked"]

# Indicators are deliberately one-way risk signals, not an exhaustive grammar.
_QUALIFIERS = re.compile(
    r"不予|不得|不能|不适用|禁止|除外|除非|但(?:是)?|然而|仅限|仅面向|仅适用|"
    r"例外|审核|批准|前提|条件|须|必须|截止|有效期|另行|更正|替代|废止|"
    r"\b(?:not|unless|except|only|however|subject to|must|deadline|superseded)\b", re.I)
_AUDIENCE = re.compile(r"本科生|研究生|博士生|硕士生|留学生|教职工|非全日制|全日制")
_YEAR = re.compile(r"(?<!\d)(20\d{2})年度")
_EXPLICIT_ANNUAL_SCOPE = re.compile(r"仅适用于\s*(20\d{2})年度")
_DEADLINE = re.compile(r"截止(?:日期|时间)?(?:为|是|：|:)\s*(20\d{2})年\s*(\d{1,2})月\s*(\d{1,2})日")


@dataclass(frozen=True)
class EvidenceDiagnostics:
    validator_id: str
    input_view_sha256: str
    permission_sha256: str
    proposal_sha256: str | None
    literal: Check
    context: Check
    scope: Check
    support: Check
    findings: tuple[str, ...]
    disposition: Literal["invalid", "abstained", "needs_semantic_review"]


def _canonical_proposal(proposal):
    """Snapshot the in-memory tuples/mappings and their JSON replay identically."""
    quotes, offsets = proposal.evidence_quotes, proposal.evidence_offsets
    if (type(quotes) not in (list, tuple) or type(offsets) not in (list, tuple)
            or len(quotes) != len(offsets) or len(offsets) > 6):
        raise ValueError("invalid evidence sequences")
    for offset in offsets:
        if (not isinstance(offset, Mapping) or len(offset) != len(_OFFSET_KEYS)
                or offset.keys() != _OFFSET_KEYS):
            raise ValueError("invalid derived evidence record")
    return proposal_bytes(dict(vars(proposal), evidence_quotes=list(quotes),
                               evidence_offsets=[dict(o) for o in offsets]))


def _covered(start, end, spans, body):
    """Whether every non-whitespace code point in the interval is cited."""
    pos = start
    for lo, hi in sorted(spans):
        if hi <= pos:
            continue
        if lo >= end:
            break
        if lo > pos and body[pos:min(lo, end)].strip():
            return False
        pos = max(pos, min(hi, end))
        if pos >= end:
            return True
    return not body[pos:end].strip()


def _inspect(request, proposal, permission_sha):
    """Internal pure function. Public callers use verify_evidence()."""
    findings = []
    fingerprint = None

    def report(literal, context, scope, support, disposition):
        return EvidenceDiagnostics(VALIDATOR_ID, request.input_view_sha256,
                                   permission_sha, fingerprint, literal, context,
                                   scope, support, tuple(findings), disposition)

    # Reconstruct and validate the untrusted proposal, including host-derived
    # field hashes and paragraph numbers. Do not trust a dataclass constructor.
    try:
        raw = _canonical_proposal(proposal)
        fingerprint = digest(raw)
        proposal = JudgeProposal(**json.loads(raw))
        if proposal.validation_error is not None or proposal.reason_code == "invalid_output":
            findings.append("invalid_adapter_output")
            return report("fail", "not_checked", "not_checked", "not_checked", "invalid")
        payload = {
            "schema_version": "judge-proposal-1", "status": proposal.status,
            "grade": proposal.grade, "confidence": proposal.confidence,
            "rationale": proposal.rationale, "reason_code": proposal.reason_code,
            "evidence": [
                dict(field=o["field"], start=o["start"], end=o["end"],
                     role=o["role"], quote=q)
                for q, o in zip(proposal.evidence_quotes, proposal.evidence_offsets)
            ],
        }
        checked = validate_proposal(request, payload,
                                    AdapterIdentity(proposal.model_id, proposal.prompt_sha256))
        # JSON distinguishes paragraph 1 from true and 1.0, unlike Python equality.
        if encoded([dict(o) for o in checked.evidence_offsets]) != encoded(proposal.evidence_offsets):
            raise ValueError("derived citation metadata mismatch")
        if proposal.host_exception is not None:
            if (proposal.status != "unjudged" or proposal.host_exception not in ("timeout", "budget")
                    or proposal.reason_code != proposal.host_exception or proposal.raw_response_sha256 is not None):
                raise ValueError("inconsistent host exception")
            findings.append("host_" + proposal.host_exception)
            return report("not_checked", "not_checked", "not_checked", "not_checked", "abstained")
        if proposal.raw_response_sha256 != checked.raw_response_sha256:
            raise ValueError("proposal differs from recorded response fingerprint")
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        findings.append("invalid_proposal_or_citation" if fingerprint else "noncanonical_proposal")
        return report("fail", "not_checked", "not_checked", "not_checked", "invalid")
    if proposal.status == "unjudged":
        findings.append("adapter_abstained")
        return report("not_checked", "not_checked", "not_checked", "not_checked", "abstained")
    doc = request.view["document"]
    fields = doc["fields"]
    body = fields["body"]
    spans = [(o["start"], o["end"]) for o in checked.evidence_offsets if o["field"] == "body"]

    # A context pass means complete literal coverage of the available body,
    # not proof that the proposal's interpretation is correct.
    full_body = _covered(0, len(body), spans, body)
    if doc["body_completeness"] != "complete":
        findings.append("partial_source")
    if not spans:
        findings.append("metadata_only_citations")
    if not full_body:
        findings.append("uncited_body_content")
    if any(not _covered(m.start(), m.end(), spans, body) for m in _QUALIFIERS.finditer(body)):
        findings.append("uncited_qualification")
    context = "pass" if full_body and doc["body_completeness"] == "complete" else "unknown"

    query = request.view["query"]
    text = query["text"]
    if query.get("filters"):
        findings.append("query_filters_require_review")
    if _AUDIENCE.search(text) or _AUDIENCE.search(body):
        findings.append("audience_scope_requires_review")
    if _QUALIFIERS.search(body):
        findings.append("conditions_or_negation_require_review")
    wanted = set(_YEAR.findall(text))
    limited = set(_EXPLICIT_ANNUAL_SCOPE.findall(body))
    if len(wanted) == len(limited) == 1 and wanted.isdisjoint(limited):
        findings.append("explicit_annual_scope_mismatch")
    if query.get("as_of") and fields.get("published_date"):
        try:
            if date.fromisoformat(fields["published_date"]) > date.fromisoformat(query["as_of"]):
                findings.append("publication_after_as_of")
        except (TypeError, ValueError):
            findings.append("invalid_date_for_scope_check")
    dates = set()
    for match in _DEADLINE.finditer(body):
        try:
            dates.add(date(*map(int, match.groups())))
        except ValueError:
            findings.append("invalid_explicit_deadline")
    if len(dates) > 1:
        findings.append("multiple_explicit_deadlines")
    # Scope mismatch is a review flag, not a grade override (e.g. a stale
    # document may legitimately be grade 1, a negative answer grade 3).
    findings.append("semantic_support_not_established")
    return report("pass", context, "unknown", "unknown", "needs_semantic_review")


def verify_evidence(authorized_view: AuthorizedView, proposal: JudgeProposal) -> EvidenceDiagnostics:
    """Recheck current authorization and exact input/ledger/actor binding.

    No model calls, event writes, or tier promotions are performed. The report
    is diagnostic; its support result must not be mapped to "supported".
    """
    if not isinstance(authorized_view, AuthorizedView) or not isinstance(proposal, JudgeProposal):
        raise TypeError("verification requires an AuthorizedView and JudgeProposal")
    with hold_judge_request(authorized_view) as request:
        permission_sha = authorized_view.decision.permission_sha256
        if (proposal.input_view_sha256 != request.input_view_sha256
                or proposal.permission_sha256 != permission_sha
                or proposal.grant_id != authorized_view.decision.grant_id
                or proposal.model_id != authorized_view.decision.request.actor_id):
            raise PermissionError("proposal does not match current authorized view, ledger, or actor")
        return _inspect(request, proposal, permission_sha)
