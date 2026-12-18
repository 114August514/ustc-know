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
import unicodedata

from ustc_know.corpus.snapshot import digest, encoded
from .adapter import JudgeProposal, _RUBRIC_V1
from .benchmark_materials import Case, Trial, SEED, SIZES, STRATA, generate, verifier_trials
from .benchmark_metrics import BOOTSTRAP, SCREEN, score
from .schema import validate_object


VERSION = "synthetic-policy-pilot-1"
_NEAR_LIMIT = 0.75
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
        if any(key in candidate and candidate[key] != plan[key] for key in ("repeats", "retries")):
            raise ValueError("candidate conflicts with the frozen first-attempt schedule")
        _check_fields({**plan, **candidate}, _CANDIDATE)
        identifier = candidate.get("model_id", plan.get("model_id"))
        if identifier in ids:
            raise ValueError("candidate model identities must be distinct")
        ids.add(identifier)
    encoded(plan)  # Also reject non-finite numbers in optional metadata.


def _grams(case):
    # Exclude reusable noise and replace concrete slot values before checking near-duplicates.
    text = case.anchor["query"]["text"] + "".join(case.facts["clauses"])
    for value in sorted(map(str, case.facts["variables"].values()), key=len, reverse=True):
        text = text.replace(value, "X")
    text = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).casefold()
    return {text[i:i + 3] for i in range(len(text) - 2)}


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
        "assignment_sha256": _fingerprint((r.anchor_id, r.group_id, r.stratum, r.template_family,
                                           r.intent_family, r.version_family, r.tags, r.answerability) for r in rows),
        "trial_sha256": _fingerprint(asdict(trial) for trial in trials),
        "reused_documents": {key: value for key, value in ids.items() if len(value) > 1},
    }


def _overlap(splits):
    grams = {key: [_grams(r) for r in rows] for key, rows in splits.items()}
    report = {}
    for left, right in combinations(splits, 2):
        a, b = splits[left], splits[right]
        for key in ("anchor_id", "group_id", "template_family", "intent_family", "version_family"):
            if {getattr(row, key) for row in a} & {getattr(row, key) for row in b}:
                raise ValueError(f"cross-partition overlap in {key}")
        for key in ("query", "document"):
            if {encoded(r.anchor[key]) for r in a} & {encoded(r.anchor[key]) for r in b}:
                raise ValueError(f"cross-partition {key} reuse")
        highest = 0.0
        for x in grams[left]:
            for y in grams[right]:
                common = len(x & y)
                highest = max(highest, common / max(1, len(x) + len(y) - common))
        if highest >= _NEAR_LIMIT:
            raise ValueError("cross-partition near-duplicate")
        report[f"{left}/{right}"] = {"families_shared": 0, "pairs_checked": len(a) * len(b),
                                    "max_masked_trigram_jaccard": highest}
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
                 model_id: str, natural=None):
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
                   bootstrap=manifest["bootstrap"], natural=natural)
    report["design"].update(manifest_sha256=manifest_sha256, model_id=model_id)
    return report
