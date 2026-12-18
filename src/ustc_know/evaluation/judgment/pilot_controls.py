"""The twelve public ADR anchors and a minimal meaning-preserving query change."""
from collections import Counter
import json
from pathlib import Path
import tempfile

from ustc_know.corpus.snapshot import digest, encoded
from .benchmark import _private_write
from .pilot_eval import _observe, _validate_observation
from .pilot_inputs import _build_synthetic
from .pilot_plan import ROOT, load_bundle


def anchor_controls(root, plan_sha256):
    plan, specs = load_bundle(root, plan_sha256)
    directory = root / "controls"
    directory.mkdir(mode=0o700, exist_ok=False)
    counts = {name:Counter() for name in specs}
    anchors = ROOT / "tests/fixtures/judgment/synthetic-anchors-v1.jsonl"
    for line in anchors.read_text(encoding="utf-8").splitlines():
        anchor = json.loads(line)
        expected = anchor["expected"]["grade"]
        original = {}
        for variation in ("original", "polite"):
            with tempfile.TemporaryDirectory() as d:
                if variation == "polite":
                    anchor["query"]["text"] = "请问，" + anchor["query"]["text"]
                inputs = _build_synthetic(Path(d) / "inputs", anchor, specs,
                                          issued_at=plan["issued_at"], expires_at=plan["expires_at"])
                for name, spec in specs.items():
                    view = inputs.view(name)
                    run_id = f"{name}.{anchor['anchor_id']}.{variation}"
                    row = _observe(view, spec, run_id)
                    _private_write(directory / (run_id + ".json"), encoded(row))
                    value, _ = _validate_observation(view, spec, run_id, row)
                    c = counts[name]
                    c["attempts"] += 1
                    grade = getattr(value, "grade", None)
                    valid = (getattr(value, "status", None) == "judged" or
                             getattr(value, "reason_code", None) in ("insufficient", "conflict"))
                    c["technical_errors"] += not valid
                    if variation == "original":
                        c["expected_abstentions"] += expected is None
                        c["graded_instead_of_abstaining"] += expected is None and grade is not None
                        c["correct_grade_or_abstention"] += valid and grade == expected
                        original[name] = grade, valid
                    else:
                        first, ok = original[name]
                        c["scheduled_pairs"] += 1
                        if valid and ok:
                            c["comparable_pairs"] += 1
                            c["threshold_2_flips"] += (first in (2, 3)) != (grade in (2, 3))
                            c["abstention_flips"] += (first is None) != (grade is None)
    raw = encoded({"development_only":True, "perturbation":"polite prefix", "anchors":12,
                   "counts":counts, "plan_sha256":plan_sha256})
    _private_write(directory / "controls.json", raw)
    return {"controls_sha256":digest(raw), "counts":counts}
