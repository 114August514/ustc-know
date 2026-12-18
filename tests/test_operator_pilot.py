"""Hermetic admission fixtures. No usable model, approval or real material is produced."""
from contextlib import redirect_stderr
from copy import deepcopy
from collections import Counter
from dataclasses import asdict, replace
from functools import lru_cache
from datetime import datetime
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.judgment import operator_pilot as pilot, runtime
from ustc_know.evaluation.judgment.pilot_inputs import _build_synthetic
from ustc_know.evaluation.judgment.pilot_chain import _smoke_anchor
from ustc_know.evaluation.judgment.pilot_metrics import paired_comparison, resources

ID = "logit-pair"
START = "2026-12-18T01:00:00Z"
NOW = "2026-12-18T02:00:00Z"
END = "2026-12-18T03:00:00Z"


@lru_cache(maxsize=1)
def fixture_scores():
    # Exercise the actual scoring and screen schemas with copies of OPEN
    # examples only. No sealed case or trained worker is read or created.
    rows = []
    predictions, trials, natural = {}, {}, {}
    for copy in range(3):
        for case in pilot.benchmark.cases("dev"):
            row = replace(case, group_id=f"{case.group_id}-{copy}",
                          anchor=dict(case.anchor, anchor_id=f"{case.anchor_id}-{copy}"))
            rows.append(row)
            expected = row.anchor["expected"]
            for r in range(3):
                key = (row.anchor_id, r)
                predictions[key] = runtime.JudgeProposal(
                    expected["status"], expected["grade"], None, None, expected["reason_code"],
                    (), (), ID, "1"*64, "2"*64)
                if expected["grade"] is not None:
                    natural[key] = "supported"
                for trial in pilot.benchmark.verifier_trials(row):
                    trials[trial.trial_id, r] = "supported" if trial.expected_support else "contradicted"
    score = pilot.benchmark_metrics.score(rows, predictions, trials, natural=natural,
        dispatched=dict.fromkeys(predictions, True), verifier_dispatched=dict.fromkeys(trials, True))
    inventory = dict(cases=len(rows), groups=120, groups_per_stratum=dict.fromkeys(pilot.benchmark.STRATA, 15),
                     assignment_sha256="6"*64,
                     references=dict(Counter(str(c.anchor["expected"]["grade"]).replace("None", "unjudged")
                                             for c in rows)), verifier_inputs=len(trials)//3,
                     anchor_sha256=score["design"]["anchor_sha256"])
    baseline = deepcopy(score)
    baseline["design"].update(manifest_sha256=None, model_id=ID)
    paired = paired_comparison(rows, dict.fromkeys(pilot.train_local.VARIANTS, predictions), 3)
    measured = resources([dict(elapsed_ms=10, scope_cpu_ms=1, scope_peak_bytes=1024,
                               input_bytes=100, output_bytes=200, dispatched=True, reaped=True)] * len(predictions))
    return inventory, paired, dict(scores=baseline, corroborated=score, resources=measured)


