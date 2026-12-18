"""Negative controls for the historical v1 event format."""

from datetime import datetime
import os
import unittest
from unittest.mock import patch

import test_judgment_pipeline as fixture
from ustc_know.evaluation.judgment.events import EventStore
from ustc_know.corpus.snapshot import digest, encoded


class LegacyEventBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.JudgmentPipelineTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.store = EventStore(self.f.root / "legacy", identity_registry={
            "human.1": "one", "human.2": "two",
        })
        self.view = self.f.gate.build_view(self.f.authorize())
        self.attempt = self.f.make_attempt(self.view, event_id="first", actor_id="human.1")
        self.resolver = self.f.gate.build_view(self.f.authorize(actor="resolver.1", role="resolver"))

    def test_expiry_during_view_write_prevents_append(self):
        original = self.store._write_view_once

        def expire_after_write(*args):
            created = original(*args)
            self.f.clock.return_value = datetime.fromisoformat("2027-01-01T00:00:00Z")
            return created

        with patch.object(self.store, "_write_view_once", side_effect=expire_after_write):
            with self.assertRaises(PermissionError):
                self.store.append(self.attempt, authorized_view=self.view)
        self.assertEqual(self.store.read_events(), [])
        self.assertEqual(list(self.store.views.iterdir()), [])

    def test_sync_failure_after_append_preserves_evidence_and_idempotent_retry(self):
        original = os.fsync

        def fail_event_sync(fd):
            if self.store.events_path.exists() and os.fstat(fd).st_ino == self.store.events_path.stat().st_ino:
                raise OSError("synthetic sync failure")
            original(fd)

        with patch("os.fsync", side_effect=fail_event_sync), self.assertRaises(OSError):
            self.store.append(self.attempt, authorized_view=self.view)
        self.assertEqual(self.store.read_events(), [self.attempt])
        self.assertFalse(self.store.append(self.attempt, authorized_view=self.view))

    def test_two_model_names_do_not_prove_an_independent_review(self):
        view = self.f.gate.build_view(self.f.authorize(
            actor="model.local", role="local_model", location="local_model"))
        for event_id in ("one", "two"):
            event = self.f.make_attempt(view, event_id=event_id, actor_id="model.local", judge_kind="model")
            event["judge_model"] = event_id
            self.store.append(event, authorized_view=view)
        decision = self.f.make_decision(self.resolver, event_id="promote", tier="ai_judged",
                                        parents=["one", "two"], grade=2)
        decision["evidence_validation"]["support_method"] = "independent_model"
        with self.assertRaisesRegex(ValueError, "receipts"):
            self.store.append(decision, authorized_view=self.resolver)

        # Materialize a synthetic historical row admissible before the pilot.
        archived = self.store.events_path.read_bytes() + encoded(decision)
        self.store.events_path.write_bytes(archived)
        with self.assertRaisesRegex(ValueError, "receipts"):
            self.store.read_events()
        history = self.store.read_v1_archive(expected_log_sha256=digest(archived))
        self.assertEqual(history["provenance"], "legacy_unverified")
        self.assertIsNone(history["verified_judgment_type"])
        self.assertEqual(history["events"][-1], decision)
        self.assertEqual(self.store.events_path.read_bytes(), archived)
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.store.read_v1_archive(expected_log_sha256="f" * 64)
        with self.assertRaisesRegex(ValueError, "receipts"):
            self.store.append(self.attempt, authorized_view=self.view)

    def test_no_arbitration_without_proof_or_superseding_across_tiers(self):
        self.store.append(self.attempt, authorized_view=self.view)
        other = self.f.gate.build_view(self.f.authorize(actor="human.2"))
        for event_id, grade in (("agree", 3), ("disagree", 0)):
            attempt = self.f.make_attempt(other, event_id=event_id, actor_id="human.2", grade=grade)
            self.store.append(attempt, authorized_view=other)
        calibrated = self.f.make_decision(self.resolver, event_id="cal", tier="human_calibrated",
                                         parents=["first"])
        self.store.append(calibrated, authorized_view=self.resolver)
        forged = self.f.make_decision(self.resolver, event_id="gold", tier="gold",
                                     parents=["first", "disagree"], grade=2)
        with self.assertRaisesRegex(ValueError, "arbitrating"):
            self.store.append(forged, authorized_view=self.resolver)
        crossing = self.f.make_decision(self.resolver, event_id="cross", tier="gold",
                                       parents=["first", "agree"], supersedes="cal")
        with self.assertRaisesRegex(ValueError, "tier"):
            self.store.append(crossing, authorized_view=self.resolver)
        conflict = dict(crossing, event_id="dispute", tier=None, judgment_status="disputed",
                        supersedes=None, relevance_grade=None, reason_code="conflict",
                        rationale=None, evidence_quotes=[], evidence_offsets=[],
                        evidence_validation=dict(crossing["evidence_validation"], literal="not_checked",
                            context="not_checked", scope="not_checked", support="not_checked",
                            support_method="none"))
        with self.assertRaisesRegex(ValueError, "grade disagreement"):
            self.store.append(conflict, authorized_view=self.resolver)
