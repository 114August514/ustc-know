"""Portable tests use fabricated predictions only. No sealed model trials."""
from dataclasses import asdict
from datetime import datetime
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib

from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.judgment import (
    benchmark, linear_worker, pilot_chain, pilot_eval, pilot_plan, train_local,
)
from ustc_know.evaluation.judgment.isolation import Limits, PilotFailure
from ustc_know.evaluation.judgment.pilot_inputs import _build_synthetic, TRIAL_ACTOR
from ustc_know.evaluation.judgment.runtime import WorkerSpec


def dummy_worker(name):
    return WorkerSpec(name, digest(b"test"), digest(b"runner"), digest(b"prompt"),
                      b"test", b"runner", "prompt")


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.clock = self.enterContext(patch(
            "ustc_know.evaluation.judgment.permissions._now",
            return_value=datetime.fromisoformat("2026-12-18T04:00:00Z")))
        self.times = dict(issued_at="2026-12-18T03:00:00Z", expires_at="2026-12-19T03:00:00Z")
        self.cases = benchmark.cases("dev")
        self.spec = dummy_worker("logit-pair")

    def test_training_rows_and_learner_do_not_use_holdout(self):
        records = benchmark.cases("train")
        with patch.object(benchmark, "open_holdout", side_effect=AssertionError):
            rating, claim, passages = train_local._examples([c.anchor for c in records[:8]], True)
        self.assertEqual(len(rating), 8)
        self.assertTrue(claim and passages)
        for row, _ in rating + claim + passages:
            self.assertFalse(set(row) & {"grade", "category", "split", "expected", "anchor_id"})
        head = train_local._fit([({"a":1.0}, "left"), ({"b":1.0}, "right")] * 4)
        self.assertEqual(linear_worker._predict(head, {"a":1.0})[0], "left")
        self.assertEqual(linear_worker._predict(head, {"b":1.0})[0], "right")

    def test_artifact_envelope_and_pin(self):
        valid = zlib.compress(b"{}")
        self.assertEqual(linear_worker.decode_model(valid), {})
        for broken in (valid + b"extra", valid[:-1], zlib.compress(b"x" * (5 * 1024 ** 2))):
            with self.assertRaises((ValueError, zlib.error)):
                linear_worker.decode_model(broken)
        with self.assertRaises(ValueError):
            train_local.pinned("fixture", valid, expected_model_sha256=digest(b"other"),
                               expected_runner_sha256=pilot_plan._hash(linear_worker.__file__),
                               expected_prompt_sha256=digest(train_local.INSTRUCTION.encode()))

    def test_preflight_rejects_mismatch_and_missing_verification(self):
        with patch.object(pilot_plan, "_hash", return_value="b" * 64):
            proof = dict(sources=dict.fromkeys(
                ["isolation.py", "runtime.py", "permissions.py", "pilot_faults.py"], "b" * 64),
                limits=asdict(Limits()), kind="synthetic-workers",
                preflight_version="pilot-faults-1", intervention_limit_ms=200,
                cases={k:dict(count=20,expected=v,max_elapsed_ms=1,max_intervention_ms=1)
                       for k,v in pilot_plan.FAULTS.items()})
            path = self.root / "proof"
            path.write_bytes(encoded(proof))
            self.assertEqual(pilot_plan.verify_preflight(path, digest(path.read_bytes())), proof)
            with self.assertRaises(ValueError):
                pilot_plan.verify_preflight(path, "f"*64)
            duplicate = b'{"kind":"other",' + encoded(proof)[1:]
            with self.assertRaisesRegex(ValueError, "duplicate"):
                pilot_plan.verify_preflight_bytes(duplicate, digest(duplicate))
            for key, bad in [("count", 19), ("max_elapsed_ms", 901), ("max_intervention_ms", 201)]:
                modified = copy.deepcopy(proof)
                modified["cases"]["cancel"][key] = bad
                path.write_bytes(encoded(modified))
                with self.assertRaises(ValueError):
                    pilot_plan.verify_preflight(path, digest(path.read_bytes()))

    def test_approved_receipt_bound_to_schedule_and_authorized_content(self):
        def response(_worker, _model, data, limits, stats, *args):
            self.assertEqual(set(json.loads(data)), {"protocol","instruction","query","document","rubric"})
            stats.dispatched = stats.reaped = True
            stats.scope_cpu_ms = stats.scope_peak_bytes = 1
            stats.cpu_ms = stats.max_rss_kib = stats.output_bytes = 1
            stats.startup_ms = .001
            stats.input_bytes = stats.written_bytes = len(data)
            return encoded({"schema_version":"judge-proposal-1", "status":"unjudged", "grade":None,
                            "confidence":None, "rationale":None, "reason_code":"insufficient", "evidence":[]})

        def inputs(i):
            return _build_synthetic(self.root / str(i), self.cases[i].anchor,
                                    [self.spec.model_id, TRIAL_ACTOR], **self.times)
        view = inputs(0).view(self.spec.model_id)
        with patch("ustc_know.evaluation.judgment.runtime.supervise", response):
            row = pilot_eval._observe(view, self.spec, "attempt")
        def check(v=view, r=row, name="attempt"):
            return pilot_eval._validate_observation(v, self.spec, name, r)
        self.assertEqual(check()[0].reason_code, "insufficient")
        with self.assertRaises(ValueError):
            check(name="different-position")
        with self.assertRaises((PermissionError, ValueError)):
            check(v=inputs(1).view(self.spec.model_id))
        for field in row["receipt"]:
            tampered = copy.deepcopy(row)
            tampered["receipt"][field] = "changed"
            with self.assertRaises(ValueError):
                check(r=tampered)
        for section, key in (("metrics","reaped"), ("metrics","dispatched"),
                             ("diagnostics","literal"), ("semantic","verdict")):
            tampered = copy.deepcopy(row)
            tampered[section][key] = False
            with self.assertRaises(ValueError):
                check(r=tampered)
        for field, value in (("input_bytes",0), ("output_bytes",-1), ("scope_peak_bytes",-1),
                             ("cpu_ms",-2), ("startup_ms",None), ("scope_cpu_ms",0)):
            with self.subTest(field=field):
                tampered = copy.deepcopy(row)
                tampered["metrics"][field] = value
                tampered["attempt_sha256"] = pilot_eval._attempt_sha(view, self.spec, "attempt", tampered)
                with self.assertRaises(ValueError):
                    check(r=tampered)
        tampered = copy.deepcopy(row)
        tampered["receipt"]["run_id"] = tampered["id"] = "replacement"
        with self.assertRaises(ValueError):
            check(r=tampered, name="replacement")

    def test_failure_counts_and_poisoned_worker_stop(self):
        view = _build_synthetic(self.root / "job", self.cases[0].anchor,
                                [self.spec.model_id], **self.times).view(self.spec.model_id)
        with patch("ustc_know.evaluation.judgment.runtime.supervise", side_effect=PilotFailure("timeout")):
            row = pilot_eval._observe(view, self.spec, "attempt")
        self.assertEqual(row["failure"], "timeout")
        self.assertNotIn("proposal", row)
        spoofed = dict(row, failure="supported")
        spoofed["attempt_sha256"] = pilot_eval._attempt_sha(view, self.spec, "attempt", spoofed)
        with self.assertRaises(ValueError):
            pilot_eval._validate_observation(view, self.spec, "attempt", spoofed)
        row["id"] = "other"
        with self.assertRaisesRegex(ValueError, "scheduled observation"):
            pilot_eval._validate_observation(view, self.spec, "other", row)
        with patch("ustc_know.evaluation.judgment.runtime.supervise", side_effect=PilotFailure("cleanup_failed")):
            with self.assertRaises(PilotFailure):
                pilot_eval._observe(view, self.spec, "attempt")

    def test_spoofed_synthetic_name_or_foreign_actor_never_creates_a_ledger(self):
        anchor = copy.deepcopy(self.cases[0].anchor)
        anchor["query"]["text"] += "未经登记"
        for value, actor in [(anchor, self.spec.model_id), (self.cases[0].anchor, "other")]:
            with self.assertRaises(PermissionError):
                _build_synthetic(self.root / "spoofed", value, [actor], **self.times)
            self.assertFalse((self.root / "spoofed").exists())

    def test_all_jobs_must_pass_validation_before_first_execution(self):
        data = _build_synthetic(self.root / "sample", self.cases[0].anchor,
                                [self.spec.model_id, "logit-fields"], **self.times)
        view = data.view(self.spec.model_id)
        job = ("one", view, self.spec, None)
        trace = self.root / "trace"
        with patch.object(pilot_chain, "execute", side_effect=AssertionError):
            for extra in (job, ("other", view, self.spec, None),
                          ("reuse", view, self.spec, "one"), ("orphan", view, self.spec, "absent"),
                          ("mismatch", data.view("logit-fields"), self.spec, "one")):
                with self.assertRaises(ValueError):
                    pilot_chain.append_runs(trace, data.gate, [job, extra], "batch")
                self.assertFalse(trace.exists())

    def test_invalid_output_never_counts_as_three_cross_reviews(self):
        from ustc_know.evaluation.judgment.adapter import AdapterIdentity, _abstention
        invalid = _abstention("invalid_output", AdapterIdentity("test", "c"*64),
                              validation_error="proposal_validation_failed")
        with patch.object(pilot_eval, "check_semantic_review", side_effect=AssertionError):
            for _ in range(3):
                self.assertEqual(pilot_eval._cross_review(None, None, None, None, invalid),
                                 ("invalid_output", False))

    def test_empty_verification_pins_cannot_trigger_execution(self):
        with patch.object(pilot_eval, "load_bundle", side_effect=AssertionError):
            for invalid in ("", False, "not-a-pin", None):
                with self.assertRaises(ValueError):
                    pilot_eval.evaluate(self.root, "a"*64, mode="replay", replay_pin=invalid)
                with self.assertRaises(ValueError):
                    pilot_eval.evaluate(self.root, "a"*64, mode="test", seal=invalid, credential={})
        with patch.object(pilot_eval, "load_bundle", return_value=(self.times, {})), \
                patch.object(pilot_eval, "_observe", side_effect=AssertionError), \
                patch.object(pilot_eval.benchmark_custody, "open_registered", side_effect=AssertionError):
            (self.root / "holdout").mkdir()
            (self.root / "holdout/report.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "report differs"):
                pilot_eval.evaluate(self.root, "a"*64, mode="replay", replay_pin="b"*64,
                                    seal="c"*64, credential={})

    def test_expired_or_almost_expired_plan_cannot_consume_a_slot(self):
        from datetime import timedelta, timezone
        now = datetime.now(timezone.utc)
        for remaining in (-1, 2, 900):
            end = now + timedelta(seconds=remaining)
            plan = dict(issued_at=(end - timedelta(days=7)).isoformat().replace("+00:00", "Z"),
                        expires_at=end.isoformat().replace("+00:00", "Z"))
            with patch.object(pilot_eval, "load_bundle", return_value=(plan, {})), \
                    patch.object(benchmark, "_read_manifest", return_value=encoded({"plan": plan})), \
                    patch.object(pilot_eval.benchmark_custody, "open_registered", side_effect=AssertionError):
                with self.assertRaises(ValueError):
                    pilot_eval.evaluate(self.root, "a"*64, mode="test", seal="b"*64, credential={})

    def test_null_report_with_matching_digest_cannot_consume_a_slot(self):
        holdout = self.root / "holdout"
        holdout.mkdir()
        with patch.object(pilot_eval, "load_bundle", return_value=(self.times, {})), \
                patch.object(pilot_eval.benchmark_custody, "open_registered", side_effect=AssertionError), \
                patch.object(pilot_eval.benchmark_custody, "verify_replay", side_effect=AssertionError), \
                patch.object(pilot_eval, "_observe", side_effect=AssertionError):
            for raw in (b"null", b"[]", b"false", b"{}"):
                (holdout / "report.json").write_bytes(raw)
                with self.assertRaisesRegex(ValueError, "invalid replay report"):
                    pilot_eval.evaluate(self.root, "a"*64, mode="replay",
                                        replay_pin=digest(raw), seal="b"*64, credential={})

    def test_immutable_smoke_replays_without_model_or_engine(self):
        def simulated(_worker, _model, data, limits, stats, *args):
            stats.dispatched = stats.reaped = True
            stats.cpu_ms = stats.max_rss_kib = stats.output_bytes = 1
            stats.scope_cpu_ms = stats.scope_peak_bytes = 1
            stats.startup_ms = .001
            stats.input_bytes = stats.written_bytes = len(data)
            body = json.loads(data)["document"]["fields"]["body"]
            return encoded(dict(schema_version="judge-proposal-1", status="judged",
                confidence=0.9, grade=3, rationale="生效的截止时间为2026年5月10日17:00。",
                reason_code="supported", evidence=[dict(
                    field="body", start=0, end=len(body), quote=body, role="time")]))

        specs = {}
        for name in ("multinomial-nb", "logit-pair"):
            spec = dummy_worker(name)
            specs[name] = WorkerSpec(name, digest(name.encode()), spec.runner_sha256,
                                     spec.prompt_sha256, name.encode(), spec.runner, spec.prompt)
        with patch.object(pilot_chain, "load_bundle", return_value=(self.times, specs)), \
                patch.object(pilot_chain, "_git_identity", return_value=("1"*40, False)), \
                patch("ustc_know.evaluation.ir._git_identity", return_value=("1"*40, False)):
            with patch("ustc_know.evaluation.judgment.runtime.supervise", simulated):
                recorded = pilot_chain.smoke(self.root, "f"*64)
            self.assertEqual(recorded["trace_events"], 2)
            self.assertEqual(recorded["tier"], "ai_single_judge")
            self.assertEqual(recorded["states"]["judged"], 1)
            self.assertNotEqual(recorded["original_qrels_sha256"], recorded["qrels_sha256"])
            with patch.object(pilot_chain, "execute", side_effect=AssertionError), \
                    patch.object(pilot_chain, "SQLiteRetrieval", side_effect=AssertionError):
                replay = pilot_chain.smoke(self.root, "f"*64, replay_pin=recorded["pins_sha256"])
                self.assertEqual(replay, recorded)
                with self.assertRaises(ValueError):
                    pilot_chain.smoke(self.root, "f"*64, replay_pin="0"*64)
                target = self.root / "integration" / "export" / "qrels.txt"
                target.write_text("")
                with self.assertRaises(ValueError):
                    pilot_chain.smoke(self.root, "f"*64, replay_pin=recorded["pins_sha256"])
