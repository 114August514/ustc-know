"""Public arithmetic for the retired 2026-12-18 report. Never opens a bank or model."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import unittest


BASE = Path(__file__).resolve().parents[1] / "docs/phase2"
STUDY = json.loads((BASE / "study.json").read_bytes())
GRADES = ("0", "1", "2", "3")


class PhaseTwoReportTests(unittest.TestCase):
    def ratio(self, item, n, d):
        self.assertEqual(item["d"], d)
        self.assertAlmostEqual(item["n"], n, places=12)
        if d:
            self.assertAlmostEqual(item["value"], n / d, places=12)
        else:
            self.assertIsNone(item["value"])

    def test_public_aggregate_identity_and_ratios(self):
        data = (BASE / "study.json").read_bytes()
        self.assertEqual(sha256(data).hexdigest(),
                         "b37bb4eec449d79f5d057e6e8352c368697a20644f75c615a8cdc7a968291aeb")
        # Detect partial edits even in metrics outside the main comparison.
        def inspect(value):
            if isinstance(value, list):
                for v in value:
                    inspect(v)
            elif isinstance(value, dict):
                if {"n", "d", "value"} <= value.keys():
                    self.ratio(value, value["n"], value["d"])
                for v in value.values():
                    inspect(v)
        inspect(STUDY)

    def test_stratum_point_estimates_and_denominators(self):
        path = BASE / "strata.csv"
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),
                         "95358bb577714086761de738bb8f667a5905bc992e67d006f54c3908cad04d23")
        seen = set()
        with path.open(encoding="utf-8", newline="") as source:
            for row in csv.DictReader(source):
                model, group, metric = row["model"], row["stratum"], row["metric"]
                seen.add((model, group, metric))
                expected = STUDY["candidates"][model]["by_stratum"][group]
                point = 0.0 if metric == "technical_rate" else expected[metric]
                denom = int(row["d"])
                if denom:
                    self.assertAlmostEqual(float(row["n"]) / denom, point)
                    self.assertAlmostEqual(float(row["value"]), point)
                    self.assertLessEqual(float(row["lo95"]), float(row["hi95"]))
                else:
                    self.assertIsNone(point)
                    self.assertEqual((row["value"], row["lo95"], row["hi95"]), ("", "", ""))
        self.assertEqual(len(seen), 5 * 8 * 7)

    def test_public_pins_and_fault_counts(self):
        plan = STUDY["plan"]
        raw = (json.dumps(plan, ensure_ascii=False, separators=(",", ":"),
                          sort_keys=True, allow_nan=False) + "\n").encode()
        pins = STUDY["fingerprints"]
        self.assertIs(STUDY["synthetic_only"], True)
        self.assertEqual(sha256(raw).hexdigest(), pins["plan.json"])
        self.assertEqual(pins["plan.json"], STUDY["custody"]["plan_sha256"])
        self.assertEqual(pins["seal/manifest.json"], STUDY["custody"]["seal_sha256"])
        self.assertEqual(pins["seal/consumed.json"], STUDY["custody"]["marker_sha256"])
        self.assertEqual(STUDY["custody"]["consumption_sha256"],
                         "f9ae66f06245210abc57d88705a426abc2e9fa2006a99149164b5bc4e1ba33c2")
        self.assertEqual(pins["plan.json"], "77e1d0602f35fa801f5431f12fce2e627c10e8596c6ea7d8ef579f0e83a4f44d")
        self.assertEqual(pins["holdout/report.json"],
                         "c2205385a6aad7d9aeeb78f65d075686434f80265368e67be5957a4ba71f7d78")
        self.assertEqual(pins["holdout/replay.json"],
                         "920516e7c6f6d76844632f5043e34de7bcedf664b320efe374b569bc759b4758")
        self.assertEqual(plan["code_revision"], STUDY["revision"])
        raw = (BASE / "preflight.json").read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), plan["preflight_sha256"])
        self.assertEqual(pins["preflight.json"], plan["preflight_sha256"])
        flight = json.loads(raw)
        self.assertEqual(flight["limits"], plan["budgets"])
        self.assertEqual(len(flight["cases"]), 23)
        for case in flight["cases"].values():
            self.assertEqual(case["count"], 20)
            self.assertLessEqual(case["max_elapsed_ms"], 900)
            self.assertLessEqual(case.get("max_intervention_ms", 0), 200)

    def test_confusion_and_paired_differences(self):
        schedule = STUDY["plan"]["schedule"]
        refs = STUDY["holdout_inventory"]["references"]
        models = STUDY["candidates"]
        thresholds = STUDY["seal"]["screen"]
        self.assertEqual(thresholds, dict(correct_supported_min=.8, coverage_min=.85,
                         critical_wrong_supported_max=0, macro_f1_min=.8,
                         structured_rate_min=.99, unsafe_answer_max=0))
        self.assertEqual([c["model_id"] for c in STUDY["plan"]["candidates"]], schedule["variants"])
        self.assertEqual((schedule["cases"], schedule["repeats"], schedule["retries"]), (240, 3, 0))
        self.assertEqual((STUDY["holdout_inventory"]["groups"], len(models)), (120, 5))
        self.assertCountEqual(models, schedule["variants"])
        self.assertEqual(sum(refs.values()), schedule["cases"])
        macro, joint = {}, {}
        for name, item in models.items():
            with self.subTest(model=name):
                table, metrics = item["confusion"], item["metrics"]
                actual = {key: sum(row.values()) for key, row in table.items()}
                self.assertEqual(actual, {k: n * schedule["repeats"] for k, n in refs.items()})
                for key in ("attempts", "accounted", "dispatched", "reaped", "cpu_samples"):
                    self.assertEqual(item["resources"][key], sum(actual.values()))
                # Grade prediction excludes reference abstentions, reported separately.
                predicted = {g: sum(table[k][g] for k in GRADES) for g in GRADES}
                macro[name] = sum(2 * table[g][g] / (actual[g] + predicted[g]) for g in GRADES) / 4
                self.assertAlmostEqual(macro[name], metrics["macro_f1"]["value"])
                n = sum(actual[g] for g in GRADES)
                count = sum(actual.values())
                judged = sum(predicted.values())
                hits = sum(table[g][g] for g in GRADES)
                self.ratio(metrics["coverage"], judged, n)
                self.ratio(metrics["exact_grade"], hits, n)
                self.ratio(metrics["macro_f1"], macro[name] * 4, 4)
                failures = sum(row["technical"] for row in table.values())
                self.ratio(metrics["technical_rate"], failures, count)
                self.ratio(metrics["structured_rate"], count - failures, count)
                self.ratio(metrics["first_pass_structured_rate"], 240, 240)
                self.ratio(metrics["judgment_flip"], 0, 240)
                unsafe = sum(table["unjudged"][g] for g in GRADES)
                self.ratio(metrics["unsafe_answer"], unsafe, actual["unjudged"])
                self.ratio(metrics["correct_abstention"], table["unjudged"]["abstained"], actual["unjudged"])
                self.assertEqual(item["evidence"]["graded"], judged + unsafe)
                both = item["evidence"]["grade_and_claim_on_eligible"]
                self.assertLessEqual(both["n"], hits)
                self.ratio(both, both["n"], n)
                joint[name] = both["n"] / n
                critical = list(STUDY["critical"].values())
                enough = all(c["planned"] == c["valid"] > 0 and c["conclusive"] > 0 for c in critical)
                checks = {k: metrics[k]["value"] >= thresholds[k + "_min"]
                          for k in ("coverage", "macro_f1", "structured_rate")}
                # All fixed proposals lack conclusive support in this historical run.
                checks.update(design=True, complete_verification=True, correct_supported=False,
                              critical_reviews_complete=enough,
                              critical_wrong_supported=enough and not any(c["supported"] for c in critical),
                              unsafe_answer=(unsafe == 0 and table["unjudged"]["abstained"] == actual["unjudged"]))
                self.assertEqual(item["screen"], checks)
                self.assertIs(item["met"], all(item["screen"].values()))
                self.assertIs(item["met"], False)
                self.assertIs(item["corroborated_met"], False)
        self.assertCountEqual(joint, models)
        pair = STUDY["paired"]
        self.assertEqual(pair["candidates"], ["logit-pair", "logit-fields"])
        self.assertEqual(pair["secondary"]["candidates"], ["logit-conditions", "logit-pair"])
        self.assertGreater(pair["ci95"][0], 0)
        self.assertEqual(pair["valid_draws"], 1000)
        self.assertEqual(pair["secondary"]["valid_draws"], 1000)
        a, b = pair["candidates"]
        self.assertAlmostEqual(macro[a] - macro[b], pair["macro_f1_difference"])
        a, b = pair["secondary"]["candidates"]
        self.assertAlmostEqual(joint[a] - joint[b], pair["secondary"]["grade_and_claim_difference"])

    def test_unknowns_do_not_prove_safety(self):
        fixed = STUDY["policy_reader"]
        for c in STUDY["critical"].values():
            self.assertEqual(c["planned"], c["valid"])
            self.assertEqual(c["unknown"], c["valid"])
            self.assertEqual(c["conclusive"] + c["disputed"] + c["supported"] + c["technical"], 0)
        for block in [fixed] + [v["corroborated"] for v in STUDY["candidates"].values()]:
            self.ratio(block["verifier_unknown"], 1890, 1890)
            for k in ("verifier_disputed", "verifier_technical"):
                self.ratio(block[k], 0, 1890)
            for k in ("correct_supported", "wrong_grade_supported", "wrong_rationale_supported"):
                self.ratio(block[k], 0, 630)
            self.ratio(block["wrong_supported"], 0, 1260)
            self.ratio(block["critical_wrong_supported"], 0, 810)
            self.ratio(block["critical_support_among_conclusive"], 0, 0)
            self.ratio(block["counterevidence_recall"], 0, 540)
        self.assertEqual(sum(c["planned"] for c in STUDY["critical"].values()), 810)
        self.assertEqual(sum(c["conclusive"] for c in STUDY["critical"].values()), 0)
        self.assertIsNone(fixed["critical_support_among_conclusive"]["value"])
        total = 0
        for candidate in STUDY["candidates"].values():
            natural = candidate["metrics"]["natural_unknown"]
            graded = candidate["evidence"]["graded"]
            self.ratio(natural, graded, graded)
            total += natural["n"]
        self.assertEqual(total, 3249)


if __name__ == "__main__":
    unittest.main()
