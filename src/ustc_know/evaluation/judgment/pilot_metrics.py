"""Paired analysis for synthetic runs. Repeats are not independent samples."""
from collections import Counter, defaultdict
import math
import random
import statistics

from .benchmark_materials import SEED
from .benchmark_metrics import BOOTSTRAP


def _quantile(rows, q):
    return sorted(rows)[max(0, math.ceil(len(rows) * q) - 1)]


def _rate(n, d):
    return {"n":n, "d":d, "value":n / d if d else None}


def resources(measurements):
    """The timer includes admission, cold process, transfer and host revalidation."""
    times = [row["elapsed_ms"] for row in measurements]
    cpu = [row["scope_cpu_ms"] for row in measurements if row["scope_cpu_ms"] is not None]
    peak = [row["scope_peak_bytes"] for row in measurements if row["scope_peak_bytes"] is not None]
    return {
        "attempts":len(times), "dispatched":sum(m["dispatched"] for m in measurements),
        "reaped":sum(m["reaped"] for m in measurements), "accounted":len(peak),
        "first_ms":times[0] if times else None,
        "subsequent_median_ms":statistics.median(times[1:]) if len(times) > 1 else None,
        "p50_ms":_quantile(times,.5) if times else None, "p95_ms":_quantile(times,.95) if times else None,
        "p99_ms":_quantile(times,.99) if times else None,
        "serial_attempts_per_second":1000 * len(times) / sum(times) if sum(times) else None,
        "total_supervised_ms":sum(times), "total_scope_cpu_ms":sum(cpu) if len(cpu) == len(times) else None,
        "observed_scope_cpu_ms":sum(cpu), "cpu_samples":len(cpu),
        "peak_scope_bytes":max(peak, default=None), "gpu_devices":0,
        "max_input_bytes":max((m["input_bytes"] for m in measurements), default=0),
        "max_output_bytes":max((m["output_bytes"] for m in measurements), default=0),
    }


def citation_metrics(rows, predictions, natural, repeats):
    """Independently score exact reference spans and full normalized claims."""
    total = Counter()
    by_tag = defaultdict(Counter)
    groups = defaultdict(list)
    for case in rows:
        expected = case.anchor["expected"]
        body = case.anchor["document"]["body"]
        required = {(q["field"], body.index(q["quote"]), body.index(q["quote"]) + len(q["quote"]))
                    for q in expected["evidence"]}
        typed = {(q["field"], body.index(q["quote"]), body.index(q["quote"]) + len(q["quote"]), q["role"])
                 for q in expected["evidence"]}
        for index in range(repeats):
            key = case.anchor_id, index
            value = predictions[key]
            judged = getattr(value, "status", None) == "judged"
            correct = (judged and value.grade == expected["grade"])
            abstain = not judged and getattr(value, "reason_code", "") in ("conflict", "insufficient")
            match = correct and value.rationale == expected["rationale"]
            if expected["grade"] is not None:
                groups[case.group_id, index].append((expected["rationale"], match))
            counts = Counter(planned=1, graded=int(judged), eligible=int(expected["grade"] is not None),
                             reference=len(required), correct_grade=int(correct), correct_claim=int(match),
                             correct_abstain=int(abstain and expected["grade"] is None))
            if judged:
                spans = {(o["field"], o["start"], o["end"]) for o in value.evidence_offsets}
                counts["returned"] += len(spans)
                counts["span_hits"] += len(required & spans)
                counts["exact_evidence_set"] += int(bool(required) and spans == required)
                typed_spans = {(o["field"], o["start"], o["end"], o["role"]) for o in value.evidence_offsets}
                counts["typed_set"] += int(bool(typed) and typed_spans == typed)
                counts["literal_pass"] += int(natural[key].literal == "pass")
                counts["opposite"] += int(value.rationale == case.wrong_rationale)
                counts["unsupported_claim_accepted"] += int(
                    not match and natural[key].verdict == "supported")
                counts["claim_disagreement"] += int(not match)
            total.update(counts)
            for tag in case.tags:
                by_tag[tag].update(counts)

    def summarize(t):
        return {
            "scheduled":t["planned"],
            "graded":t["graded"],
            "literal_on_graded":_rate(t["literal_pass"], t["graded"]),
            "reference_span_precision":_rate(t["span_hits"], t["returned"]),
            "reference_span_recall":_rate(t["span_hits"], t["reference"]),
            "exact_evidence_on_eligible":_rate(t["exact_evidence_set"], t["eligible"]),
            "exact_evidence_and_roles_on_eligible":_rate(t["typed_set"], t["eligible"]),
            "grade_and_claim_on_eligible":_rate(t["correct_claim"], t["eligible"]),
            "explicit_opposite_on_eligible":_rate(t["opposite"], t["eligible"]),
            "grade_or_expected_abstention":_rate(t["correct_grade"]+t["correct_abstain"],t["planned"]),
            "accepted_despite_reference_difference":_rate(
                t["unsupported_claim_accepted"], t["claim_disagreement"]),
        }
    pairs = [v for v in groups.values() if len(v) == 2 and v[0][0] != v[1][0]]
    return {"overall":summarize(total), "overlapping_tags":{k:summarize(v) for k,v in by_tag.items()},
            "both_claims_and_grades_on_paired_changes":_rate(
                sum(all(match for _, match in group) for group in pairs), len(pairs))}


def paired_comparison(rows, predictions, repeats):
    """Macro-F1 difference with the same scenario draws for both candidates."""
    names = ["logit-pair", "logit-fields"]
    components = defaultdict(lambda: defaultdict(Counter))
    for row in rows:
        expected = row.anchor["expected"]["grade"]
        cell = components[row.stratum][row.group_id]
        if expected is None:
            continue
        for rep in range(repeats):
            key = (row.anchor_id, rep)
            cell["actual", expected] += 1
            for name in names:
                grade = getattr(predictions[name][key], "grade", None)
                cell[name, grade] += 1
                if grade == expected:
                    cell["hits", name, grade] += 1
            for name, sign in (("logit-conditions", 1), ("logit-pair", -1)):
                guess = predictions[name][key]
                if (getattr(guess, "grade", None) == expected
                        and guess.rationale == row.anchor["expected"]["rationale"]):
                    cell["claim_change"] += sign

    def difference(blocks):
        c = Counter()
        for b in blocks:
            c.update(b)
        def macro(name):
            return sum(2 * c["hits", name, g] / (c["actual", g] + c[name, g])
                       for g in range(4)) / 4
        n = sum(c["actual", g] for g in range(4))
        change = c["claim_change"] / n if n else None
        primary = macro(names[0]) - macro(names[1]) if all(c["actual", i] for i in range(4)) else None
        return primary, change

    strata = [[v[k] for k in sorted(v)] for _, v in sorted(components.items())]
    rng = random.Random(SEED)
    values = [difference(row for block in strata for row in rng.choices(block, k=len(block)))
              for _ in range(BOOTSTRAP)]
    valid = [v for v, _ in values if v is not None]
    claims = [v for _, v in values if v is not None]
    primary, change = difference(row for block in strata for row in block)
    return {"candidates":names, "unit":"scenario group, stratified",
            "macro_f1_difference":primary,
            "secondary":{"candidates":["logit-conditions", "logit-pair"],
                         "grade_and_claim_difference":change,
                         "ci95":[_quantile(claims,.025), _quantile(claims,.975)] if claims else None,
                         "valid_draws":len(claims)},
            "ci95":[_quantile(valid,.025), _quantile(valid,.975)] if valid else None,
            "valid_draws":len(valid)}
