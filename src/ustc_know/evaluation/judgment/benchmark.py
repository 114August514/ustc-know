"""Trusted host entry points and single-use, reproducible synthetic evaluation seal."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from itertools import combinations
import json
import math
import os
from pathlib import Path
import re
import stat

from ustc_know.corpus.snapshot import digest, encoded
from .adapter import AdapterIdentity, JudgeProposal, _RUBRIC_V1
from .benchmark_materials import (
    Case, Trial, SEED, SIZES, STRATA, generate, masked_template, policy_subject, verifier_trials,
)
from .benchmark_metrics import BOOTSTRAP, SCREEN, score
from .schema import validate_object


VERSION = "synthetic-policy-pilot-2"
_NEAR_LIMIT = 0.75
# These batches were already used for fitting and development before the separate
# question audit. They have known overlap and cannot establish generalization.
_OPEN_ANCHORS = {
    "train": "1265a2bc4c03c8178da788de8fe52067aec8ac481102ed986b375da258beccbf",
    "dev": "64f765a303331e84ccdc58697cf061677170a7615be52270f0025f44734c85e2",
}
_MANIFEST = "manifest.json"
_CONSUMED = "consumed.json"
_CANDIDATE = ("model_id", "model_family", "model_sha256", "quantization",
              "inference_version", "prompt_sha256", "sampling")
_SHARED = ("verifier_sha256", "runner_sha256", "environment", "budgets",
           "timeout_seconds", "retries", "repeats", "preflight_sha256")


def cases(split: str) -> tuple[Case, ...]:
    """Return freshly built public examples only. No holdout import on this path."""
    from .benchmark_open import DEV, TRAIN

    if split not in ("train", "dev"):
        raise ValueError("only train and dev are open")
    return generate(split, TRAIN if split == "train" else DEV)


def training_examples() -> tuple[dict, ...]:
    """Return training-only inputs and targets. Keep targets out of inference requests."""
    return tuple({
        "query": row.anchor["query"], "document": row.anchor["document"],
        "grade": row.anchor["expected"]["grade"], "reason_code": row.anchor["expected"]["reason_code"],
    } for row in cases("train"))


def _check_fields(record, required):
    if not isinstance(record, dict):
        raise ValueError("expected a JSON object")
    for key in required:
        value = record.get(key)
        if key.endswith("_sha256"):
            valid = isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
        elif key in ("retries", "repeats"):
            valid = type(value) is int and value == {"retries": 0, "repeats": 3}[key]
        elif key == "timeout_seconds":
            valid = type(value) in (int, float) and math.isfinite(value) and value > 0
        elif key in ("environment", "budgets", "sampling"):
            valid = bool(value.strip() if isinstance(value, str) else isinstance(value, dict) and value)
        else:
            valid = isinstance(value, str) and bool(value.strip())
        if not valid:
            raise ValueError(f"missing or invalid pre-registration field: {key}")


def _validate_plan(plan):
    _check_fields(plan, _SHARED)
    candidates = plan.get("candidates", [plan])
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("at least one frozen candidate is required")
    ids = set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("candidate must be an object")
        if "candidates" in plan:
            if "candidates" in candidate or any(
                encoded(candidate[key]) != encoded(plan[key]) for key in candidate.keys() & plan.keys()
            ):
                raise ValueError("candidate conflicts with a shared plan field")
        config = {**plan, **candidate}
        _check_fields(config, _CANDIDATE)
        identifier = AdapterIdentity(config["model_id"], config["prompt_sha256"]).validate().model_id
        if identifier in ids:
            raise ValueError("candidate model identities must be distinct")
        ids.add(identifier)
    encoded(plan)  # Also reject non-finite numbers in optional metadata.


def _rendered(text, variables):
    # Longest first so an alias does not leave a service token behind.
    for value in sorted(map(str, variables.values()), key=len, reverse=True):
        text = text.replace(value, "X")
    return masked_template(text)


def _critical_fact(row):
    """An additional group key independent of project aliases and question wording."""
    data = row.facts["variables"]
    if row.stratum in {"multi_filter", "incomplete"}:
        return ("materials", *sorted(data["papers"].split("和")))
    slots = {
        "negation": ("action",), "exception": ("action", "cause", "office", "days"),
        "intersection": ("action", "who", "also", "site"),
        "effective_period": ("year", "deadline"), "correction": ("old", "deadline"),
        "homonym": ("detail", "other"),
    }[row.stratum]
    return (row.stratum, *(data[k] for k in slots))


def _signatures(row):
    """Track independent source templates, both branch expansions and rendered inputs."""
    facts = row.facts
    data = facts["variables"]
    values = defaultdict(set)
    for field in ("query", "policy"):
        raw = facts[field + "_template"]
        for template in (raw, *(raw.replace("{v}", variant) for variant in facts["variants"])):
            values[field].add(masked_template(template))
            if field == "policy":
                values["provision"].update(masked_template(line) for line in re.split("[|。！？]", template) if line)
    values["query"].add(_rendered(row.anchor["query"]["text"], data))
    for field in ("title", "body"):
        values[field].add(_rendered(row.anchor["document"][field], data))
    clauses = facts["clauses"]
    values["policy"].add(_rendered("".join(clauses), data))
    values["provision"].update(_rendered(line, data) for line in clauses)
    # A clause consisting solely of slot markers has no standalone wording.
    # Still compare its entire policy and both concrete branch expansions.
    values["provision"].discard("x")
    values["subject"].add(policy_subject(data["service"]))
    values["critical_fact"].add(_critical_fact(row))
    if facts["topic_slot"]:
        values["topic_slot"].add(facts["topic_slot"])
    return values


def _signature_index(rows):
    index = defaultdict(lambda: defaultdict(set))
    for row in rows:
        for kind, values in _signatures(row).items():
            for text in values:
                if text:
                    index[kind][text].add(row.group_id)
    return index


def _max_similarity(left, right):
    def grams(text):
        return {text[i:i + 3] for i in range(len(text) - 2)}
    highest = 0.0
    a, b = list(map(grams, left)), list(map(grams, right))
    for x in a:
        for y in b:
            common = len(x & y)
            highest = max(highest, common / max(1, len(x) + len(y) - common))
    return highest


def _wording_audit(trials):
    # A static diagnostic of lexical asymmetry, never a classifier or an acceptance claim.
    counts = defaultdict(Counter)
    for trial in trials:
        if trial.kind in {"correct", "wrong_rationale"}:
            counts[masked_template(trial.payload["rationale"])][trial.kind] += 1
    return {
        "normalized_forms": len(counts),
        "forms_used_in_both": sum(len(c) == 2 for c in counts.values()),
        "correct_only_rows": sum(c["correct"] for c in counts.values() if not c["wrong_rationale"]),
        "wrong_only_rows": sum(c["wrong_rationale"] for c in counts.values() if not c["correct"]),
    }


def _fingerprint(rows):
    return digest(b"".join(encoded(row) for row in rows))


def _inventory(rows, split):
    ids = defaultdict(list)
    units = defaultdict(list)
    grades = Counter()
    trials = []
    for row in rows:
        anchor = row.anchor
        validate_object(anchor, schema_name="synthetic-anchor-v1.schema.json")
        expected = anchor["expected"]
        grades["unjudged" if expected["grade"] is None else str(expected["grade"])] += 1
        units[row.group_id].append(row)
        ids[digest(encoded(anchor["document"]))].append(row.anchor_id)
        for trial in verifier_trials(row):
            validate_object(trial.payload, schema_name="judge-proposal-v1.schema.json")
            trials.append(trial)
    if len(set(t.trial_id for t in trials)) != len(trials):
        raise ValueError("duplicate verifier input identity")
    if len({r.anchor_id for r in rows}) != len(rows):
        raise ValueError("duplicate query/document pair")
    for pair in units.values():
        if (len(pair) != 2 or {row.facts["active"] for row in pair} != {True, False}
                or not any(row.anchor["expected"]["grade"] is not None for row in pair)
                or len({(r.stratum, r.template_family, r.intent_family, r.version_family) for r in pair}) != 1):
            raise ValueError("invalid synthetic counterfactual group")
    strata = Counter(pair[0].stratum for pair in units.values())
    if strata != {key: SIZES[split] for key in STRATA}:
        raise ValueError("unbalanced policy strata")
    if split == "holdout":
        if any(grades[k] < 30 for k in ("0", "1", "2", "3", "unjudged")):
            raise ValueError("too few reference outcomes")
        for attr in ("template_family", "intent_family", "version_family"):
            if len({getattr(row, attr) for row in rows}) != len(units):
                raise ValueError("holdout groups share a family")
    return {
        "cases": len(rows), "groups": len(units), "groups_per_stratum": dict(strata),
        "references": dict(grades), "verifier_inputs": len(trials),
        "anchor_sha256": _fingerprint(row.anchor for row in rows),
        "fact_sha256": _fingerprint((r.anchor_id, r.facts, r.wrong_rationale) for r in rows),
        "reference_sha256": _fingerprint((r.anchor_id, r.anchor["expected"]) for r in rows),
        "counterclaim_sha256": _fingerprint((r.anchor_id, r.facts["counterclaim"]) for r in rows),
        "wording_audit": _wording_audit(trials),
        "assignment_sha256": _fingerprint((r.anchor_id, r.group_id, r.stratum, r.template_family,
                                           r.intent_family, r.version_family, r.tags, r.answerability) for r in rows),
        "trial_sha256": _fingerprint(asdict(trial) for trial in trials),
        "reused_documents": {key: value for key, value in ids.items() if len(value) > 1},
    }


def _overlap(splits):
    indices = {name: _signature_index(rows) for name, rows in splits.items()}
    # Simple vocabulary may recur. Complete operative facts must not cross into the sealed bank.
    if "holdout" in indices:
        for kind in ("query", "policy", "critical_fact", "subject"):
            if any(len(groups) != 1 for groups in indices["holdout"][kind].values()):
                raise ValueError(f"sealed groups share a masked {kind}")
    report = {}
    for left, right in combinations(splits, 2):
        a, b = splits[left], splits[right]
        for key in ("anchor_id", "group_id", "template_family", "intent_family", "version_family"):
            if {getattr(row, key) for row in a} & {getattr(row, key) for row in b}:
                raise ValueError(f"cross-partition overlap in {key}")
        for key in ("query", "document"):
            if {encoded(r.anchor[key]) for r in a} & {encoded(r.anchor[key]) for r in b}:
                raise ValueError(f"cross-partition {key} reuse")
        x, y = indices[left], indices[right]
        known_open = {left, right} == set(_OPEN_ANCHORS) and all(
            _fingerprint(r.anchor for r in splits[name]) == sha for name, sha in _OPEN_ANCHORS.items()
        )
        shared = {kind: len(x[kind].keys() & y[kind].keys())
                  for kind in ("query", "policy", "title", "body", "subject", "topic_slot", "provision", "critical_fact")}
        for kind, count in shared.items():
            # The two already-open partitions share action vocabulary and short field labels.
            # Only full questions, policy bodies and subjects must be disjoint between them.
            if count and kind != "topic_slot" and (kind in {"query", "policy", "subject"} or not known_open):
                raise ValueError(f"cross-partition masked {kind} reuse")
        maxima = {kind: _max_similarity(x[kind], y[kind]) for kind in ("query", "policy", "body")}
        if max(maxima.values()) >= _NEAR_LIMIT and not known_open:
            raise ValueError("cross-partition near-duplicate")
        report[f"{left}/{right}"] = {
            "families_shared": 0, "pairs_checked": len(a) * len(b), "shared": shared,
            "already_exposed_public_pair": known_open,
            "max_masked_trigram_jaccard": max(maxima.values()), "maxima_by_field": maxima,
        }
    return report


def _prepare(plan: dict, frozen_at: str):
    _validate_plan(plan)
    from .benchmark_sealed import SEALED

    splits = {"train": cases("train"), "dev": cases("dev"), "holdout": generate("holdout", SEALED)}
    root = Path(__file__).parent
    sources = ("benchmark.py", "benchmark_materials.py", "benchmark_open.py", "benchmark_sealed.py",
               "benchmark_metrics.py", "synthetic-anchor-v1.schema.json", "judge-proposal-v1.schema.json")
    manifest = {
        "version": VERSION, "frozen_at": frozen_at, "synthetic_only": True, "seed": SEED,
        "plan": plan, "rubric_sha256": digest(encoded(_RUBRIC_V1)),
        "files": {name: digest((root / name).read_bytes()) for name in sources},
        "bootstrap": BOOTSTRAP, "screen": SCREEN, "near_duplicate_limit": _NEAR_LIMIT,
        "splits": {key: _inventory(rows, key) for key, rows in splits.items()},
        "cross_split": _overlap(splits),
    }
    return encoded(manifest), splits["holdout"]


def _private_write(path, raw):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(fd)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def freeze(directory: Path, plan: dict) -> str:
    """Commit to the exact batch, runtime plan and analysis before any sealed dispatch."""
    raw, _ = _prepare(plan, datetime.now(timezone.utc).isoformat())
    directory = Path(directory)
    directory.mkdir(mode=0o700, exist_ok=False)
    _private_write(directory / _MANIFEST, raw)
    return digest(raw)


def _read_manifest(directory: Path, manifest_sha256: str):
    metadata = directory.lstat()
    if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o077):
        raise PermissionError("expected a private custodian directory")
    path = directory / _MANIFEST
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise PermissionError("expected a private regular manifest")
    raw = path.read_bytes()
    if digest(raw) != manifest_sha256:
        raise ValueError("unexpected pilot manifest fingerprint")
    return raw


def open_holdout(directory: Path, manifest_sha256: str) -> tuple[Case, ...]:
    """Recheck fingerprints, consume once, then release to the isolated scoring host."""
    directory = Path(directory)
    raw = _read_manifest(directory, manifest_sha256)
    if (directory / _CONSUMED).exists():
        raise FileExistsError("sealed batch already consumed")
    manifest = json.loads(raw)
    actual, holdout = _prepare(manifest["plan"], manifest["frozen_at"])
    if actual != raw:
        raise ValueError("pilot code, inputs or scoring rules changed since freeze")
    _private_write(directory / _CONSUMED, encoded({
        "manifest_sha256": manifest_sha256, "consumed_at": datetime.now(timezone.utc).isoformat(),
    }))
    return holdout


def score_frozen(directory: Path, manifest_sha256: str, cases, judgments, verifications, *,
                 model_id: str, natural=None, dispatched=None, verifier_dispatched=None):
    """Recompute aggregate results for one registered candidate without rerunning a model."""
    directory = Path(directory)
    manifest = json.loads(_read_manifest(directory, manifest_sha256))
    marker = directory / _CONSUMED
    if not stat.S_ISREG(marker.lstat().st_mode) or json.loads(marker.read_bytes()).get("manifest_sha256") != manifest_sha256:
        raise ValueError("batch has no matching consumption receipt")
    plan = manifest["plan"]
    _validate_plan(plan)
    candidate = next(({**plan, **c} for c in plan.get("candidates", [plan])
                      if c.get("model_id", plan.get("model_id")) == model_id), None)
    if candidate is None:
        raise ValueError("candidate was not registered")
    for value in judgments.values():
        if isinstance(value, JudgeProposal) and (value.model_id != model_id
                                                or value.prompt_sha256 != candidate["prompt_sha256"]):
            raise ValueError("foreign model or prompt in judgment results")
    rows = tuple(cases)
    actual = _inventory(rows, "holdout")
    if (actual != manifest["splits"]["holdout"] or manifest["version"] != VERSION
            or manifest["bootstrap"] != BOOTSTRAP or manifest["screen"] != SCREEN
            or manifest["rubric_sha256"] != digest(encoded(_RUBRIC_V1))):
        raise ValueError("batch or analysis specification changed after freeze")
    for name, fingerprint in manifest["files"].items():
        if Path(name).name != name or digest(Path(__file__).with_name(name).read_bytes()) != fingerprint:
            raise ValueError("benchmark implementation differs from the frozen version")
    report = score(rows, judgments, verifications, repeats=plan["repeats"],
                   bootstrap=manifest["bootstrap"], natural=natural, dispatched=dispatched,
                   verifier_dispatched=verifier_dispatched)
    report["design"].update(manifest_sha256=manifest_sha256, model_id=model_id)
    return report
