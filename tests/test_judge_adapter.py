from contextlib import contextmanager
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import test_judgment_pipeline as pipeline_fixture
from test_judgment_pipeline import QUOTE
from ustc_know.evaluation.judgment.adapter import (
    AdapterIdentity,
    JudgeBudgetExceeded,
    prepare_judge_request,
    run_judge,
)
from ustc_know.evaluation.judgment.schema import validate_object
from ustc_know.evaluation.judgment.permissions import AuthorizedView


class FakeLocalAdapter:
    identity = AdapterIdentity("model.local", "a" * 64)

    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.calls = 0
        self.request = None

    def judge(self, request):
        self.calls += 1
        self.request = request
        if self.error is not None:
            raise self.error
        return self.payload


class JudgeAdapterContractTests(unittest.TestCase):
    def setUp(self):
        self.fixture = pipeline_fixture.JudgmentPipelineTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def local_authorized_view(self):
        decision = self.fixture.authorize(
            actor="model.local", role="local_model", location="local_model"
        )
        self.assertTrue(decision.allowed)
        return self.fixture.gate.build_view(decision)

    def proposal(self, authorized, *, quote=None, start=None):
        body = authorized.view["document"]["fields"]["body"]
        quote = QUOTE if quote is None else quote
        start = (body.index(quote) if quote in body else 0) if start is None else start
        return {
            "schema_version": "judge-proposal-1",
            "status": "judged",
            "grade": 3,
            "confidence": 0.88,
            "rationale": "The source directly states the requested eligibility condition.",
            "reason_code": "supported",
            "evidence": [{
                "field": "body",
                "start": start,
                "end": start + len(quote),
                "quote": quote,
                "role": "audience",
            }],
        }

    def test_request_requires_local_model_authorization_and_hides_internal_ids(self):
        human = self.fixture.gate.build_view(self.fixture.authorize())
        with self.assertRaisesRegex(PermissionError, "local_model"):
            prepare_judge_request(human)

        authorized = self.local_authorized_view()
        request = prepare_judge_request(authorized)
        self.assertEqual(request.protocol_version, "judge-adapter-1")
        self.assertEqual(request.rubric_version, "rubric-1")
        self.assertEqual(request.input_view_sha256, authorized.input_view_sha256)
        self.assertNotIn("query_id", request.view)
        self.assertNotIn("document_id", request.view)
        self.assertNotIn("split", request.view)
        self.assertNotIn("family", request.view)
        self.assertNotIn("group_id", request.view)
        self.assertNotIn("rank", request.view)
        self.assertNotIn("score", request.view)
        self.assertNotIn("backend", request.view)
        with self.assertRaises(TypeError):
            request.view["document"]["fields"]["body"] = "tampered"

    def test_run_judge_validates_output_and_exact_unicode_evidence(self):
        authorized = self.local_authorized_view()
        adapter = FakeLocalAdapter(self.proposal(authorized))
        result = run_judge(adapter, authorized)
        self.assertEqual(adapter.calls, 1)
        self.assertEqual(result.status, "judged")
        self.assertEqual(result.grade, 3)
        self.assertEqual(result.reason_code, "supported")
        self.assertEqual(result.evidence_quotes, (QUOTE,))
        offset = result.evidence_offsets[0]
        self.assertEqual(offset["paragraph"], 1)
        self.assertEqual(offset["field_sha256"], authorized.view["document"]["field_sha256"]["body"])
        self.assertEqual(result.model_id, "model.local")
        self.assertEqual(result.prompt_sha256, "a" * 64)
        self.assertIsNotNone(result.raw_response_sha256)
        self.assertIsNone(result.validation_error)

    def test_explicit_adapter_abstention_is_not_coerced_to_grade_zero(self):
        authorized = self.local_authorized_view()
        payload = {
            "schema_version": "judge-proposal-1",
            "status": "unjudged",
            "grade": None,
            "confidence": None,
            "rationale": None,
            "reason_code": "insufficient",
            "evidence": [],
        }
        result = run_judge(FakeLocalAdapter(payload), authorized)
        self.assertEqual(result.status, "unjudged")
        self.assertIsNone(result.grade)
        self.assertEqual(result.reason_code, "insufficient")

    def test_adapter_identity_must_match_the_granted_local_model_actor(self):
        authorized = self.local_authorized_view()
        adapter = FakeLocalAdapter(self.proposal(authorized))
        adapter.identity = AdapterIdentity("different-model", "a" * 64)
        with self.assertRaisesRegex(PermissionError, "does not match"):
            run_judge(adapter, authorized)
        self.assertEqual(adapter.calls, 0)

    def test_invalid_or_fabricated_evidence_fails_closed_to_unjudged(self):
        authorized = self.local_authorized_view()
        payload = self.proposal(authorized, quote="不存在于原文的证据")
        adapter = FakeLocalAdapter(payload)
        result = run_judge(adapter, authorized)
        self.assertEqual(result.status, "unjudged")
        self.assertIsNone(result.grade)
        self.assertEqual(result.reason_code, "invalid_output")
        self.assertEqual(result.evidence_quotes, ())
        self.assertEqual(result.validation_error, "proposal_validation_failed")
        self.assertIsNotNone(result.raw_response_sha256)

    def test_adapter_timeout_and_budget_exhaustion_are_explicit_abstentions(self):
        authorized = self.local_authorized_view()
        timeout = run_judge(FakeLocalAdapter(error=TimeoutError()), authorized)
        budget = run_judge(FakeLocalAdapter(error=JudgeBudgetExceeded()), authorized)
        for result, reason in ((timeout, "timeout"), (budget, "budget")):
            self.assertEqual(result.status, "unjudged")
            self.assertIsNone(result.grade)
            self.assertIsNone(result.confidence)
            self.assertIsNone(result.rationale)
            self.assertEqual(result.reason_code, reason)
            self.assertEqual(result.evidence_quotes, ())

    def test_local_inference_runs_inside_the_permission_hold(self):
        authorized = self.local_authorized_view()
        active = {"value": False}
        original_hold = AuthorizedView.hold

        @contextmanager
        def tracked_hold(view):
            with original_hold(view) as projection:
                active["value"] = True
                try:
                    yield projection
                finally:
                    active["value"] = False

        class HoldCheckingAdapter(FakeLocalAdapter):
            def judge(inner_self, request):
                if not active["value"]:
                    raise AssertionError("adapter call escaped the permission hold")
                return super(HoldCheckingAdapter, inner_self).judge(request)

        with patch.object(AuthorizedView, "hold", tracked_hold):
            result = run_judge(HoldCheckingAdapter(self.proposal(authorized)), authorized)
        self.assertEqual(result.status, "judged")
        self.assertFalse(active["value"])

    def test_permission_is_revalidated_before_adapter_is_called(self):
        authorized = self.local_authorized_view()
        self.fixture.write_ledger(self.fixture.base_grants, revision=2, revocations=[{
            "grant_id": "grant-model.local",
            "sequence": 2,
            "revoked_at": "2026-12-16T00:00:00Z",
            "reason_code": "revoked",
        }])
        adapter = FakeLocalAdapter(self.proposal(authorized))
        with self.assertRaisesRegex(PermissionError, "changed or expired"):
            run_judge(adapter, authorized)
        self.assertEqual(adapter.calls, 0)

    def test_synthetic_anchor_set_has_explicit_coverage_and_literal_expected_evidence(self):
        fixture = Path(__file__).parent / "fixtures" / "judgment" / "synthetic-anchors-v1.jsonl"
        anchors = [json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(anchors), 12)
        ids = [item["anchor_id"] for item in anchors]
        self.assertEqual(len(ids), len(set(ids)))
        categories = {item["category"] for item in anchors}
        self.assertEqual(categories, {
            "direct_answer", "eligibility_condition", "partial_answer", "topical_only",
            "unrelated", "negation", "exception", "current_time_scope",
            "stale_time_scope", "insufficient_source", "conflicting_source",
            "partial_document",
        })
        for anchor in anchors:
            validate_object(anchor, schema_name="synthetic-anchor-v1.schema.json")
            self.assertEqual(anchor["document"]["source_name"], "Synthetic Anchor Corpus")
            expected = anchor["expected"]
            if expected["status"] == "judged":
                self.assertIn(expected["grade"], (0, 1, 2, 3))
                for citation in expected["evidence"]:
                    self.assertEqual(anchor["document"]["body"].count(citation["quote"]), 1)
            else:
                self.assertIsNone(expected["grade"])
                self.assertEqual(expected["evidence"], [])


if __name__ == "__main__":
    unittest.main()