class OperatorPilotTests(unittest.TestCase):
    def put(self, path, value):
        path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        raw = value if isinstance(value, bytes) else encoded(value)
        path.write_bytes(raw)
        path.chmod(0o600)
        return digest(raw)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.experiment = self.root / "experiment"
        self.inputs = self.root / "inputs"
        self.inputs.mkdir(mode=0o700)
        self.output = self.root / "private-output"
        self.approval = self.root / "operator.json"
        self.claim_home = self.root / "custodian"
        self.enterContext(patch.dict(os.environ, {"XDG_STATE_HOME":str(self.claim_home)}))
        self.clock = self.enterContext(patch.object(pilot.permissions, "_now",
                                                     return_value=datetime.fromisoformat(NOW)))
        self.supervisor = self.enterContext(patch.object(runtime, "supervise", side_effect=self.simulate))
        env = {"test-fixture": "no-device"}
        code = {"fixture": "unrunnable", "semantic.py": "a"*64, "semantic_rules.py": "b"*64}
        self.enterContext(patch.object(pilot.pilot_plan, "_code", return_value=code))
        self.enterContext(patch.object(pilot.pilot_plan, "_revision", return_value="7"*40))
        self.enterContext(patch.object(pilot.pilot_plan, "_environment", return_value=env))
        self.enterContext(patch.object(pilot.pilot_plan, "_hash", side_effect=lambda p: digest(p.name.encode())))
        inputs = _build_synthetic(self.root / "fixture", _smoke_anchor(), [ID], issued_at=START, expires_at=END)
        self.ledger = inputs.gate.ledger_path
        self.grant = json.loads(self.ledger.read_bytes())["grants"][0]
        self.snap = self.inputs / inputs.snapshot.name
        for name in ("manifest.json", "documents.jsonl"):
            self.put(self.snap / name, (inputs.snapshot / name).read_bytes())
        for name in ("queries.jsonl", "qrels.txt", "metadata.json"):
            self.put(self.inputs / name, (self.root / "fixture" / name).read_bytes())
        self.paths = dict(experiment=self.experiment, inputs=self.inputs, ledger=self.ledger, output=self.output)

        # No coefficients, decision rule or host executable is stored in this fixture.
        inert = zlib.compress(encoded(dict(version="synthetic-linear-1", variant=ID,
                              instruction=pilot.train_local.INSTRUCTION, training_sha256="b"*64,
                              **pilot.train_local.design(ID))))
        runner = digest(Path(pilot.linear_worker.__file__).read_bytes())
        code["linear_worker.py"] = runner
        prompt = digest(pilot.train_local.INSTRUCTION.encode())
        spec = pilot.train_local.pinned(ID, inert, expected_model_sha256=digest(inert),
                                        expected_runner_sha256=runner, expected_prompt_sha256=prompt)
        self.model = self.experiment / (ID + ".zlib")
        self.put(self.model, inert)
        budgets = asdict(pilot.Limits())
        self.flight = dict(kind="synthetic-workers", preflight_version="pilot-faults-1",
                           sources={name: digest(name.encode()) for name in (
                               "runtime.py", "permissions.py", "isolation.py", "pilot_faults.py")},
                           limits=budgets, intervention_limit_ms=200,
                           cases={k: dict(count=20, expected=v, max_elapsed_ms=25, max_intervention_ms=15)
                                  for k, v in pilot.pilot_plan.FAULTS.items()})
        self.plan = dict(version=pilot.pilot_plan.VERSION, synthetic_only=True, code=code, environment=env,
                         schedule=pilot.pilot_plan._schedule(), code_revision="7"*40,
                         primary_comparison="logit-pair minus logit-fields",
                         secondary_comparison="logit-conditions minus logit-pair",
                         budgets=budgets, repeats=3, retries=0, timeout_seconds=budgets["wall_ms"]/1000,
                         issued_at="2026-12-18T00:00:00Z", expires_at=END, runner_sha256=runner,
                         verifier_sha256=digest(encoded([code["semantic.py"], code["semantic_rules.py"]])),
                         candidates=[dict(model_id=name,
                                          model_family="multinomial NB" if name == "multinomial-nb" else "softmax",
                                          model_sha256=digest(inert) if name == ID else digest(name.encode()),
                                          model_bytes=len(inert), prompt_sha256=prompt, training_sha256="b"*64,
                                          config_sha256=spec.config_sha256 if name == ID else pilot.configuration_digest(
                                              name, digest(name.encode()), runner, prompt, pilot.Limits()),
                                          quantization="fixture",
                                          sampling="fixture", inference_version=pilot.pilot_plan.VERSION)
                                     for name in pilot.train_local.VARIANTS])
        inventory, paired, scores = deepcopy(fixture_scores())
        self.seal = dict(version=pilot.benchmark.VERSION, frozen_at="2026-12-18T00:10:00+00:00",
                         seed=pilot.benchmark.SEED, rubric_sha256=digest(encoded(pilot._RUBRIC_V1)),
                         synthetic_only=True, bootstrap=pilot.benchmark_metrics.BOOTSTRAP,
                         screen=pilot.benchmark_metrics.SCREEN, splits={"holdout": inventory})
        self.report = dict(kind="synthetic-only", repeats=3, observations_sha256="c"*64, paired=paired,
                           model_results={name: {} for name in pilot.train_local.VARIANTS})
        self.report["model_results"][ID] = scores
        self.auth = dict(version=pilot.VERSION, purpose=pilot._PURPOSE, approval_id="fixture-once",
                         approved_by="mock-reviewer", privacy_review_id="test-only",
                         applicability_review_id="test-only", grant=self.grant, model_id=ID,
                         paths={k: str(v) for k, v in self.paths.items()}, not_before=START,
                         expires_at=END, retain_until=END, permission_sha256=inputs.permission_sha256,
                         operator_sha256=digest(Path(pilot.__file__).read_bytes()),
                         model_sha256=spec.model_sha256, prompt_sha256=spec.prompt_sha256,
                         runner_sha256=runner, config_sha256=spec.config_sha256)
        self.bind()

    def bind(self):
        self.plan["preflight_sha256"] = self.put(self.experiment / "preflight.json", self.flight)
        self.auth["plan_sha256"] = self.put(self.experiment / "plan.json", self.plan)
        self.seal["plan"] = self.plan
        self.auth["seal_sha256"] = self.put(self.experiment / "seal" / "manifest.json", self.seal)
        self.auth["consumption_sha256"] = self.put(self.experiment / "seal" / "consumed.json", dict(
            consumed_at="2026-12-18T00:20:00+00:00", manifest_sha256=self.auth["seal_sha256"]))
        self.report.update(plan_sha256=self.auth["plan_sha256"], manifest_sha256=self.auth["seal_sha256"])
        inventory = self.seal["splits"]["holdout"]
        identity = dict(version=self.seal["version"], anchor_sha256=inventory["anchor_sha256"],
                        assignment_sha256=inventory["assignment_sha256"])
        self.report["custody"] = dict(protocol="pilot-custody-1", holdout_sha256=digest(encoded(identity)),
            seal_sha256=self.auth["seal_sha256"], plan_sha256=self.auth["plan_sha256"],
            registration_sha256="1"*64, claim_sha256="2"*64, consumption_sha256="3"*64,
            marker_sha256=self.auth["consumption_sha256"])
        self.report["model_results"][ID]["scores"]["design"]["manifest_sha256"] = self.auth["seal_sha256"]
        self.bind_report()

    def bind_report(self):
        self.auth["report_sha256"] = self.put(self.experiment / "holdout" / "report.json", self.report)
        self.replay = dict(version="pilot-replay-1", report_sha256=self.auth["report_sha256"],
            plan_sha256=self.auth["plan_sha256"], seal_sha256=self.auth["seal_sha256"],
            observations_sha256=self.report["observations_sha256"], custody=self.report["custody"])
        self.auth["replay_sha256"] = self.put(self.experiment / "holdout" / "replay.json", self.replay)
        self.pin = self.put(self.approval, self.auth)

    def simulate(self, runner, model, data, limits, metrics, start, check, authorize_write):
        with authorize_write():
            check()
            task = json.loads(data)
            self.assertEqual(set(task), {"protocol", "rubric", "instruction", "query", "document"})
            self.assertNotIn("fixture-once", data.decode())
            self.assertNotIn(self.grant["document_id"], data.decode())
            body = task["document"]["fields"]["body"]
        response = encoded(dict(schema_version="judge-proposal-1", status="judged", grade=3,
                            reason_code="supported", confidence=0.9, rationale=body,
                            evidence=[dict(field="body", start=0, end=len(body), quote=body, role="time")]))
        metrics.startup_ms, metrics.cpu_ms, metrics.scope_cpu_ms = 0.001, 0.01, 0.02
        metrics.max_rss_kib, metrics.scope_peak_bytes = 1, 2048
        metrics.input_bytes = metrics.written_bytes = len(data)
        metrics.output_bytes = len(response)
        metrics.dispatched = metrics.reaped = True
        return response

    def invoke(self):
        return pilot.run(approval=self.approval, approval_sha256=self.pin, **self.paths)

    def closed_before_material(self):
        with (patch.object(pilot, "_view", side_effect=AssertionError("material opened")),
              patch.object(pilot, "_worker", side_effect=AssertionError("model opened")),
              self.assertRaises((ValueError, PermissionError, KeyError, FileNotFoundError))):
            self.invoke()
        self.supervisor.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_single_private_trace_and_export_without_a_grant_write_or_retry(self):
        original = self.ledger.read_bytes()
        with patch.object(pilot.permissions, "write_permission_ledger", side_effect=AssertionError("grant write")):
            pin = self.invoke()
        self.assertEqual(digest((self.output / "receipt.json").read_bytes()), pin)
        receipt = json.loads((self.output / "receipt.json").read_bytes())
        self.assertEqual(receipt["replay_sha256"], self.auth["replay_sha256"])
        self.assertEqual(receipt["schedule_sha256"], digest((self.output / "trace/schedule.json").read_bytes()))
        metrics = self.output / "trace" / (self.auth["approval_id"] + ".metrics.json")
        self.assertEqual(receipt["metrics_sha256"], digest(metrics.read_bytes()))
        self.assertEqual(json.loads(metrics.read_bytes())["receipt_sha256"],
                         receipt["batch"]["runs"][0]["receipt_sha256"])
        self.assertEqual(len((self.output / "trace" / "trace.jsonl").read_bytes().splitlines()), 1)
        manifest = json.loads((self.output / "export" / "manifest.json").read_bytes())
        self.assertEqual(manifest["judgment_type"], "ai_single_judge")
        self.assertEqual(manifest["run_count"], 1)
        self.assertTrue(receipt["batch"]["require_support"])
        self.assertEqual(manifest["pair_counts"]["unjudged"], 1)
        self.assertEqual((self.output / "export" / "qrels.txt").read_bytes(), b"")
        self.assertEqual(self.ledger.read_bytes(), original)
        with self.assertRaises(PermissionError):
            self.invoke()
        self.supervisor.assert_called_once()

    def test_an_external_pin_and_exact_explicit_scope_are_required(self):
        self.pin = "0" * 64
        self.closed_before_material()
        original = deepcopy(self.auth)
        for changes in (dict(operator_sha256="1"*64), dict(purpose="public"),
                        dict(approved_by=ID), dict(privacy_review_id=""), dict(applicability_review_id=""),
                        dict(expires_at=NOW), dict(not_before=END), dict(retain_until=NOW),
                        dict(model_sha256="9"*64), dict(prompt_sha256="9"*64), dict(config_sha256="9"*64),
                        dict(runner_sha256="9"*64), dict(permission_sha256="9"*64), dict(force=True),
                        dict(grant=dict(self.grant, execution_location="remote_model")),
                        dict(grant=dict(self.grant, actor_id="other")),
                        dict(grant=dict(self.grant, fields=["body", "title"])),
                        dict(grant=dict(self.grant, document_id="0"*16))):
            with self.subTest(field=next(iter(changes))):
                self.pin = self.put(self.approval, dict(original, **changes))
                self.closed_before_material()
        self.approval.unlink()
        self.closed_before_material()

    def test_both_screen_paths_must_pass_with_actual_complete_measurements(self):
        original = deepcopy(self.report)
        edits = [
            (("screen", "met"), False), (("screen", "met"), 1),
            (("screen", "checks", "critical_reviews_complete"), False),
            (("screen", "critical", "negation", "conclusive"), 0),
            (("screen", "critical", "exception", "supported"), 1),
            (("screen", "thresholds", "coverage_min"), 0),
            (("design", "source"), "dev"), (("design", "anchor_sha256"), "0"*64),
            (("overall", "counts", "technical"), 1), (("overall", "counts", "verifier_technical"), 1),
            (("overall", "counts", "natural_technical"), 1), (("overall", "counts", "dispatched"), 719),
            (("overall", "counts", "unsafe"), 1), (("overall", "counts", "critical_wrong_valid"), 0),
            (("overall", "counts", "correct_supported"), 1),
            (("overall", "metrics", "coverage", "denominator"), 0),
            (("overall", "metrics", "macro_f1", "value"), 0.2),
            (("overall", "confusion", "unjudged", "3"), 1),
        ]
        for method in ("scores", "corroborated"):
            for keys, value in edits:
                with self.subTest(method=method, field=keys):
                    self.report = deepcopy(original)
                    row = self.report["model_results"][ID][method]
                    for key in keys[:-1]:
                        row = row[key]
                    row[keys[-1]] = value
                    self.bind_report()
                    self.closed_before_material()

    def test_plan_seal_consumption_and_scoring_evidence_cannot_be_swapped(self):
        for relative in ("plan.json", "preflight.json", "seal/manifest.json",
                         "seal/consumed.json", "holdout/report.json", "holdout/replay.json"):
            path = self.experiment / relative
            original = path.read_bytes()
            self.put(path, original + b"\n")
            with self.subTest(path=relative):
                self.closed_before_material()
            self.put(path, original)
        for change in (dict(plan_sha256="2" * 64), dict(manifest_sha256=None), dict(repeats=1)):
            with self.subTest(field=next(iter(change))):
                original = self.report
                self.report = dict(original, **change)
                self.bind_report()
                self.closed_before_material()
                self.report = original
        self.report["model_results"][ID]["scores"]["design"]["model_id"] = "another"
        self.bind_report()
        self.closed_before_material()

    def test_replay_links_the_report_to_the_original_custodian_and_all_observations(self):
        path = self.experiment / "holdout" / "replay.json"
        for key in self.replay:
            with self.subTest(field=key):
                self.auth["replay_sha256"] = self.put(path, dict(self.replay, **{key: "9"*64}))
                self.pin = self.put(self.approval, self.auth)
                self.closed_before_material()
        path.unlink()
        self.closed_before_material()
        original = deepcopy(self.report["custody"])
        for key in original:
            with self.subTest(custody=key):
                # Both artifacts are edited together. The approval still
                # pins the original seal, plan and local consumption marker.
                self.report["custody"] = dict(original, **{key: ""})
                self.bind_report()
                self.closed_before_material()

    def test_unregistered_comparison_profile_or_partial_measurements_cannot_qualify(self):
        original = deepcopy(self.report)
        for key in ("dispatched", "accounted", "reaped", "p99_ms", "peak_scope_bytes", "max_output_bytes"):
            with self.subTest(key=key):
                self.report = deepcopy(original)
                self.report["model_results"][ID]["resources"][key] = 0
                self.bind_report()
                self.closed_before_material()
        self.report = original
        original_plan = deepcopy(self.plan)
        for field, value in (("code_revision", "8"*40), ("schedule", dict(self.plan["schedule"], retries=1)),
                             ("primary_comparison", "logit-pair minus logit-lexical"),
                             ("secondary_comparison", "logit-pair minus logit-fields")):
            with self.subTest(field=field):
                self.plan = dict(original_plan, **{field: value})
                self.bind()
                self.closed_before_material()
        self.plan = original_plan
        self.plan["candidates"][1]["model_sha256"] = self.plan["candidates"][0]["model_sha256"]
        self.bind()
        self.closed_before_material()

    def test_unmeasured_supervision_never_produces_a_judgment(self):
        def unmeasured(*args):
            result = self.simulate(*args)
            args[4].scope_peak_bytes = None
            return result

        self.supervisor.side_effect = unmeasured
        with self.assertRaisesRegex(ValueError, "unconfirmed"):
            self.invoke()
        self.assertTrue((self.output / "trace" / "schedule.json").is_file())
        self.assertFalse((self.output / "trace" / "trace.jsonl").exists())
        self.assertFalse((self.output / "export").exists())
        self.assertFalse((self.output / "receipt.json").exists())

    def test_real_preflight_validator_rejects_inadequate_fault_evidence(self):
        self.flight["cases"]["revoke"]["count"] = 19
        self.bind()
        self.closed_before_material()
        self.flight["cases"]["revoke"]["count"] = 20
        self.plan["environment"] = {"different": "host"}
        self.bind()
        self.closed_before_material()

    def test_missing_changed_and_expiring_grants_precede_any_material_read(self):
        self.clock.return_value = datetime.fromisoformat("2026-12-18T02:59:59.500Z")
        self.closed_before_material()
        self.clock.return_value = datetime.fromisoformat(NOW)
        payload = json.loads(self.ledger.read_bytes())
        payload.update(revision=2, revocations=[dict(grant_id=self.grant["grant_id"], sequence=2,
                                                      revoked_at=NOW, reason_code="revoked")])
        self.auth["permission_sha256"] = pilot.permissions.write_permission_ledger(self.ledger, payload)
        self.pin = self.put(self.approval, self.auth)
        self.closed_before_material()
        self.ledger.unlink()
        self.closed_before_material()
        self.assertFalse(self.ledger.exists())

    def test_reject_larger_snapshot_before_touching_query_or_document(self):
        path = self.snap / "manifest.json"
        self.put(path, dict(json.loads(path.read_bytes()), document_count=2, kind="full"))
        original = pilot._read

        def read_metadata_only(path, *args, **kwargs):
            if path.suffix == ".jsonl" or path == self.model:
                self.fail("a wider snapshot must be rejected at the manifest")
            return original(path, *args, **kwargs)

        with patch.object(pilot, "_read", side_effect=read_metadata_only), self.assertRaises(PermissionError):
            self.invoke()
        self.supervisor.assert_not_called()

    def test_even_a_bound_held_out_query_cannot_enter_the_operator_path(self):
        path = self.inputs / "queries.jsonl"
        query = dict(json.loads(path.read_bytes()), split="held_out")
        metadata = self.inputs / "metadata.json"
        meta = dict(json.loads(metadata.read_bytes()), queries_sha256=self.put(path, query))
        self.put(metadata, meta)
        manifest = json.loads((self.snap / "manifest.json").read_bytes())
        self.grant.update(query_sha256=pilot.permissions.query_fingerprint(query),
                          manifest_sha256=pilot.permissions.evaluation_manifest_sha256(manifest, meta))
        fixture = dict(json.loads(self.ledger.read_bytes()), grants=[self.grant])
        self.ledger = self.ledger.parent / "held-out.json"
        self.paths["ledger"] = self.ledger
        self.auth["paths"]["ledger"] = str(self.ledger)
        self.auth["permission_sha256"] = pilot.permissions.write_permission_ledger(self.ledger, fixture)
        self.pin = self.put(self.approval, self.auth)
        with patch.object(pilot, "_worker", side_effect=AssertionError("unexpected model")), self.assertRaises(PermissionError):
            self.invoke()
        self.supervisor.assert_not_called()

    def test_two_rows_under_a_single_document_manifest_cannot_be_loaded(self):
        path = self.snap / "documents.jsonl"
        self.put(path, path.read_bytes() + b'{"second":"unapproved"}\n')
        with (patch.object(pilot.permissions.EvaluationPermissionGate, "from_single_pair_bytes",
                           side_effect=AssertionError("must not verify a larger corpus")),
              self.assertRaises(PermissionError)):
            self.invoke()
        self.supervisor.assert_not_called()

    def test_approval_path_is_checked_before_opening_material(self):
        for source in (self.inputs / "queries.jsonl", self.snap / "documents.jsonl", self.ledger,
                       self.experiment / "plan.json"):
            with self.subTest(name=source.name), patch.object(
                    pilot, "_private_fd", side_effect=AssertionError("unapproved read")):
                with self.assertRaises(PermissionError):
                    pilot.run(approval=source, approval_sha256="0" * 64, **self.paths)
        self.supervisor.assert_not_called()

    def test_moving_output_never_renews_approval(self):
        self.invoke()
        self.output.rename(self.root / "archived")
        with self.assertRaises(PermissionError):
            self.invoke()
        self.supervisor.assert_called_once()
        self.assertFalse(self.output.exists())

    def test_expiry_while_opening_query_or_document_precedes_read(self):
        for source in (self.inputs / "queries.jsonl", self.snap / "documents.jsonl"):
            with self.subTest(name=source.name):
                original = pilot._private_fd
                def expire(path, flags):
                    fd = original(path, flags)
                    if path == source:
                        self.clock.return_value = datetime.fromisoformat(END)
                    return fd
                with patch.object(pilot, "_private_fd", side_effect=expire), \
                        patch.object(pilot.permissions, "_loads", wraps=pilot.permissions._loads) as parse, \
                        self.assertRaises(PermissionError):
                    self.invoke()
                self.assertNotIn(source.read_bytes(), [c.args[0] for c in parse.call_args_list])
                self.output.rename(self.root / ("blocked-" + source.name))
                self.clock.return_value = datetime.fromisoformat(NOW)
                self.auth["approval_id"] += "-next"
                self.pin = self.put(self.approval, self.auth)
        self.supervisor.assert_not_called()

    def test_model_substitution_does_not_start_a_worker(self):
        self.put(self.model, b"replaced")
        with self.assertRaises(PermissionError):
            self.invoke()
        self.supervisor.assert_not_called()
        self.assertEqual(list(self.output.iterdir()), [])

    def test_changed_schedule_or_measurements_cannot_be_certified(self):
        from ustc_know.evaluation.judgment.provenance import PilotStore
        original = PilotStore.export
        def changed(store, *args, **kwargs):
            result = original(store, *args, **kwargs)
            (self.output / "trace/schedule.json").write_bytes(b"[]")
            return result
        with patch.object(PilotStore, "export", changed), self.assertRaises(PermissionError):
            self.invoke()
        self.assertFalse((self.output / "receipt.json").exists())

    def test_clock_rollback_before_receipt_is_not_authorized(self):
        from ustc_know.evaluation.judgment.provenance import PilotStore
        original = PilotStore.export
        def rollback(store, *args, **kwargs):
            result = original(store, *args, **kwargs)
            self.clock.return_value = datetime.fromisoformat("2026-12-18T01:30:00Z")
            return result
        self.auth["not_before"] = "2026-12-18T01:45:00Z"
        self.pin = self.put(self.approval, self.auth)
        with patch.object(PilotStore, "export", rollback), self.assertRaises(PermissionError):
            self.invoke()
        self.assertFalse((self.output / "receipt.json").exists())

    def test_expiry_keeps_the_reservation_but_no_observation_or_export(self):
        def late(*args):
            data = self.simulate(*args)
            self.clock.return_value = datetime.fromisoformat(END)
            return data

        self.supervisor.side_effect = late
        with self.assertRaises(runtime.PilotFailure):
            self.invoke()
        self.assertTrue((self.output / "trace" / "schedule.json").is_file())
        for path in ("trace/trace.jsonl", "trace/proposals", "export", "receipt.json"):
            self.assertFalse((self.output / path).exists())

    def test_cli_failure_is_redacted(self):
        argv = ["operator_pilot", "--approval", str(self.approval), "--approval-sha256", "0"*64]
        for name, path in self.paths.items():
            argv += ["--" + name, str(path)]
        err = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stderr(err), self.assertRaises(SystemExit) as failure:
            pilot.main()
        self.assertEqual(failure.exception.code, 2)
        self.assertNotIn(str(self.root), err.getvalue())
        self.assertNotIn(self.grant["document_id"], err.getvalue())
        self.supervisor.assert_not_called()
