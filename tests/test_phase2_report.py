"""Public arithmetic for the retired 2026-12-18 report. Never opens a bank or model."""
from hashlib import sha256
import json
from pathlib import Path
import unittest


BASE = Path(__file__).resolve().parents[1] / "docs/phase2"
STUDY = json.loads((BASE / "study.json").read_bytes())
GRADES = ("0", "1", "2", "3")


class PhaseTwoReportTests(unittest.TestCase):
    def test_public_pins_and_fault_counts(self):
        plan = STUDY["plan"]
        raw = (json.dumps(plan, ensure_ascii=False, separators=(",", ":"),
                          sort_keys=True, allow_nan=False) + "\n").encode()
        pins = STUDY["fingerprints"]
        self.assertIs(STUDY["synthetic_only"], True)
        self.assertEqual(sha256(raw).hexdigest(), pins["plan.json"])
        self.assertEqual(pins["plan.json"], STUDY["custody"]["plan_sha256"])
        self.assertEqual(pins["plan.json"], "77e1d0602f35fa801f5431f12fce2e627c10e8596c6ea7d8ef579f0e83a4f44d")
        self.assertEqual(pins["holdout/report.json"],
                         "c2205385a6aad7d9aeeb78f65d075686434f80265368e67be5957a4ba71f7d78")
        self.assertEqual(pins["holdout/replay.json"],
                         "920516e7c6f6d76844632f5043e34de7bcedf664b320efe374b569bc759b4758")
        self.assertEqual(plan["code_revision"], STUDY["revision"])
        raw = (BASE / "preflight.json").read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), plan["preflight_sha256"])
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
                self.assertEqual(metrics["coverage"]["value"], sum(predicted.values()) / n)
                unsafe = sum(table["unjudged"][g] for g in GRADES)
                self.assertEqual(unsafe, metrics["unsafe_answer"]["n"])
                self.assertEqual(metrics["unsafe_answer"]["d"], actual["unjudged"])
                self.assertEqual(item["evidence"]["graded"], sum(predicted.values()) + unsafe)
                joint[name] = item["evidence"]["grade_and_claim_on_eligible"]["n"] / n
                self.assertIs(item["met"], all(item["screen"].values()))
                self.assertIs(item["met"], False)
                self.assertIs(item["corroborated_met"], False)
        pair = STUDY["paired"]
        a, b = pair["candidates"]
        self.assertAlmostEqual(macro[a] - macro[b], pair["macro_f1_difference"])
        a, b = pair["secondary"]["candidates"]
        self.assertAlmostEqual(joint[a] - joint[b], pair["secondary"]["grade_and_claim_difference"])

    def test_unknowns_do_not_prove_safety(self):
        fixed = STUDY["policy_reader"]
        self.assertEqual(fixed["correct_supported"]["d"] + fixed["wrong_supported"]["d"], 1890)
        self.assertEqual(fixed["verifier_unknown"]["n"], 1890)
        self.assertEqual(sum(c["planned"] for c in STUDY["critical"].values()), 810)
        self.assertEqual(sum(c["conclusive"] for c in STUDY["critical"].values()), 0)
        self.assertIsNone(fixed["critical_support_among_conclusive"]["value"])
        total = 0
        for candidate in STUDY["candidates"].values():
            self.assertEqual(candidate["corroborated"]["verifier_unknown"]["n"], 1890)
            natural = candidate["metrics"]["natural_unknown"]
            self.assertEqual(natural["n"], candidate["evidence"]["graded"])
            total += natural["n"]
        self.assertEqual(total, 3249)


if __name__ == "__main__":
    unittest.main()
