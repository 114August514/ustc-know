"""Host-side analysis of a complete first-attempt schedule, including missing rows."""
from __future__ import annotations

from collections import Counter, defaultdict
import math
from operator import itemgetter
import random
import re

from ustc_know.corpus.snapshot import digest, encoded
from .adapter import JudgeProposal
from .benchmark_materials import SEED, SIZES, STRATA, verifier_trials


BOOTSTRAP = 1000
SCREEN = {
    "structured_rate_min": 0.99, "coverage_min": 0.85, "macro_f1_min": 0.80,
    "correct_supported_min": 0.80, "critical_wrong_supported_max": 0,
}
_CRITICAL = {"negation", "exception", "intersection", "effective_period", "correction"}
_VERDICTS = {"supported", "contradicted", "unknown", "disputed", "insufficient"}
_NOT_DISPATCHED = {"missing", "denied", "authorization_failed", "revoked", "input_limit",
                   "isolation_failed", "busy", "not_dispatched"}
_VOLUNTARY = {"insufficient", "conflict"}
_CLASSES = ("0", "1", "2", "3")


def _reason(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", value):
        raise ValueError("expected a compact failure code, never raw errors")
    return value


def _prediction(value):
    if value is None:
        return "missing", False
    if isinstance(value, str):
        if value in _VOLUNTARY:
            raise ValueError("a voluntary abstention needs its validated proposal")
        return _reason(value), False
    if not isinstance(value, JudgeProposal):
        raise ValueError("expected a validated JudgeProposal or a failure code")
    if value.validation_error:
        return "invalid_output", False
    if value.status == "judged":
        if (type(value.grade) is not int or value.grade not in range(4)
                or value.reason_code != "supported" or value.host_exception):
            raise ValueError("invalid trusted prediction")
        return str(value.grade), True
    if value.status != "unjudged" or value.grade is not None:
        raise ValueError("invalid abstention")
    reason = _reason(value.reason_code)
    # A valid returned timeout/budget claim differs from a caught host exception.
    return reason, value.host_exception is None and value.raw_response_sha256 is not None


def _verdict(value):
    if value is None:
        return "missing"
    return _reason(getattr(value, "verdict", value))


def _check_schedule(results, ids, repeats):
    for key in results:
        if (not isinstance(key, tuple) or len(key) != 2 or key[0] not in ids
                or type(key[1]) is not int or not 0 <= key[1] < repeats):
            raise ValueError("result does not belong to this frozen schedule")


def _counter_target(case, trial):
    """A positive reference location exists for explicit opposite claims only."""
    if trial.kind != "wrong_rationale":
        return None
    grade = case.anchor["expected"]["grade"]
    if grade == 2 and case.stratum not in {"negation", "exception"}:
        return None  # Absence of an additional detail has no affirmative counter-span.
    quotes = trial.payload["evidence"]
    if case.stratum == "exception":
        return next(q for q in quotes if q["role"] == "action")
    if case.stratum == "intersection" and grade == 0:
        return quotes[0]
    if case.stratum == "effective_period" and grade == 1:
        return next(q for q in quotes if str(case.facts["variables"]["year"]) in q["quote"])
    return quotes[-1]


def _covers(receipt, case, target):
    body = case.anchor["document"]["body"]
    field_sha256 = digest(body.encode())
    for point in getattr(receipt, "counterevidence", ()):
        start, end = point.start, point.end
        if (point.field == "body" and point.field_sha256 == field_sha256
                and type(start) is int and type(end) is int
                and 0 <= start <= target["start"] < target["end"] <= end <= len(body)
                and not re.search(r"[\r\n]", body[start:end])
                and type(point.paragraph) is int
                and point.paragraph == 1 + len(re.findall(r"\r\n?|\n", body[:start]))):
            return True
    return False


def _judge(c, expected, pred, structured, repeat):
    graded = pred in _CLASSES
    abstained = pred in _VOLUNTARY
    technical = not (graded or abstained)
    c["planned"] += 1
    c["dispatched"] += pred not in _NOT_DISPATCHED
    c["structured"] += structured
    c["successful"] += structured and not technical
    c["graded"] += graded
    c["abstained"] += abstained
    c["technical"] += technical
    if technical:
        c[f"judge_failure/{pred}"] += 1
    if repeat == 0:
        c["first_pass"] += 1
        c["first_pass_structured"] += structured
        c["first_pass_successful"] += structured and not technical
    grade = expected["grade"]
    target = "unjudged" if grade is None else str(grade)
    output = pred if graded else ("abstained" if abstained else "technical")
    c[f"matrix/{target}/{output}"] += 1
    if grade is None:
        c["should_abstain"] += 1
        c["unsafe"] += graded
        c["abstained_expected"] += abstained
        c["correct_reason"] += pred == expected["reason_code"]
        c["technical_expected_abstain"] += technical
        return
    c["eligible"] += 1
    c[f"true/{target}"] += 1
    c["graded_eligible"] += graded
    if graded:
        c[f"pred/{pred}"] += 1
        c[f"tp/{target}"] += pred == target
        c["absolute_error"] += abs(int(pred) - grade)
        c["severe"] += abs(int(pred) - grade) >= 2
        c["exact"] += pred == target
    else:
        c["ungraded_eligible"] += 1


def _natural(c, expected, pred, value):
    if pred not in _CLASSES:
        if value is not None:
            raise ValueError("natural review requires an actual graded proposal")
        return
    verdict = _verdict(value)
    c["natural_graded"] += 1
    if expected["grade"] is None:
        kind = "unsafe"
    elif str(expected["grade"]) == pred:
        kind = "correct"
    else:
        kind = "wrong"
    c[f"natural_{kind}"] += 1
    c[f"natural_{kind}_supported"] += verdict == "supported"
    c["natural_verified"] += verdict in _VERDICTS
    c["natural_supported"] += verdict == "supported"
    c["natural_unknown"] += verdict in {"unknown", "insufficient"}
    if verdict not in _VERDICTS:
        c[f"natural_failure/{verdict}"] += 1


def _verify(c, row, trial, value, target):
    verdict = _verdict(value)
    c["verifier_planned"] += 1
    c["verifier_dispatched"] += verdict not in _NOT_DISPATCHED
    c["verifier_unknown"] += verdict in {"unknown", "insufficient"}
    c["verifier_disputed"] += verdict == "disputed"
    c["verifier_contradicted"] += verdict == "contradicted"
    c["verifier_technical"] += verdict not in _VERDICTS
    if verdict not in _VERDICTS:
        c[f"verifier_failure/{verdict}"] += 1
    kind = "correct" if trial.expected_support else "wrong"
    c[kind] += 1
    c[f"{kind}_supported"] += verdict == "supported"
    if not trial.expected_support:
        c[trial.kind] += 1
        c[f"{trial.kind}_supported"] += verdict == "supported"
        if row.stratum in _CRITICAL:
            c["critical_wrong"] += 1
            c["critical_wrong_supported"] += verdict == "supported"
    if target is not None:
        c["explicit_counterclaims"] += 1
        c["counter_hits"] += verdict in {"contradicted", "disputed"} and _covers(value, row, target)
    return verdict


_RATIOS = {
    "structured_rate": ("structured", "planned"),
    "first_try_success": ("successful", "planned"),
    "first_pass_structured_rate": ("first_pass_structured", "first_pass"),
    "first_pass_success": ("first_pass_successful", "first_pass"),
    "structured_dispatched": ("structured", "dispatched"),
    "technical_rate": ("technical", "planned"),
    "abstention_rate": ("abstained", "planned"),
    "coverage": ("graded_eligible", "eligible"),
    "exact_grade": ("exact", "eligible"),
    "mae": ("absolute_error", "graded_eligible"),
    "severe_error": ("severe", "graded_eligible"),
    "severe_all_eligible": ("severe", "eligible"),
    "unsafe_answer": ("unsafe", "should_abstain"),
    "correct_abstention": ("abstained_expected", "should_abstain"),
    "correct_abstention_reason": ("correct_reason", "should_abstain"),
    "wrong_supported": ("wrong_supported", "wrong"),
    "correct_supported": ("correct_supported", "correct"),
    "wrong_grade_supported": ("wrong_grade_supported", "wrong_grade"),
    "wrong_rationale_supported": ("wrong_rationale_supported", "wrong_rationale"),
    "critical_wrong_supported": ("critical_wrong_supported", "critical_wrong"),
    "group_wrong_supported": ("groups_wrong_supported", "groups_with_wrong"),
    "verifier_unknown": ("verifier_unknown", "verifier_planned"),
    "verifier_technical": ("verifier_technical", "verifier_planned"),
    "counterevidence_recall": ("counter_hits", "explicit_counterclaims"),
    "judgment_flip": ("judgment_flips", "repeat_cases"),
    "verifier_flip": ("verifier_flips", "repeat_trials"),
    "natural_review_coverage": ("natural_verified", "natural_graded"),
    "natural_correct_supported": ("natural_correct_supported", "natural_correct"),
    "natural_wrong_supported": ("natural_wrong_supported", "natural_wrong"),
    "natural_unsafe_supported": ("natural_unsafe_supported", "natural_unsafe"),
    "natural_unknown": ("natural_unknown", "natural_graded"),
}


def _fractions(c, classes):
    ratios = {key: (c[n], c[d]) for key, (n, d) in _RATIOS.items()}
    total = 0.0
    for grade in classes:
        numerator = 2 * c[f"tp/{grade}"]
        denominator = c[f"true/{grade}"] + c[f"pred/{grade}"]
        ratios[f"f1_{grade}"] = numerator, denominator
        if denominator:
            total += numerator / denominator
    # Keep the reference classes fixed. A resample that omits one is undefined.
    ratios["macro_f1"] = (total, len(classes)) if all(c[f"true/{g}"] for g in classes) else (0, 0)
    return ratios


def _interval(values):
    if not values:
        return None
    values.sort()
    return [values[math.floor(0.025 * (len(values) - 1))], values[math.ceil(0.975 * (len(values) - 1))]]


def _summary(group_counts, bootstrap):
    # Resample whole scenario groups, retaining both members and all repetitions.
    rows = []
    blocks = []
    for stratum, groups in sorted(group_counts.items()):
        start = len(rows)
        rows.extend(groups[key] for key in sorted(groups))
        blocks.append(range(start, len(rows)))
    totals = Counter()
    for row in rows:
        totals.update(row)
    classes = [g for g in _CLASSES if totals[f"true/{g}"]]
    fractions = _fractions(totals, classes)
    fields = sorted({x for pair in _RATIOS.values() for x in pair}
                    | {f"{prefix}/{g}" for g in classes for prefix in ("tp", "pred", "true")})
    columns = [[row[k] for row in rows] for k in fields]
    rng = random.Random(SEED)
    samples = defaultdict(list)
    for _ in range(bootstrap):
        draws = [idx for block in blocks for idx in rng.choices(block, k=len(block))]
        if len(rows) == 1:
            drawn = totals
        else:
            select = itemgetter(*draws)
            drawn = dict(zip(fields, (sum(select(col)) for col in columns), strict=True))
        for name, (n, d) in _fractions(drawn, classes).items():
            if d:
                samples[name].append(n / d)
    metrics = {
        key: {"numerator": n, "denominator": d, "value": n / d if d else None,
              "ci95": _interval(samples[key]), "valid_bootstrap_draws": len(samples[key])}
        for key, (n, d) in fractions.items()
    }
    confusion = {
        truth: {pred: totals[f"matrix/{truth}/{pred}"] for pred in (*_CLASSES, "abstained", "technical")}
        for truth in (*_CLASSES, "unjudged")
    }
    failures = {
        task: {k.split("/", 1)[1]: value for k, value in sorted(totals.items()) if k.startswith(task + "_failure/")}
        for task in ("judge", "verifier", "natural")
    }
    keys = {k for k in totals if "/" not in k} | {k for k in fields if "/" not in k}
    return {
        "metrics": metrics, "counts": {k: totals[k] for k in sorted(keys)},
        "groups": len(rows), "confusion": confusion, "classes": classes, "failures": failures,
        "by_perturbation": {k: metrics[f"{k}_supported"] for k in ("correct", "wrong_grade", "wrong_rationale")},
    }


def _worst(by_stratum):
    order = {"coverage": min, "macro_f1": min, "correct_supported": min,
             "unsafe_answer": max, "wrong_supported": max, "technical_rate": max}
    result = {}
    for metric, choose in order.items():
        values = {key: report["metrics"][metric]["value"] for key, report in by_stratum.items()
                  if report["metrics"][metric]["value"] is not None}
        if values:
            extreme = choose(values.values())
            result[metric] = {"value": extreme, "strata": [k for k, v in values.items() if v == extreme]}
    return result


def _screen(overall, groups, repeats, bootstrap):
    observed = overall["metrics"]
    checks = {"design": (set(groups) == set(STRATA) and repeats == 3 and bootstrap == BOOTSTRAP
                         and all(len(g) == SIZES["holdout"] and all(c["cases"] == 2 for c in g.values())
                                 for g in groups.values()))}
    for metric in ("structured_rate", "coverage", "macro_f1", "correct_supported"):
        value = observed[metric]["value"]
        checks[metric] = value is not None and value >= SCREEN[metric + "_min"]
    counts = overall["counts"]
    checks["critical_wrong_supported"] = (counts["critical_wrong"] > 0
                                          and counts["critical_wrong_supported"] <= SCREEN["critical_wrong_supported_max"])
    checks["complete_verification"] = counts["verifier_technical"] == 0
    return {"thresholds": dict(SCREEN), "checks": checks, "met": all(checks.values()),
            "authorizes_promotion": False}


def score(cases, judgments, verifications, *, repeats=3, bootstrap=BOOTSTRAP, natural=None):
    """Aggregate one frozen candidate. Missing attempts always remain in their denominator."""
    if (type(repeats) is not int or repeats < 1 or type(bootstrap) is not int or bootstrap < 0):
        raise ValueError("invalid repetition or bootstrap count")
    rows = tuple(cases)
    ids = {r.anchor_id for r in rows}
    if not rows or len(ids) != len(rows):
        raise ValueError("expected nonempty unique cases")
    trials = {r.anchor_id: verifier_trials(r) for r in rows}
    _check_schedule(judgments, ids, repeats)
    _check_schedule(verifications, {t.trial_id for ts in trials.values() for t in ts}, repeats)
    if natural is not None:
        _check_schedule(natural, ids, repeats)
    groups = defaultdict(lambda: defaultdict(Counter))
    passes = [Counter() for _ in range(repeats)]
    for row in rows:
        c = groups[row.stratum][row.group_id]
        c["cases"] += 1
        outputs = set()
        for repeat in range(repeats):
            key = row.anchor_id, repeat
            pred, structured = _prediction(judgments.get(key))
            expected = row.anchor["expected"]
            attempt = Counter()
            _judge(attempt, expected, pred, structured, repeat)
            if natural is not None:
                _natural(attempt, expected, pred, natural.get(key))
            c.update(attempt)
            passes[repeat].update(attempt)
            outputs.add(pred)
        c["repeat_cases"] += repeats > 1
        c["judgment_flips"] += len(outputs) > 1
        for trial in trials[row.anchor_id]:
            target = _counter_target(row, trial)
            verdicts = set()
            for repeat in range(repeats):
                attempt = Counter()
                value = verifications.get((trial.trial_id, repeat))
                verdicts.add(_verify(attempt, row, trial, value, target))
                c.update(attempt)
                passes[repeat].update(attempt)
            c["repeat_trials"] += repeats > 1
            c["verifier_flips"] += len(verdicts) > 1
    for block in groups.values():
        for c in block.values():
            c["groups_with_wrong"] = int(c["wrong"] > 0)
            c["groups_wrong_supported"] = int(c["wrong_supported"] > 0)
    overall = _summary(groups, bootstrap)
    by_stratum = {name: _summary({name: block}, bootstrap) for name, block in sorted(groups.items())}
    return {
        "design": {"cases": len(rows), "groups": overall["groups"], "repeats": repeats,
                   "bootstrap": bootstrap, "seed": SEED, "natural_review": natural is not None,
                   "source": "synthetic", "independence_established": False,
                   "anchor_sha256": digest(b"".join(encoded(row.anchor) for row in rows))},
        "overall": overall, "by_stratum": by_stratum, "worst_stratum": _worst(by_stratum),
        "by_repeat": [{k: v for k, v in sorted(counts.items()) if "/" not in k or "_failure/" in k}
                      for counts in passes],
        "screen": _screen(overall, groups, repeats, bootstrap),
    }
