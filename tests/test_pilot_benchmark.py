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

    def test_masked_source_query_single_policy_and_critical_fact_leaks(self):
        a = next(r for r in pilot.cases("train") if r.stratum == "correction")
        b = next(r for r in pilot.cases("dev") if r.stratum == "negation")
        for field in ("query_template", "policy_template"):
            # Differing wrappers, slot names, query/policy pairing and punctuation cannot hide a copy.
            copied = a.facts[field].replace("{name}", "{other}").replace("。", "！")
            changed = replace(b, facts=dict(b.facts, **{field: copied}))
            with self.assertRaisesRegex(ValueError, "masked " + field.split("_")[0]):
                pilot._overlap({"a": (a,), "holdout": (changed,)})
        other = next(r for r in pilot.cases("dev") if r.stratum == "correction")
        variables = {**other.facts["variables"], **{k: a.facts["variables"][k] for k in ("old", "deadline")}}
        changed = replace(other, facts=dict(other.facts, variables=variables))
        with self.assertRaisesRegex(ValueError, "critical_fact|provision"):
            pilot._overlap({"a": (a,), "holdout": (changed,)})

    def test_family_crossing_is_fatal_even_with_different_text(self):
        a = pilot.cases("dev")[0]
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
            {"model_id": "not a valid adapter identifier"},
            {"candidates": [{"runner_sha256": "4" * 63 + "f"}]},
            {"candidates": [{"budgets": {"memory_mib": 64}}]},
            {"candidates": [{"timeout_seconds": True}]},
            {"candidates": [{"sampling": {"deterministic": 1}}]},
            {"candidates": [{"preflight_sha256": "f" * 64}]},
            {"candidates": [{"model_id": "different"}]},
        ):
            with self.assertRaises(ValueError):
                pilot.freeze(self.root, {**plan(), **edit})
            self.assertFalse(self.root.exists())

    def test_static_inventory_private_single_use_and_replay_tampering(self):
        config = {k: v for k, v in plan().items() if k != "model_id"}
        config["candidates"] = [{"model_id": "local.dev"}, {"model_id": "baseline"}]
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
        self.assertTrue(manifest["cross_split"]["train/dev"]["already_exposed_public_pair"])
        self.assertGreater(manifest["cross_split"]["train/dev"]["shared"]["topic_slot"], 0)
        for split, fingerprint in pilot._OPEN_ANCHORS.items():
            self.assertEqual(manifest["splits"][split]["anchor_sha256"], fingerprint)
            audit = manifest["cross_split"][split + "/holdout"]
            self.assertTrue(all(n == 0 for n in audit["shared"].values()))
            self.assertLess(max(audit["maxima_by_field"].values()), manifest["near_duplicate_limit"])
        self.assertEqual(len(inventory["counterclaim_sha256"]), 64)
        self.assertGreater(inventory["wording_audit"]["normalized_forms"], 0)
        self.assertNotIn('"rationale":', raw.decode())
        self.assertFalse('"body":"' in raw.decode())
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
        broken = (replace(rows[0], facts=dict(rows[0].facts, counterclaim={"fact": "forged"})), *rows[1:])
        with self.assertRaisesRegex(ValueError, "changed"):
            pilot.score_frozen(self.root, sha, broken, {}, {}, model_id="local.dev")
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
        self.assertIsNone(overall["counts"]["dispatched"])
        self.assertEqual(overall["counts"]["dispatch_unknown"], 9)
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

    def test_deadline_counterevidence_uses_the_fact_even_after_reordering(self):
        row = next(
            r for r in pilot.cases("train")
            if r.stratum == "effective_period" and r.anchor["expected"]["grade"] == 3
            and len(r.anchor["expected"]["evidence"]) == 2
            and r.facts["variables"]["deadline"] in r.anchor["expected"]["evidence"][0]["quote"]
        )
        correct, wrong = row.anchor["expected"]["evidence"]
        body = row.anchor["document"]["body"]
        trial = next(t for t in pilot.verifier_trials(row) if t.kind == "wrong_rationale")
        for flip in (False, True):
            expected = dict(row.anchor["expected"], evidence=[wrong, correct] if flip else [correct, wrong])
            case = replace(row, anchor=dict(row.anchor, expected=expected))
            for source, credit in ((correct, 1), (wrong, 0)):
                start = body.index(source["quote"])
                span = SimpleNamespace(
                    field="body", field_sha256=digest(body.encode()), start=start, end=start + len(source["quote"]),
                    paragraph=1 + len(re.findall(r"\r\n?|\n", body[:start])),
                )
                receipt = SimpleNamespace(verdict="contradicted", counterevidence=[span])
                report = pilot.score([case], {}, {(trial.trial_id, 0): receipt}, repeats=1, bootstrap=0)
                self.assertEqual(report["overall"]["metrics"]["counterevidence_recall"]["value"], credit)

    def test_publication_metadata_can_refute_a_filter_claim_but_absence_cannot(self):
        a = next(r for r in self.rows if r.stratum == "multi_filter" and not r.facts["active"])
        b = next(r for r in self.rows if r.stratum == "incomplete" and r.facts["active"])
        date = a.anchor["document"]["published_date"]
        point = SimpleNamespace(field="published_date", field_sha256=digest(date.encode()),
                                start=0, end=len(date), paragraph=None)
        receipt = SimpleNamespace(verdict="contradicted", counterevidence=(point,))
        verified = {(t.trial_id, 0): receipt for row in (a, b) for t in pilot.verifier_trials(row)
                    if t.kind == "wrong_rationale"}
        result = pilot.score([a, b], {}, verified, repeats=1, bootstrap=5)
        self.assertEqual(result["overall"]["counts"]["explicit_counterclaims"], 1)
        self.assertEqual(result["overall"]["counts"]["absence_counterclaims"], 1)
        self.assertEqual(result["overall"]["metrics"]["counterevidence_recall"]["value"], 1)
        point.paragraph = False
        self.assertEqual(pilot.score([a, b], {}, verified, repeats=1, bootstrap=0)
                         ["overall"]["metrics"]["counterevidence_recall"]["value"], 0)

    def test_only_complete_host_receipts_identify_dispatch(self):
        row = self.sample(2)
        first = row.anchor_id, 0
        second = row.anchor_id, 1
        outcomes = {first: "authorization_changed", second: "authorization_changed"}
        partial = pilot.score([row], outcomes, {}, repeats=2, bootstrap=10, dispatched={first: False})
        self.assertIsNone(partial["overall"]["counts"]["dispatched"])
        self.assertIsNone(partial["overall"]["metrics"]["structured_dispatched"]["value"])
        self.assertEqual(partial["overall"]["counts"]["confirmed_not_dispatched"], 1)
        self.assertEqual(partial["overall"]["counts"]["dispatch_unknown"], 1)
        flags = {(t.trial_id, r): r == 0 for t in pilot.verifier_trials(row) for r in range(2)}
        full = pilot.score([row], outcomes, {}, repeats=2, bootstrap=10,
                           dispatched={first: False, second: True}, verifier_dispatched=flags)
        self.assertEqual(full["overall"]["counts"]["dispatched"], 1)
        self.assertEqual(full["overall"]["counts"]["verifier_dispatched"], 3)
        self.assertEqual(full["overall"]["counts"]["verifier_technical"], 6)
        self.assertEqual(full["overall"]["metrics"]["structured_dispatched"]["value"], 0)
        with self.assertRaises(ValueError):
            pilot.score([row], outcomes, {}, dispatched={first: 1})
        with self.assertRaises(ValueError):
            pilot.score([row], outcomes, {}, verifier_dispatched={first: True})

    def test_safety_gate_requires_expected_abstentions_and_critical_reviews(self):
        judgments = {(r.anchor_id, 0): prediction(r.anchor["expected"]["grade"]) for r in self.rows}
        reviews = {(t.trial_id, 0): "supported" if t.expected_support else "contradicted"
                   for r in self.rows for t in pilot.verifier_trials(r)}
        clean = pilot.score(self.rows, judgments, reviews, repeats=1, bootstrap=0)
        self.assertTrue(clean["screen"]["checks"]["unsafe_answer"])
        self.assertTrue(clean["screen"]["checks"]["critical_reviews_complete"])
        self.assertTrue(clean["screen"]["checks"]["critical_wrong_supported"])
        self.assertFalse(clean["screen"]["checks"]["design"])  # The open bank cannot qualify.
        abstention = self.sample(None).anchor_id, 0
        critical = next(t for r in self.rows if r.stratum == "exception"
                        for t in pilot.verifier_trials(r) if t.kind == "wrong_grade")
        for failure in (prediction(0), "timeout"):
            observed = pilot.score(self.rows, {**judgments, abstention: failure}, reviews, repeats=1, bootstrap=0)
            self.assertFalse(observed["screen"]["checks"]["unsafe_answer"])
        for status in ("supported", "worker_failed", None):
            changed = {**reviews, (critical.trial_id, 0): status}
            observed = pilot.score(self.rows, judgments, changed, repeats=1, bootstrap=0)
            self.assertFalse(observed["screen"]["checks"]["critical_wrong_supported"])
            part = observed["screen"]["critical"]["exception"]
            self.assertEqual(part["planned"], part["valid"] + part["technical"])

    def test_null_denominators_distinguish_disputes_unavailable_and_true_zero(self):
        row = self.sample(None)
        summary = pilot.score([row], {}, {}, repeats=1, bootstrap=10)["overall"]
        for name in ("macro_f1", "f1_0", "precision_1", "recall_2", "verifier_disputed",
                     "natural_disputed", "critical_support_among_valid"):
            self.assertEqual(summary["metrics"][name]["denominator"], 0)
            self.assertIsNone(summary["metrics"][name]["value"])
            self.assertIsNone(summary["metrics"][name]["ci95"])
        row = next(r for r in self.rows if r.stratum == "negation")
        verdicts = {(t.trial_id, 0): "disputed" for t in pilot.verifier_trials(row)}
        summary = pilot.score([row], {}, verdicts, repeats=1, bootstrap=10)["overall"]
        self.assertEqual(summary["metrics"]["verifier_disputed"]["value"], 1)
        self.assertEqual(summary["metrics"]["wrong_supported"]["value"], 0)
        self.assertEqual(summary["metrics"]["critical_support_among_valid"]["value"], 0)
        self.assertIsNone(summary["metrics"]["critical_support_among_conclusive"]["value"])
        self.assertEqual(summary["counts"]["wrong_disputed"], 2)

    def test_terminal_separator_is_optional_but_full_proposition_is_required(self):
        rows = pilot.cases("train")
        single = next(r for r in rows if r.stratum == "negation" and r.facts["active"])
        multi = next(r for r in rows if r.stratum == "correction" and r.facts["active"]
                     and r.facts["counterclaim"]["body"].count("。") == 2)
        for row in (single, multi):
            line = row.facts["counterclaim"]["body"]
            proposition = line.rstrip("。").split("。")[-1]
            body = row.anchor["document"]["body"]
            trial = next(t for t in pilot.verifier_trials(row) if t.kind == "wrong_rationale")
            for text, expected in ((line, 1), (proposition + "。", 1), (proposition, 1),
                                   (proposition[:-1], 0), (proposition[1:], 0)):
                start = body.index(line) + line.index(text)
                point = SimpleNamespace(field="body", field_sha256=digest(body.encode()),
                                        start=start, end=start + len(text),
                                        paragraph=1 + len(re.findall(r"\r\n?|\n", body[:start])))
                receipt = SimpleNamespace(verdict="contradicted", counterevidence=[point])
                report = pilot.score([row], {}, {(trial.trial_id, 0): receipt}, repeats=1, bootstrap=0)
                self.assertEqual(report["overall"]["metrics"]["counterevidence_recall"]["value"], expected)
