"""Portable admission/identity tests. Linux resource probes live in pilot_faults.py."""
from dataclasses import replace
import threading
import unittest
from unittest.mock import patch

import test_judge_adapter as fixture
from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.judgment import isolation, runtime
from ustc_know.evaluation.judgment.isolation import Limits, PilotFailure
from ustc_know.evaluation.judgment.runtime import WorkerSpec, execute


def worker(script=b"pass", data=b"synthetic", limits=Limits()):
    return WorkerSpec("model.local", digest(data), digest(script), digest(b"test"),
                      data, script, "test", limits)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.t = fixture.JudgeAdapterContractTests()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.f = self.t.fixture
        self.view = self.t.local_authorized_view()
        self.payload = self.t.proposal(self.view)

    def test_pinned_inputs_and_limits_checked_before_dispatch(self):
        spec = worker()
        for update in (dict(runner=b"other"), dict(model=b"other"),
                       dict(prompt="other"), dict(model_sha256="0" * 64)):
            with self.assertRaises(ValueError):
                replace(spec, **update)
        for update in (dict(wall_ms=True), dict(output_bytes=65537), dict(tasks=5000)):
            with self.assertRaises(ValueError):
                Limits(**update)
        with patch.object(isolation.subprocess, "Popen") as spawn:
            cancel = threading.Event()
            cancel.set()
            for expected, view, actual, event in [
                ("wrong_actor", self.view, replace(spec, model_id="different"), None),
                ("wrong_actor", self.f.gate.build_view(self.f.authorize()), spec, None),
                ("input_limit", self.view, worker(limits=Limits(input_bytes=8)), None),
                ("cancelled", self.view, spec, cancel),
                ("authorization_failed", replace(self.view, query_sha256="0" * 64), spec, None),
            ]:
                with self.assertRaisesRegex(PilotFailure, expected):
                    execute(view, actual, run_id="admission", cancel=event)
            spawn.assert_not_called()

    def test_regrant_works_only_after_revocation_and_invalidates_old_projection(self):
        original = self.view.decision.grant_id
        second = dict(self.f.grant("model.local", "local_model", "local_model"),
                      grant_id="second", issued_revision=2)
        grants = self.f.base_grants + [second]
        self.f.write_ledger(grants, revision=2)
        self.assertFalse(self.f.authorize(actor="model.local", role="local_model",
                                          location="local_model").allowed)
        self.f.write_ledger(grants, revision=3, revocations=[dict(
            grant_id=original, sequence=3, revoked_at="2026-12-17T00:00:00Z", reason_code="revoked")])
        fresh = self.t.local_authorized_view()
        self.assertEqual(fresh.decision.grant_id, "second")
        self.assertTrue(fresh.revalidate())
        with self.assertRaises(PermissionError):
            self.view.revalidate()

    def test_future_matching_grant_ends_lease_when_scope_becomes_ambiguous(self):
        incoming = dict(self.f.grant("model.local", "local_model", "local_model"),
                        grant_id="future", issued_revision=2, not_before="2026-12-17T00:00:01Z")
        self.f.write_ledger(self.f.base_grants + [incoming], revision=2)
        view = self.t.local_authorized_view()
        with view.lease() as (_, expiry):
            self.assertEqual(expiry.isoformat(), "2026-12-17T00:00:01+00:00")
        with self.assertRaisesRegex(PilotFailure, "expiring_grant"):
            execute(view, worker(), run_id="overlap")
        self.f.clock.return_value = expiry
        with self.assertRaises(PermissionError):
            view.revalidate()

    def test_upcoming_revocation_sets_earlier_deadline(self):
        self.f.write_ledger(self.f.base_grants, revision=2, revocations=[dict(
            grant_id=self.view.decision.grant_id, sequence=2,
            revoked_at="2026-12-17T00:00:01Z", reason_code="revoked")])
        with self.assertRaisesRegex(PilotFailure, "expiring_grant"):
            execute(self.t.local_authorized_view(), worker(), run_id="expire")

    def test_receipt_and_redaction_at_host_boundary(self):
        spec = worker()
        with patch.object(runtime, "supervise", return_value=encoded(self.payload)) as send:
            result = execute(self.view, spec, run_id="abc")
            sent = send.call_args.args[2]
            self.assertNotIn(b"task_ref", sent)
            self.assertNotIn(b"model.local", sent)
            self.assertNotIn(b"document_id", sent)
            self.assertEqual(result.receipt["run_id"], "abc")
            self.assertEqual(result.receipt["config_sha256"], spec.config_sha256)
            self.assertEqual(result.receipt["proposal_sha256"], result.diagnostics.proposal_sha256)
            self.assertEqual(result.diagnostics.support, "unknown")
            self.assertNotIn(self.payload["rationale"], repr(result))

    def test_ill_formed_and_duplicate_keys_fail_closed(self):
        for data in (b'{"k":1,"k":2}', b'"\xff"', b"[" * 4000, b"null", b"NaN",
                     encoded(self.payload)[:-2] + b',"grade":3}'):
            with patch.object(runtime, "supervise", return_value=data):
                result = execute(self.view, worker(), run_id="case")
                self.assertEqual(result.diagnostics.disposition, "invalid")
                self.assertIsNone(result.proposal.grade)

    def test_no_unsupervised_fallback(self):
        with patch.object(isolation, "_args", return_value=["/missing"]), \
                patch.object(isolation.subprocess, "Popen", side_effect=OSError("SECRET")):
            with self.assertRaises(PilotFailure) as exc:
                execute(self.view, worker(), run_id="isolation")
            self.assertNotIn("SECRET", str(exc.exception))
            self.assertEqual(exc.exception.code, "isolation_failed")
        with patch.object(isolation, "_BLOCKED", threading.Event()):
            isolation._BLOCKED.set()
            with self.assertRaisesRegex(PilotFailure, "quarantined"):
                execute(self.view, worker(), run_id="poisoned")
