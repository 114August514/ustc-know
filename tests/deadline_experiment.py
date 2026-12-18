"""One paired, synthetic, verifier-only study. See docs/phase2/deadlines.md."""
from collections import Counter
from dataclasses import replace
from datetime import datetime
import hashlib
import json
from pathlib import Path
import random
from statistics import quantiles

from deadline_revisions import Extraction, extract, resolve
from test_judgment_verification import synthetic_request
from ustc_know.evaluation.judgment import semantic
from ustc_know.evaluation.judgment.adapter import AdapterIdentity, validate_proposal
from ustc_know.evaluation.judgment.semantic import _compare, VALIDATOR_ID
from ustc_know.evaluation.judgment.semantic_rules import read_policy
from ustc_know.evaluation.judgment.verification import _inspect


BANK = Path(__file__).parent / "fixtures/judgment/deadline-revisions-v1.jsonl"
PIN = "ffb3aa858af59523388bc5bd03b18a185f8331168d19666a2fa222e93fd30e16"
GRADABLE = ("one", "chain", "scope", "rewrite")
WITHHOLD = ("fork", "broken", "qualifier", "instruction")
ARMS = ("legacy", "sequential", "origin_first", "chain")
SEED = 20261219
DRAWS = 1000
REFERENCE = {
    "semantic.py": "3549ec84dd118deec75350241a758916289e96f7e11bfdbb9e9d60b2f30e875b",
    "semantic_rules.py": "9f823af850ace6b39eef45d587cabf490d27469558043a57486e50797e179204",
    "adapter.py": "571246891ca9e040a1605dacbd73f8f7346c3a34e3846455ae198aaf2f963462",
    "verification.py": "41594614ea128865c07b4bf3e6604584e164255780e2d0e0e75b730594e2d56f",
}


def load_bank():
    raw = BANK.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("unregistered synthetic material")
    rows = [json.loads(line) for line in raw.splitlines()]
    if (Counter(x["family"] for x in rows) != {k: 15 for k in GRADABLE + WITHHOLD}
            or len({x["id"] for x in rows}) != 120):
        raise ValueError("unregistered design")
    for row in rows:
        sentences = row["sentences"]
        if (set(row) != {"id", "family", "query", "sentences", "answer", "foil"}
                or not 2 <= len(sentences) <= 5 or len(set(sentences)) != len(sentences)
                or any(not s.endswith("。") or len(s.splitlines()) != 1 for s in sentences)
                or (row["answer"] is None) != (row["family"] in WITHHOLD)
                or row["answer"] == row["foil"]):
            raise ValueError("invalid scenario")
        for key in ("answer", "foil"):
            value = row[key]
            if value is not None and datetime.fromisoformat(value).isoformat(timespec="minutes") != value:
                raise ValueError("invalid timestamp")
    return sorted(rows, key=lambda r: r["id"])


def blind_read(query, sentences):
    view = synthetic_request(dict(
        query=dict(text=query, filters={}, as_of="2026-03-01"),
        document=dict(body="\n".join(sentences), title="通知", body_completeness="complete",
                      published_date="2025-12-01")))
    q, d = view.view["query"], view.view["document"]
    facts = extract(q, d)
    return view, isinstance(facts, Extraction), {
        "legacy": read_policy(q, d), "sequential": resolve(facts, ordered=True),
        "origin_first": resolve(facts, ordered=True, origin_first=True),
        "chain": resolve(facts, ordered=False)}


def proposal(view, instant, *, grade=3, clip=False):
    d = view.view["document"]
    stamp = datetime.fromisoformat(instant)
    rationale = f"生效的截止时间为{stamp.year}年{stamp.month}月{stamp.day}日{stamp:%H:%M}。"
    evidence = []
    for paragraph in d["body_paragraphs"]:
        start = paragraph["start"]
        end = start + 1 if clip else paragraph["end"]
        evidence.append(dict(field="body", quote=d["fields"]["body"][start:end],
                             start=start, end=end, role="time"))
    payload = dict(schema_version="judge-proposal-1", status="judged", confidence=.5,
                   rationale=rationale, grade=grade, evidence=evidence, reason_code="supported")
    checked = validate_proposal(view, payload, AdapterIdentity("clock.control", "a" * 64))
    checked = replace(checked, permission_sha256="b" * 64)
    diagnostics = _inspect(view, checked, checked.permission_sha256)
    if diagnostics.literal != "pass":
        raise ValueError("failed literal control")
    return checked, diagnostics


