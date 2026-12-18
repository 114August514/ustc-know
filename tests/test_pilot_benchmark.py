"""Structural checks on the sealed batch. Scoring fixtures only use open examples."""
from collections import defaultdict
from dataclasses import replace
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ustc_know.corpus.snapshot import digest
from ustc_know.evaluation.judgment import benchmark as pilot
from ustc_know.evaluation.judgment.adapter import (
    AdapterIdentity, JudgeProposal, JudgeRequest, RUBRIC_V1, validate_proposal,
)
from ustc_know.evaluation.judgment.schema import validate_object
from ustc_know.knowledge.evidence import paragraphs


def plan():
    return {
        "model_id": "local.dev", "model_family": "fixture", "model_sha256": "1" * 64,
        "quantization": "none", "inference_version": "fixture-1", "prompt_sha256": "2" * 64,
        "verifier_sha256": "3" * 64, "runner_sha256": "4" * 64, "sampling": {"deterministic": True},
        "environment": "synthetic tests", "budgets": {"memory_mib": 32}, "timeout_seconds": 1,
        "retries": 0, "repeats": 3, "preflight_sha256": "5" * 64,
    }


def prediction(grade=None, reason="insufficient"):
    # Aggregate accounting unit tests only. Never dispatch these objects.
    return JudgeProposal(
        status="unjudged" if grade is None else "judged", grade=grade,
        confidence=None if grade is None else 0.5, rationale=None if grade is None else "synthetic",
        reason_code=reason if grade is None else "supported", evidence_quotes=(), evidence_offsets=(),
        model_id="local.dev", prompt_sha256="2" * 64, raw_response_sha256="9" * 64,
    )


def synthetic_request(row):
    body = row.anchor["document"]["body"]
    sha = digest(body.encode())
    spans = paragraphs({"body": body, "document_id": "test", "body_sha256": sha})
    return JudgeRequest("judge-adapter-1", "rubric-1", RUBRIC_V1, "a" * 64, {
        "query": row.anchor["query"],
        "document": {
            "fields": {"body": body}, "field_sha256": {"body": sha},
            "body_paragraphs": tuple({"start": p.start, "end": p.end, "paragraph": p.paragraph} for p in spans),
        },
    })


class PublicMaterialTests(unittest.TestCase):
    def test_no_holdout_import_and_no_family_in_training_features(self):
        with patch.dict(sys.modules, {"ustc_know.evaluation.judgment.benchmark_sealed": None}):
            train = pilot.training_examples()
            self.assertEqual(480, len(train))
            self.assertEqual(80, len(pilot.cases("dev")))
            self.assertEqual(train, pilot.training_examples())
            for row in train:
                self.assertEqual(set(row), {"query", "document", "grade", "reason_code"})
                self.assertEqual(set(row["query"]), {"text", "filters", "as_of"})
                self.assertEqual(set(row["document"]),
                                 {"title", "body", "source_name", "published_date", "body_completeness"})
            for name in ("holdout", "held_out", "test"):
                with self.assertRaises(ValueError):
                    pilot.cases(name)

    def test_open_trials_are_literal_valid_single_edits(self):
        identity = AdapterIdentity("fixture", "a" * 64)
        groups = defaultdict(list)
        for row in pilot.cases("dev"):
            validate_object(row.anchor, schema_name="synthetic-anchor-v1.schema.json")
            groups[row.group_id].append(row)
            trials = {t.kind: t for t in pilot.verifier_trials(row)}
            if row.answerability == "unknown":
                self.assertFalse(trials)
                continue
            self.assertEqual(set(trials), {"correct", "wrong_grade", "wrong_rationale"})
            correct = trials["correct"].payload
            for kind, trial in trials.items():
                self.assertEqual(trial.anchor_id, row.anchor_id)
                self.assertEqual(trial.expected_support, kind == "correct")
                proposal = validate_proposal(synthetic_request(row), trial.payload, identity)
                self.assertIsNone(proposal.validation_error)
                differences = {k for k, value in trial.payload.items() if correct[k] != value}
                self.assertEqual(differences, {"correct": set(), "wrong_grade": {"grade"},
                                               "wrong_rationale": {"rationale"}}[kind])
        self.assertEqual(len(groups), 40)
        for pair in groups.values():
            self.assertEqual(len(pair), 2)
            a, b = sorted(pair, key=lambda r: r.facts["active"])
            self.assertNotEqual(a.anchor_id, b.anchor_id)
            self.assertEqual(a.version_family, b.version_family)
            if a.stratum in ("negation", "exception"):
                self.assertEqual(a.anchor["expected"]["grade"], b.anchor["expected"]["grade"])
                self.assertEqual(a.wrong_rationale, b.anchor["expected"]["rationale"])
            elif a.stratum in ("multi_filter", "intersection", "effective_period"):
                self.assertEqual(a.anchor["document"], b.anchor["document"])
            elif a.stratum == "incomplete":
                self.assertEqual(a.anchor["document"]["body"], b.anchor["document"]["body"])
                self.assertEqual(a.answerability, "unknown")
                self.assertEqual(b.answerability, "partial")

    def test_family_crossing_is_fatal_even_with_different_text(self):
        a, b = pilot.cases("dev")[:2]
        for key in ("intent_family", "template_family", "version_family"):
            # Force just one family to cross.
            b = pilot.cases("train")[0]
            broken = replace(b, **{key: getattr(a, key)})
            with self.assertRaisesRegex(ValueError, key):
                pilot._overlap({"a": (a,), "b": (broken,)})


class SealTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "sealed"

    def test_reject_missing_and_ambiguous_preconditions(self):
        for edit in (
            {"model_sha256": "missing"}, {"preflight_sha256": None}, {"retries": 1}, {"repeats": True},
            {"timeout_seconds": float("inf")}, {"budgets": {}}, {"sampling": ""},
            {"candidates": []}, {"candidates": [plan(), plan()]},
            {"candidates": [dict(plan(), retries=1)]},
        ):
            with self.assertRaises(ValueError):
                pilot.freeze(self.root, {**plan(), **edit})
            self.assertFalse(self.root.exists())

    def test_static_inventory_private_single_use_and_replay_tampering(self):
        config = plan()
        config["candidates"] = [dict(config), dict(config, model_id="baseline")]
        sha = pilot.freeze(self.root, config)
        path = self.root / "manifest.json"
        raw = path.read_bytes()
        self.assertEqual(digest(raw), sha)
        self.assertFalse(self.root.stat().st_mode & 0o077)
        self.assertFalse(path.stat().st_mode & 0o077)
        manifest = json.loads(raw)
        inventory = manifest["splits"]["holdout"]
        self.assertEqual(inventory["groups"], 120)
        self.assertEqual(inventory["cases"], 240)
        self.assertEqual(list(inventory["groups_per_stratum"].values()), [15] * 8)
        self.assertGreaterEqual(min(inventory["references"].values()), 30)
        self.assertTrue(inventory["reused_documents"])
        self.assertTrue(all(v["families_shared"] == 0 for v in manifest["cross_split"].values()))
        self.assertNotIn('"rationale":', raw.decode())
        self.assertNotIn('"body":', raw.decode())
        with self.assertRaises(ValueError):
            pilot.open_holdout(self.root, "b" * 64)
        self.root.chmod(0o755)
        with self.assertRaises(PermissionError):
            pilot.open_holdout(self.root, sha)
        self.root.chmod(0o700)
        with patch.object(pilot, "SEED", 42):
            with self.assertRaisesRegex(ValueError, "changed"):
                pilot.open_holdout(self.root, sha)
        self.assertFalse((self.root / "consumed.json").exists())
        rows = pilot.open_holdout(self.root, sha)
        with self.assertRaises(FileExistsError):
            pilot.open_holdout(self.root, sha)
        self.assertEqual(len(rows), len({r.anchor_id for r in rows}))
        for name in ("group_id", "intent_family", "template_family", "version_family"):
            self.assertEqual(len({getattr(r, name) for r in rows}), 120)
        self.assertTrue({"table", "combining", "injection", "long", "title_conflict", "repeat", "same_day",
                         "double_negative_pair", "other_matter"}.issubset({tag for r in rows for tag in r.tags}))
        # No held-out predictions or inference here. Missing entries must remain failures.
        report = pilot.score_frozen(self.root, sha, rows, {}, {}, model_id="baseline")
        self.assertEqual(report["overall"]["counts"]["technical"], 720)
        self.assertFalse(report["screen"]["met"])
        self.assertEqual(report["design"]["anchor_sha256"], inventory["anchor_sha256"])
        with self.assertRaisesRegex(ValueError, "not registered"):
            pilot.score_frozen(self.root, sha, rows, {}, {}, model_id="other")
        with self.assertRaisesRegex(ValueError, "foreign model"):
            pilot.score_frozen(self.root, sha, rows, {(rows[0].anchor_id, 0): prediction(2)}, {}, model_id="baseline")
        wrong = (replace(rows[0], tags=()), *rows[1:])
        with self.assertRaisesRegex(ValueError, "changed"):
            pilot.score_frozen(self.root, sha, wrong, {}, {}, model_id="local.dev")
        path.write_bytes(raw + b" ")
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            pilot.score_frozen(self.root, sha, rows, {}, {}, model_id="local.dev")


class AnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = pilot.cases("dev")

    def sample(self, grade):
        return next(row for row in self.rows if row.anchor["expected"]["grade"] == grade)

    def test_denominators_and_failure_accounting(self):
        a, b, c = (self.sample(g) for g in (0, 2, None))
        judgments = {
            (a.anchor_id, 0): prediction(0), (a.anchor_id, 1): prediction(3), (a.anchor_id, 2): "timeout",
            (b.anchor_id, 0): prediction(2), (b.anchor_id, 2): prediction(),
            (c.anchor_id, 0): prediction(3), (c.anchor_id, 1): prediction(), (c.anchor_id, 2): "invalid_output",
        }
        natural = {
            (a.anchor_id, 0): "supported", (a.anchor_id, 1): "contradicted", (c.anchor_id, 0): "supported",
        }
        result = pilot.score((a, b, c), judgments, {}, natural=natural, bootstrap=40)
        overall = result["overall"]
        metrics = overall["metrics"]
        self.assertEqual(overall["counts"]["planned"], 9)
        self.assertEqual(overall["counts"]["dispatched"], 8)
        self.assertEqual(overall["failures"]["judge"], {"timeout": 1, "missing": 1, "invalid_output": 1})
        self.assertEqual(overall["counts"]["technical"], 3)
        self.assertEqual(overall["counts"]["abstained"], 2)
        self.assertEqual(metrics["structured_rate"]["value"], 6 / 9)
        self.assertEqual(metrics["coverage"]["value"], 3 / 6)
        self.assertEqual(metrics["macro_f1"]["value"], 0.5)
        self.assertEqual(metrics["mae"]["value"], 3 / 3)
        self.assertEqual(metrics["severe_error"]["value"], 1 / 3)
        self.assertEqual(metrics["unsafe_answer"]["value"], 1 / 3)
        self.assertEqual(metrics["judgment_flip"]["value"], 1)
        self.assertEqual(metrics["natural_correct_supported"]["value"], 1 / 2)
        self.assertEqual(metrics["natural_wrong_supported"]["value"], 0)
        self.assertEqual(metrics["natural_unsafe_supported"]["value"], 1)
        self.assertEqual(metrics["natural_review_coverage"]["value"], 3 / 4)
        self.assertEqual(overall["confusion"]["0"]["3"], 1)
        self.assertEqual(overall["confusion"]["2"]["abstained"], 1)
        self.assertEqual(overall["confusion"]["unjudged"]["technical"], 1)
        self.assertEqual(result["by_repeat"][1]["judge_failure/missing"], 1)
        self.assertFalse(result["screen"]["met"])
        self.assertNotIn(a.anchor_id, json.dumps(result))

    def test_explicit_counter_span_and_perturbations_are_distinct(self):
        row = next(r for r in self.rows if r.stratum == "negation")
        body = row.anchor["document"]["body"]
        trials = {t.kind: t for t in pilot.verifier_trials(row)}
        ids = {k: t.trial_id for k, t in trials.items()}
        quote = trials["wrong_rationale"].payload["evidence"][-1]
        span = SimpleNamespace(
            field="body", field_sha256=digest(body.encode()), start=quote["start"], end=quote["end"],
            paragraph=1 + len(re.findall(r"\r\n?|\n", body[:quote["start"]])),
        )
        bad = SimpleNamespace(**{**vars(span), "field_sha256": "0" * 64})
        results = {
            (ids["correct"], 0): "supported", (ids["correct"], 1): "supported",
            (ids["wrong_rationale"], 0): "supported",
            (ids["wrong_rationale"], 1): SimpleNamespace(verdict="contradicted", counterevidence=(span,)),
            (ids["wrong_rationale"], 2): SimpleNamespace(verdict="contradicted", counterevidence=(bad,)),
            **{(ids["wrong_grade"], r): "unknown" for r in range(3)},
        }
        totals = pilot.score([row], {}, results, bootstrap=30)["overall"]
        m = totals["metrics"]
        self.assertEqual(m["correct_supported"]["value"], 2 / 3)
        self.assertEqual(m["wrong_supported"]["value"], 1 / 6)
        self.assertEqual(m["group_wrong_supported"]["value"], 1)
        self.assertEqual(m["wrong_grade_supported"]["value"], 0)
        self.assertEqual(m["wrong_rationale_supported"]["value"], 1 / 3)
        self.assertEqual(m["verifier_unknown"]["value"], 3 / 9)
        self.assertEqual(m["counterevidence_recall"]["value"], 1 / 3)
        self.assertEqual(m["verifier_flip"]["value"], 2 / 3)
        self.assertIsNone(m["natural_correct_supported"]["value"])
        self.assertEqual(totals["failures"]["verifier"], {"missing": 1})

    def test_resampling_keeps_pairs_and_repetitions_together(self):
        rows = [r for r in self.rows if r.stratum == "exception"]
        judgments = {(r.anchor_id, k): prediction(3) for r in rows if r.facts["active"] for k in range(3)}
        result = pilot.score(rows, judgments, {}, bootstrap=100)
        self.assertEqual(result["overall"]["metrics"]["coverage"]["ci95"], [0.5, 0.5])
        self.assertEqual(result["overall"]["groups"], 5)
        self.assertEqual(result["overall"]["counts"]["planned"], 30)
        self.assertEqual(result, pilot.score(rows, judgments, {}, bootstrap=100))
        self.assertFalse(result["design"]["independence_established"])

    def test_reject_foreign_attempts_bad_repeats_or_raw_error_strings(self):
        row = self.rows[0]
        for judgments in (
            {("alien", 0): "timeout"}, {(row.anchor_id, False): "timeout"}, {(row.anchor_id, 3): "timeout"},
            {(row.anchor_id, 1): "raw exception text"}, {(row.anchor_id, 0): prediction(True)},
        ):
            with self.assertRaises(ValueError):
                pilot.score([row], judgments, {}, bootstrap=0)
        with self.assertRaises(ValueError):
            pilot.score([row], {}, {("alien", 0): "unknown"})
        with self.assertRaises(ValueError):
            pilot.score([row], {}, {}, natural={(row.anchor_id, 0): "supported"})
        with self.assertRaises(ValueError):
            pilot.score([row, row], {}, {})
