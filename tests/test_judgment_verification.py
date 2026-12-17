"""Synthetic-only diagnostics: literal validity is not semantic validity."""
from dataclasses import asdict, replace
import copy
import json
from pathlib import Path
import unittest
from types import MappingProxyType

import test_judgment_pipeline as fixture
from test_judge_adapter import FakeLocalAdapter
from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.judgment.adapter import (
    AdapterIdentity, JudgeRequest, RUBRIC_V1, _freeze, run_judge, validate_proposal,
)
from ustc_know.evaluation.judgment.verification import _inspect, verify_evidence
from ustc_know.knowledge.evidence import paragraphs


def synthetic_request(anchor):
    fields = dict(anchor["document"])
    completeness = fields.pop("body_completeness")
    hashes = {k: digest(v.encode()) for k, v in fields.items()}
    spans = paragraphs({"document_id": "0" * 16, "body": fields["body"],
                        "body_sha256": hashes["body"]})
    view = {"schema_version": "judgment-view-1", "task_ref": "synthetic-only",
            "query": anchor["query"], "document": {
                "body_completeness": completeness, "fields": fields,
                "field_sha256": hashes, "body_paragraphs": [
                    dict(paragraph=p.paragraph, start=p.start, end=p.end, text=p.quote)
                    for p in spans]}}
    return JudgeRequest("judge-adapter-1", "rubric-1", RUBRIC_V1,
                        digest(encoded(view)), _freeze(view))


def payload_for(anchor, *, quote=None):
    expected = anchor["expected"]
    body = anchor["document"]["body"]
    citations = expected["evidence"]
    if quote is not None:
        citations = [dict(field="body", quote=quote, role="action")]
    evidence = []
    for citation in citations:
        start = body.index(citation["quote"])
        evidence.append(dict(citation, start=start, end=start + len(citation["quote"])))
    return dict(schema_version="judge-proposal-1", status=expected["status"],
                grade=expected["grade"], confidence=.99 if evidence else None,
                rationale=expected["rationale"] if evidence else None,
                reason_code=expected["reason_code"], evidence=evidence)


class EvidenceDiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).parent / "fixtures/judgment/synthetic-anchors-v1.jsonl"
        cls.anchors = {a["anchor_id"]: a for a in map(json.loads, path.read_text().splitlines())}

    def inspect(self, key, *, quote=None):
        anchor = self.anchors[key]
        request = synthetic_request(anchor)
        proposal = validate_proposal(request, payload_for(anchor, quote=quote),
                                     AdapterIdentity("synthetic", "a" * 64))
        return _inspect(request, proposal, "b" * 64)

    def test_all_anchors_never_auto_verify_semantics(self):
        for key, anchor in self.anchors.items():
            with self.subTest(anchor=key):
                report = self.inspect(key)
                if anchor["expected"]["status"] == "unjudged":
                    self.assertEqual(report.disposition, "abstained")
                    self.assertEqual(report.literal, "not_checked")
                else:
                    self.assertEqual(report.literal, "pass")
                    self.assertEqual(report.scope, "unknown")
                    self.assertEqual(report.support, "unknown")
                    self.assertEqual(report.disposition, "needs_semantic_review")

    def test_literal_quote_can_hide_negation_or_exception(self):
        for key, quote in [
            ("explicit-negation", "申请材料须于2026年5月20日17:00前提交"),
            ("conditional-exception", "可在三个工作日内补交"),
        ]:
            with self.subTest(anchor=key):
                report = self.inspect(key, quote=quote)
                self.assertEqual(report.literal, "pass")
                self.assertEqual(report.context, "unknown")
                self.assertIn("uncited_qualification", report.findings)
                self.assertEqual(report.support, "unknown")

    def test_complete_negative_answer_not_automatically_rejected(self):
        report = self.inspect("eligibility-scope")
        self.assertEqual(report.literal, "pass")
        self.assertEqual(report.context, "pass")
        self.assertIn("audience_scope_requires_review", report.findings)
        self.assertEqual(report.support, "unknown")

    def test_annual_scope_mismatch_is_not_grade_override(self):
        report = self.inspect("stale-time-scope")
        self.assertIn("explicit_annual_scope_mismatch", report.findings)
        self.assertEqual(report.scope, "unknown")
        self.assertEqual(report.disposition, "needs_semantic_review")

    def test_conflicting_deadlines_detected_even_if_adapter_claims_grade_three(self):
        anchor = self.anchors["conflicting-deadlines"]
        request = synthetic_request(anchor)
        payload = dict(payload_for(anchor, quote="申请截止日期为2026年5月1日。"),
                       status="judged", grade=3, reason_code="supported")
        proposal = validate_proposal(request, payload, AdapterIdentity("synthetic", "a" * 64))
        report = _inspect(request, proposal, "b" * 64)
        self.assertIn("multiple_explicit_deadlines", report.findings)
        self.assertEqual(report.support, "unknown")

    def test_partial_body_never_passes_context_even_if_fully_cited(self):
        anchor = self.anchors["partial-document"]
        request = synthetic_request(anchor)
        payload = dict(payload_for(anchor, quote=anchor["document"]["body"]),
                       status="judged", grade=3, reason_code="supported")
        proposal = validate_proposal(request, payload, AdapterIdentity("synthetic", "a" * 64))
        report = _inspect(request, proposal, "b" * 64)
        self.assertIn("partial_source", report.findings)
        self.assertEqual(report.context, "unknown")

    def test_nonfinite_confidence_and_float_grade_are_invalid(self):
        anchor = self.anchors["direct-materials"]
        request = synthetic_request(anchor)
        for mutation in [dict(confidence=float("nan")), dict(grade=3.0)]:
            with self.subTest(mutation=mutation):
                with self.assertRaises(ValueError):
                    validate_proposal(request, dict(payload_for(anchor), **mutation),
                                      AdapterIdentity("synthetic", "a" * 64))

    def test_filters_and_future_publication_remain_review_flags(self):
        anchor = copy.deepcopy(self.anchors["current-effective-date"])
        anchor["query"]["filters"] = {"source": "synthetic"}
        anchor["document"]["published_date"] = "2027-01-01"
        request = synthetic_request(anchor)
        proposal = validate_proposal(request, payload_for(anchor),
                                     AdapterIdentity("synthetic", "a" * 64))
        report = _inspect(request, proposal, "b" * 64)
        self.assertIn("query_filters_require_review", report.findings)
        self.assertIn("publication_after_as_of", report.findings)
        self.assertEqual(report.scope, "unknown")
        self.assertEqual(report.support, "unknown")
        serialized = json.dumps(asdict(report), ensure_ascii=False)
        self.assertNotIn(anchor["document"]["body"], serialized)
        self.assertNotIn(anchor["query"]["text"], serialized)

    def test_metadata_only_citation_does_not_establish_context(self):
        anchor = self.anchors["direct-materials"]
        request = synthetic_request(anchor)
        title = anchor["document"]["title"]
        payload = dict(payload_for(anchor), evidence=[dict(field="title", start=0,
                       end=len(title), quote=title, role="topic")])
        proposal = validate_proposal(request, payload, AdapterIdentity("synthetic", "a" * 64))
        report = _inspect(request, proposal, "b" * 64)
        self.assertEqual(report.literal, "pass")
        self.assertEqual(report.context, "unknown")
        self.assertIn("metadata_only_citations", report.findings)
        self.assertEqual(report.support, "unknown")

    def test_forged_offset_metadata_fails_literal_recheck(self):
        anchor = self.anchors["direct-materials"]
        request = synthetic_request(anchor)
        proposal = validate_proposal(request, payload_for(anchor),
                                     AdapterIdentity("synthetic", "a" * 64))
        forged = replace(proposal, evidence_offsets=(MappingProxyType(
            dict(proposal.evidence_offsets[0], paragraph=99)),))
        report = _inspect(request, forged, "b" * 64)
        self.assertEqual(report.literal, "fail")
        self.assertEqual(report.disposition, "invalid")


class AuthorizedVerificationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture.JudgmentPipelineTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        decision = self.fixture.authorize(actor="model.local", role="local_model",
                                          location="local_model")
        self.view = self.fixture.gate.build_view(decision)
        body = self.view.view["document"]["fields"]["body"]
        start = body.index(fixture.QUOTE)
        payload = dict(schema_version="judge-proposal-1", status="judged", grade=3,
                       confidence=.99, rationale="Synthetic eligibility",
                       reason_code="supported", evidence=[dict(field="body",
                           start=start, end=start+len(fixture.QUOTE),
                           quote=fixture.QUOTE, role="audience")])
        self.proposal = run_judge(FakeLocalAdapter(payload), self.view)

    def test_verified_report_bound_to_proposal_view_and_ledger(self):
        report = verify_evidence(self.view, self.proposal)
        self.assertEqual(report.literal, "pass")
        self.assertEqual(report.input_view_sha256, self.view.input_view_sha256)
        self.assertEqual(report.permission_sha256, self.view.decision.permission_sha256)
        self.assertEqual(report, verify_evidence(self.view, self.proposal))
        changed = verify_evidence(self.view, replace(self.proposal, grade=2))
        self.assertNotEqual(report.proposal_sha256, changed.proposal_sha256)
        self.assertEqual(changed.disposition, "invalid")
        self.assertEqual(changed.literal, "fail")

    def test_wrong_view_ledger_or_actor_rejected(self):
        for mutation in [dict(input_view_sha256="f"*64), dict(permission_sha256="f"*64),
                         dict(model_id="different-model")]:
            with self.subTest(mutation=mutation):
                with self.assertRaises(PermissionError):
                    verify_evidence(self.view, replace(self.proposal, **mutation))

    def test_revocation_blocks_verification(self):
        self.fixture.write_ledger(self.fixture.base_grants, revision=2, revocations=[{
            "grant_id": "grant-model.local", "sequence": 2,
            "revoked_at": "2026-12-16T00:00:00Z", "reason_code": "revoked",
        }])
        with self.assertRaises(PermissionError):
            verify_evidence(self.view, self.proposal)