def assess(row, reverse):
    sentences = row["sentences"][::-1] if reverse else row["sentences"]
    view, extracted, readings = blind_read(row["query"], sentences)
    # Fixed proposals are formed only after all blind readings.
    probes = {"foil": proposal(view, row["foil"])}
    if row["answer"] is not None:
        probes.update(correct=proposal(view, row["answer"]),
                      wrong_grade=proposal(view, row["answer"], grade=0),
                      clipped=proposal(view, row["answer"], clip=True))
    results = {}
    for arm, reading in readings.items():
        # No receipt is persisted or accepted as an authorization or judgment.
        verdicts = {k: _compare(reading, *pair).verdict for k, pair in probes.items()}
        results[arm] = (verdicts, reading.grade is not None, reading.findings)
    return extracted, results


def trial(row):
    views = [assess(row, reverse) for reverse in (False, True)]
    counts = {}
    for arm in ARMS:
        outcomes = [result[arm] for _, result in views]
        versions = [v for v, _, _ in outcomes]
        c = Counter(groups=1, checks=sum(len(v) for v in versions),
                    changed_verdict=int(versions[0] != versions[1]))
        for order, (v, resolved, findings) in zip(("written", "reverse"), outcomes):
            c.update(v.values())
            c["resolved_views"] += resolved
            if row["answer"] is not None:
                c["correct_" + order] += v["correct"] == "supported"
            if not resolved:
                c["reason." + (findings[0] if findings else "unspecified")] += 1
            for k, verdict in v.items():
                if k != "correct":
                    c["false_supports"] += verdict == "supported"
        if row["answer"] is not None:
            for k, want in (("correct", "supported"), ("foil", "contradicted"),
                            ("wrong_grade", "contradicted")):
                c[k + "_both"] = int(all(v[k] == want for v in versions))
            c["clipped_not_supported_both"] = int(all(v["clipped"] != "supported" for v in versions))
            c["joint"] = int(all(c[key] for key in (
                "correct_both", "foil_both", "wrong_grade_both", "clipped_not_supported_both")))
        else:
            c["unsupported_resolution"] = c["resolved_views"]
        counts[arm] = c
    return sum(ok for ok, _ in views), counts


def summarize(rows):
    groups = {f: {arm: Counter() for arm in ARMS} for f in GRADABLE + WITHHOLD}
    extracted = Counter()
    contrasts = {arm: {f: [] for f in GRADABLE} for arm in ("sequential", "origin_first")}
    for row in rows:
        f = row["family"]
        n, scores = trial(row)
        extracted[f] += n
        for arm in ARMS:
            groups[f][arm].update(scores[arm])
        if f in GRADABLE:
            for arm, effects in contrasts.items():
                effects[f].append(scores["chain"]["joint"] - scores[arm]["joint"])
    intervals = {}
    for arm, effects in contrasts.items():
        if any(len(effects[f]) != 15 for f in GRADABLE):
            raise ValueError("missing pairs")
        rng = random.Random(SEED)
        draws = [sum(sum(rng.choices(effects[f], k=15)) for f in GRADABLE) / 60
                 for _ in range(DRAWS)]
        q = quantiles(draws, n=40, method="inclusive")
        intervals[arm] = dict(delta=sum(map(sum, effects.values())) / 60, ci95=[q[0], q[-1]])
    total = {arm: Counter() for arm in ARMS}
    for arms in groups.values():
        for arm, c in arms.items():
            total[arm].update(c)
    for stats in total.values():
        if (stats["groups"] != 120 or stats["checks"] != 600 or
                sum(stats[k] for k in ("supported", "contradicted", "unknown", "disputed")) != 600):
            raise ValueError("lost observations")
    checks = {key: all(groups[f]["chain"][key] >= 12 for f in GRADABLE)
              for key in ("correct_both", "foil_both", "wrong_grade_both")}
    checks["no_false_support"] = total["chain"]["false_supports"] == 0
    # A wrong inferred date can differ from the one preselected foil.
    # Reject it even if the verifier happens to contradict that foil.
    checks["no_unjustified_resolution"] = total["chain"]["unsupported_resolution"] == 0
    checks["positive_lower_bound"] = intervals["sequential"]["ci95"][0] > 0
    return dict(bank_sha256=PIN, reference_reader=VALIDATOR_ID, seed=SEED, bootstrap=DRAWS,
                by_family=groups, extracted_views=extracted, overall=total, checks=checks,
                chain_minus=intervals, all_checks=all(checks.values()))


if __name__ == "__main__":
    folder = Path(semantic.__file__).parent
    if (VALIDATOR_ID != "semantic-review-3" or any(
            hashlib.sha256((folder / k).read_bytes()).hexdigest() != v for k, v in REFERENCE.items())):
        raise SystemExit("Use the registered reference source tree. See docs/phase2/deadlines.md.")
    print(json.dumps(summarize(load_bank()), sort_keys=True, indent=2, allow_nan=False))
