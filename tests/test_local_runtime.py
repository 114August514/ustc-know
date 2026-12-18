"""Portable admission/identity tests. Linux resource probes live in pilot_faults.py."""
from dataclasses import replace
from datetime import datetime
import threading
import unittest
from unittest.mock import patch

import test_judge_adapter as fixture
from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.judgment import isolation, runtime
from ustc_know.evaluation.judgment.isolation import Limits, PilotFailure
from ustc_know.evaluation.judgment.runtime import WorkerSpec, execute
from ustc_know.evaluation.judgment.adapter import run_judge
from ustc_know.evaluation.judgment.verification import verify_evidence
from ustc_know.evaluation.judgment.events import EventStore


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
            execute(view, worker(limits=Limits(wall_ms=500)), run_id="overlap")
        self.f.clock.return_value = expiry
        with self.assertRaises(PermissionError):
            view.revalidate()

    def test_future_ledger_cannot_authorize_dispatch_early(self):
        from ustc_know.evaluation.judgment.permissions import PermissionLedger, write_permission_ledger
        payload = PermissionLedger.load(self.f.ledger_path).payload
        payload.update(issued_at="2026-12-18T00:00:00Z", revision=2)
        write_permission_ledger(self.f.ledger_path, payload)
        current = self.f.authorize(actor="model.local", role="local_model", location="local_model")
        self.assertFalse(current.allowed)
        self.assertEqual(current.reason_code, "denied")
        with patch.object(runtime, "supervise") as sent:
            with self.assertRaises(PilotFailure):
                execute(self.view, worker(), run_id="before-issue")
            sent.assert_not_called()
        self.f.clock.return_value = datetime.fromisoformat(payload["issued_at"])
        self.assertTrue(self.f.authorize(actor="model.local", role="local_model",
                                         location="local_model", now=payload["issued_at"]).allowed)

    def test_upcoming_revocation_sets_earlier_deadline(self):
        self.f.write_ledger(self.f.base_grants, revision=2, revocations=[dict(
            grant_id=self.view.decision.grant_id, sequence=2,
            revoked_at="2026-12-17T00:00:01Z", reason_code="revoked")])
        with self.assertRaisesRegex(PilotFailure, "expiring_grant"):
            execute(self.t.local_authorized_view(), worker(limits=Limits(wall_ms=500)), run_id="expire")

    def test_same_revision_subsecond_handoff_rejects_old_proposal_and_event(self):
        instant = "2026-12-17T00:00:00.950Z"
        second = dict(self.f.grant("model.local", "local_model", "local_model"),
                      grant_id="second", issued_revision=2, not_before=instant)
        self.f.write_ledger(self.f.base_grants + [second], revision=2, revocations=[dict(
            grant_id=self.view.decision.grant_id, sequence=2, revoked_at=instant, reason_code="revoked")])
        old = self.t.local_authorized_view()
        proposal = run_judge(fixture.FakeLocalAdapter(self.payload), old)
        event = self.f.make_attempt(old, event_id="first", actor_id="model.local", judge_kind="model")
        self.f.clock.return_value = datetime.fromisoformat(instant)
        current = self.f.gate.build_view(self.f.authorize(
            actor="model.local", role="local_model", location="local_model", now=instant))
        self.assertEqual(old.decision.permission_sha256, current.decision.permission_sha256)
        self.assertEqual(old.input_view_sha256, current.input_view_sha256)
        self.assertNotEqual(proposal.grant_id, current.decision.grant_id)
        with self.assertRaises(PermissionError):
            verify_evidence(current, proposal)
        store = EventStore(self.f.root / "events")
        with self.assertRaises(PermissionError):
            store.append(event, authorized_view=current)
        self.assertEqual(store.read_events(), [])
        fresh = run_judge(fixture.FakeLocalAdapter(self.payload), current)
        self.assertEqual(verify_evidence(current, fresh).literal, "pass")

    def test_large_ledger_is_refused_before_decode_or_spawn(self):
        self.f.ledger_path.write_bytes(b" " * (Limits().ledger_bytes + 1))
        with patch("ustc_know.evaluation.judgment.permissions.PermissionLedger.load") as decode, \
                patch.object(isolation.subprocess, "Popen") as spawn:
            with self.assertRaisesRegex(PilotFailure, "authorization_failed"):
                execute(self.view, worker(), run_id="large")
            decode.assert_not_called()
            spawn.assert_not_called()

    def test_startup_cancellation_checks_scope_even_before_first_poll(self):
        from unittest.mock import Mock
        process = Mock(returncode=-9)
        def stop():
            raise PilotFailure("cancelled")
        unit = "know-pilot-test.scope"
        with patch.object(isolation.os, "set_blocking"), \
                patch.object(isolation.selectors, "DefaultSelector"), \
                patch.object(isolation, "_empty", return_value=True) as checked:
            with self.assertRaisesRegex(PilotFailure, "cancelled"):
                isolation._exchange(process, unit, b"x", Limits(), isolation.Metrics(),
                                    0, stop, None)
        checked.assert_called_with(isolation._expected_scope(unit))

    def test_only_host_can_report_technical_errors(self):
        for reason in ("timeout", "budget", "pending"):
            payload = dict(self.payload, status="unjudged", grade=None, rationale=None,
                           confidence=None, reason_code=reason, evidence=[])
            with patch.object(runtime, "supervise", return_value=encoded(payload)):
                result = execute(self.view, worker(), run_id="fake")
                self.assertEqual(result.diagnostics.disposition, "invalid")
                self.assertIsNone(result.proposal.host_exception)

    def test_receipt_and_redaction_at_host_boundary(self):
        spec = worker()
        with patch.object(runtime, "supervise", return_value=encoded(self.payload)) as send:
            result = execute(self.view, spec, run_id="abc")
            sent = send.call_args.args[2]
            self.assertNotIn(b"task_ref", sent)
            self.assertNotIn(b"model.local", sent)
            self.assertNotIn(b"document_id", sent)
            self.assertEqual(result.receipt["run_id"], "abc")
            self.assertEqual(result.receipt["authorized_at"], self.view.decision.checked_at)
            self.assertEqual(result.receipt["started_at"], result.receipt["finished_at"])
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
                patch.object(isolation, "_expected_scope", return_value=self.f.root / "missing"), \
                patch.object(isolation.subprocess, "Popen", side_effect=OSError("SECRET")):
            with self.assertRaises(PilotFailure) as exc:
                execute(self.view, worker(), run_id="isolation")
            self.assertNotIn("SECRET", str(exc.exception))
            self.assertEqual(exc.exception.code, "isolation_failed")
        with patch.object(isolation, "_BLOCKED", threading.Event()):
            isolation._BLOCKED.set()
            with self.assertRaisesRegex(PilotFailure, "quarantined"):
                execute(self.view, worker(), run_id="poisoned")
