"""One externally approved development pair. Never issue grants or train models here."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import tempfile

from ustc_know.corpus.snapshot import PRIVATE_SOURCES, digest, encoded
from . import benchmark, benchmark_metrics, linear_worker, permissions, pilot_plan, train_local
from .adapter import SHA_RE, _RUBRIC_V1
from .isolation import Limits
from .pilot_chain import append_runs
from .provenance import _private_directory, _private_fd, _write_private

VERSION = "operator-pilot-1"
_PURPOSE = "one_local_dev_pair_with_private_staging_trace_and_export"
_PINS = ("operator", "plan", "seal", "consumption", "report", "replay", "permission", "model",
         "runner", "prompt", "config")
_REFS = ("approval_id", "approved_by", "privacy_review_id", "applicability_review_id")
_MARGIN = timedelta(milliseconds=Limits().wall_ms + Limits().cleanup_ms)


def _require(ok):
    if not ok:
        raise PermissionError("operator pilot not admitted")


def _read(path, limit, *, pin=None, single_row=False):
    """Read private regular files only. Never read a second corpus row."""
    _private_directory(path.parent)
    with os.fdopen(_private_fd(path, os.O_RDONLY), "rb", buffering=0) as stream:
        size = os.fstat(stream.fileno()).st_size
        _require(size <= limit)
        raw = stream.readline(limit + 1) if single_row else stream.read(limit + 1)
        _require(len(raw) == size and (pin is None or digest(raw) == pin))
        return raw


def _json(path, pin, *, limit=65536):
    _require(type(pin) is str and SHA_RE.fullmatch(pin))
    obj = permissions._loads(_read(path, limit, pin=pin))
    _require(type(obj) is dict)
    return obj


def _approval(path, sha, paths):
    a = _json(path, sha)
    pins = {name + "_sha256" for name in _PINS}
    _require(set(a) == pins | set(_REFS) | {
        "version", "purpose", "paths", "grant", "model_id", "not_before", "expires_at", "retain_until"})
    _require(a["version"] == VERSION and a["purpose"] == _PURPOSE
             and all(permissions.ID_RE.fullmatch(a[key]) for key in _REFS)
             and all(SHA_RE.fullmatch(a[key]) for key in pins)
             and a["operator_sha256"] == digest(Path(__file__).read_bytes())
             and a["model_id"] in train_local.VARIANTS and a["approved_by"] != a["model_id"])
    _require(all(p.is_absolute() and p.resolve() == p for p in paths.values())
             and a["paths"] == {name: str(p) for name, p in paths.items()}
             and len(set(paths.values())) == len(paths)
             and not any(path.resolve().is_relative_to(p) for p in paths.values()))
    g = a["grant"]
    _require(g["actor_id"] == a["model_id"] and g["actor_role"] == "local_model"
             and g["execution_location"] == "local_model" and g["purpose"] == "relevance_judgment"
             and {"body", "title"} <= set(g["fields"]) <= {"body", "title", "source_name", "published_date"}
             and SHA_RE.fullmatch(g["source_snapshot_id"])
             and g["source_snapshot_id"] == g["evaluation_snapshot_id"])
    _window(a)
    return a


def _window(a):
    now, utc = permissions._now(), permissions._utc
    _require(utc(a["not_before"]) <= now and utc(a["grant"]["not_before"]) <= now
             and now + _MARGIN < utc(a["grant"]["expires_at"]) <= utc(a["expires_at"])
             <= utc(a["retain_until"]))


def _score(result, inventory, design):
    """Recheck the actual denominators and measurements, even when met is true."""
    thresholds = benchmark_metrics.SCREEN
    names = {k.rsplit("_", 1)[0] for k in thresholds}
    checks = {k: True for k in names | {"design", "complete_verification", "critical_reviews_complete"}}
    critical = {}
    _require(set(result["by_stratum"]) == set(benchmark.STRATA))
    for name in benchmark_metrics._CRITICAL:
        c = result["by_stratum"][name]["counts"]
        part = dict(planned=c["critical_wrong"], valid=c["critical_wrong_valid"],
                    conclusive=c["critical_wrong_conclusive"], supported=c["critical_wrong_supported"],
                    unknown=c["wrong_unknown"], disputed=c["wrong_disputed"], technical=0)
        _require(all(type(v) is int and v >= 0 for v in part.values())
                 and part["planned"] == part["valid"] == part["conclusive"] + part["unknown"] + part["disputed"]
                 and part["conclusive"] > 0)
        critical[name] = part
    _require(encoded(result["design"]) == encoded(design) and encoded(result["screen"]) == encoded(
        dict(thresholds=thresholds, checks=checks, critical=critical, met=True, authorizes_promotion=False)))
    overall = result["overall"]
    counts, matrix = overall["counts"], overall["confusion"]
    grades = ["0", "1", "2", "3"]
    refs = inventory["references"]
    repeats = design["repeats"]
    planned, verification = design["cases"] * repeats, inventory["verifier_inputs"] * repeats
    _require(overall["classes"] == grades and overall["groups"] == design["groups"]
             and overall["failures"] == {"judge": {}, "verifier": {}, "natural": {}}
             and set(refs) == set(matrix) == {*grades, "unjudged"}
             and all(type(n) is int and n >= 30 for n in refs.values())
             and sum(refs.values()) == design["cases"])
    for key, row in matrix.items():
        _require(set(row) == {*grades, "abstained", "technical"}
                 and all(type(n) is int and n >= 0 for n in row.values())
                 and sum(row.values()) == refs[key] * repeats and row["technical"] == 0)
    _require(matrix["unjudged"]["abstained"] == refs["unjudged"] * repeats)
    eligible = planned - refs["unjudged"] * repeats
    graded = eligible - sum(matrix[g]["abstained"] for g in grades)
    expected = dict(planned=planned, dispatched=planned, structured=planned, technical=0,
                    eligible=eligible, graded_eligible=graded, natural_graded=graded, natural_technical=0,
                    verifier_planned=verification, verifier_dispatched=verification, verifier_technical=0,
                    should_abstain=planned-eligible, unsafe=0, abstained_expected=planned-eligible,
                    critical_wrong_valid=counts["critical_wrong"],
                    critical_wrong=sum(p["planned"] for p in critical.values()),
                    critical_wrong_supported=sum(p["supported"] for p in critical.values()))
    _require(encoded({k: counts[k] for k in expected}) == encoded(expected)
             and counts["correct"] == eligible and counts["wrong"] == 2 * eligible
             and verification == 3 * eligible
             and 0 < counts["critical_wrong"] <= counts["wrong"])
    macro = sum(2 * matrix[g][g] / (refs[g] * repeats + sum(matrix[k][g] for k in grades))
                for g in grades)
    for key, threshold in thresholds.items():
        name, bound = key.rsplit("_", 1)
        n, d = ((macro, 4) if name == "macro_f1" else
                (counts[k] for k in benchmark_metrics._RATIOS[name]))
        observed = overall["metrics"][name]
        _require(type(d) is int and d > 0 and type(n) in (int, float) and 0 <= n <= d
                 and encoded([observed[k] for k in ("numerator", "denominator", "value")])
                 == encoded([n, d, n/d])
                 and (n/d >= threshold if bound == "min" else n <= threshold))


def _verified_analysis(root, a, report, plan, seal):
    """A separate custodian replay binds every scheduled observation to the report."""
    replay = _json(root / "holdout" / "replay.json", a["replay_sha256"])
    custody = report["custody"]
    inventory = seal["splits"]["holdout"]
    # Match the custodian's identity using the same pinned manifest bytes.
    holdout = digest(encoded(dict(version=seal["version"], anchor_sha256=inventory["anchor_sha256"],
                                  assignment_sha256=inventory["assignment_sha256"])))
    _require(custody["protocol"] == "pilot-custody-1" and custody["marker_sha256"] == a["consumption_sha256"]
             and SHA_RE.fullmatch(inventory["assignment_sha256"]) and custody["holdout_sha256"] == holdout
             and custody["plan_sha256"] == a["plan_sha256"] == digest(encoded(plan))
             and custody["seal_sha256"] == a["seal_sha256"]
             and all(SHA_RE.fullmatch(custody[k]) for k in ("registration_sha256", "claim_sha256", "consumption_sha256"))
             and encoded(replay) == encoded(dict(
                 version="pilot-replay-1", report_sha256=a["report_sha256"], plan_sha256=a["plan_sha256"],
                 seal_sha256=a["seal_sha256"], observations_sha256=report["observations_sha256"],
                 custody=custody)))
    paired = report["paired"]
    for key, comparison, names in (
        ("primary_comparison", paired, ["logit-pair", "logit-fields"]),
        ("secondary_comparison", paired["secondary"], ["logit-conditions", "logit-pair"]),
    ):
        _require(plan[key].partition(";")[0] == " minus ".join(names)
                 and comparison["candidates"] == names and paired["unit"] == "scenario group, stratified")
    candidates = plan["candidates"]
    _require([c["model_id"] for c in candidates] == list(train_local.VARIANTS)
             and len({c["model_sha256"] for c in candidates}) == len(candidates)
             and len({c["config_sha256"] for c in candidates}) == len(candidates)
             and len({c["training_sha256"] for c in candidates}) == 1)


def _qualification(root, a):
    """Read approved synthetic receipts only. Never open the seal or call load_bundle."""
    plan = _json(root / "plan.json", a["plan_sha256"])
    seal = _json(root / "seal" / "manifest.json", a["seal_sha256"], limit=2**20)
    used = _json(root / "seal" / "consumed.json", a["consumption_sha256"])
    report = _json(root / "holdout" / "report.json", a["report_sha256"], limit=16*2**20)
    benchmark._validate_plan(plan)
    _verified_analysis(root, a, report, plan, seal)
    _require(plan["version"] == pilot_plan.VERSION and plan["synthetic_only"] is True
             and plan["code_revision"] == pilot_plan._revision()
             and encoded(plan["schedule"]) == encoded(pilot_plan._schedule())
             and seal["synthetic_only"] is True and seal["version"] == benchmark.VERSION
             and encoded(seal["plan"]) == encoded(plan) and seal["bootstrap"] == benchmark_metrics.BOOTSTRAP
             and encoded(seal["screen"]) == encoded(benchmark_metrics.SCREEN)
             and used["manifest_sha256"] == report["manifest_sha256"] == a["seal_sha256"]
             and report["kind"] == "synthetic-only" and report["plan_sha256"] == a["plan_sha256"]
             and SHA_RE.fullmatch(report["observations_sha256"]))
    frozen, consumed = (permissions._utc(datetime.fromisoformat(t))
                        for t in (seal["frozen_at"], used["consumed_at"]))
    _require(permissions._utc(plan["issued_at"]) <= frozen <= consumed <= permissions._utc(a["not_before"])
             and permissions._utc(a["expires_at"]) <= permissions._utc(plan["expires_at"]))
    inventory = seal["splits"]["holdout"]
    groups = {k: benchmark.SIZES["holdout"] for k in benchmark.STRATA}
    _require(inventory["groups_per_stratum"] == groups and inventory["groups"] == sum(groups.values())
             and inventory["cases"] == 2 * sum(groups.values())
             and SHA_RE.fullmatch(inventory["anchor_sha256"])
             and report["repeats"] == plan["repeats"] == pilot_plan.REPEATS
             and report["model_results"].keys() == set(train_local.VARIANTS))
    design = dict(cases=inventory["cases"], groups=inventory["groups"], repeats=pilot_plan.REPEATS,
                  bootstrap=benchmark_metrics.BOOTSTRAP, seed=benchmark.SEED, natural_review=True,
                  source="synthetic", independence_established=False, anchor_sha256=inventory["anchor_sha256"])
    candidate = report["model_results"][a["model_id"]]
    _score(candidate["scores"], inventory, dict(design, model_id=a["model_id"], manifest_sha256=a["seal_sha256"]))
    _score(candidate["corroborated"], inventory, design)
    _require(encoded(candidate["scores"]["overall"]["confusion"])
             == encoded(candidate["corroborated"]["overall"]["confusion"]))
    measured = candidate["resources"]
    _require(all(type(measured[k]) is int and measured[k] == design["cases"] * design["repeats"]
                 for k in ("attempts", "dispatched", "reaped", "accounted"))
             and measured["gpu_devices"] == 0 and 0 < measured["p99_ms"] <= Limits().wall_ms
             and 0 < measured["peak_scope_bytes"] <= Limits().memory_mib * 2**20
             and 0 < measured["max_input_bytes"] <= Limits().input_bytes
             and 0 < measured["max_output_bytes"] <= Limits().output_bytes)
    _require(plan["runner_sha256"] == a["runner_sha256"]
             and encoded(plan["budgets"]) == encoded(asdict(Limits()))
             and plan["timeout_seconds"] == Limits().wall_ms / 1000
             and plan["code"] == pilot_plan._code() and plan["environment"] == pilot_plan._environment())
    model = next(m for m in plan["candidates"] if m["model_id"] == a["model_id"])
    _require(all(model[k] == a[k] for k in ("model_sha256", "config_sha256", "prompt_sha256"))
             and model["inference_version"] == plan["version"]
             and model["model_family"] == ("multinomial NB" if model["model_id"] == "multinomial-nb" else "softmax")
             and SHA_RE.fullmatch(model["training_sha256"])
             and type(model["model_bytes"]) is int and 0 < model["model_bytes"] <= 2**20)
    code = plan["code"]
    _require(plan["runner_sha256"] == code["linear_worker.py"]
             and a["prompt_sha256"] == digest(train_local.INSTRUCTION.encode())
             and plan["verifier_sha256"] == digest(encoded([code["semantic.py"], code["semantic_rules.py"]]))
             and seal["seed"] == benchmark.SEED and seal["rubric_sha256"] == digest(encoded(_RUBRIC_V1)))
    # The common verifier checks every required fault, program digest and budget.
    _json(root / "preflight.json", plan["preflight_sha256"], limit=2**20)
    pilot_plan.verify_preflight(root / "preflight.json", plan["preflight_sha256"])
    return model


def _grant(a, ledger):
    """Check scope and overlap before even opening a query or document."""
    _window(a)
    grant = a["grant"]
    now = permissions._now()
    _require(ledger.sha256 == a["permission_sha256"]
             and permissions._utc(ledger.payload["issued_at"]) <= now
             and encoded(dict(ledger.grants[grant["grant_id"]])) == encoded(grant))
    keys = set(grant) - {"grant_id", "issued_revision", "fields", "not_before", "expires_at"}
    for key, other in ledger.grants.items():
        if (all(other[k] == grant[k] for k in keys) and set(grant["fields"]) <= set(other["fields"])):
            start, end = permissions._utc(other["not_before"]), permissions._utc(other["expires_at"])
            if revoked := ledger.revoked_at(key):
                end = min(end, permissions._utc(revoked["revoked_at"]))
            if key == grant["grant_id"]:
                _require(start <= now and now + _MARGIN < end)
            else:
                _require(start >= end or start > now + _MARGIN or end <= now)


def _view(root, ledger_path, output, a, ledger):
    g = a["grant"]
    sid = g["source_snapshot_id"]
    manifest = _read(root / sid / "manifest.json", 65536)
    metadata = _read(root / "metadata.json", 65536)
    snap, meta = permissions._loads(manifest), permissions._loads(metadata)
    _require(permissions.evaluation_manifest_sha256(snap, meta) == g["manifest_sha256"]
             and digest(encoded({k: v for k, v in snap.items() if k != "snapshot_id"})) == sid
             and snap["snapshot_id"] == meta["snapshot_id"] == sid
             and snap["kind"] == "smoke" and encoded(snap["document_count"]) == encoded(1)
             and encoded(snap["parse_status_counts"]) == encoded({"complete": 1})
             and not snap["source_type_counts"].get("restricted")
             and snap["corpus_sha256"] == meta["corpus_sha256"]
             and meta["dataset_id"] == g["dataset_id"] and meta["evaluation_protocol"] == "diagnostic_v1"
             and encoded([meta["query_count"], meta["qrel_count"]]) == encoded([1, 0])
             and meta["qrels_sha256"] == digest(b"") and not _read(root / "qrels.txt", 0))
    _grant(a, ledger)
    queries = _read(root / "queries.jsonl", 8192, pin=meta["queries_sha256"], single_row=True)
    query = permissions._loads(queries)
    _require(query["kind"] == "retrieval" and query["split"] == "dev" and query["qid"] == g["query_id"]
             and permissions.query_fingerprint(query) == g["query_sha256"])
    _grant(a, ledger)
    data = _read(root / sid / "documents.jsonl", 256*1024, pin=snap["corpus_sha256"], single_row=True)
    doc = permissions._loads(data)
    _require(doc["document_id"] == g["document_id"] and doc["source_id"] not in PRIVATE_SOURCES
             and doc["source_type"] in ("public_website", "public_api") and doc["parse_status"] == "complete")
    # Verify the very same bounded bytes through the normal gate. Reopening
    # the original paths here could import an unrelated replacement snapshot.
    with tempfile.TemporaryDirectory(dir=output) as temporary:
        stage = Path(temporary)
        for name, raw in (("queries", queries), ("metadata", metadata), ("qrels", b""),
                          (f"{sid}/manifest.json", manifest), (f"{sid}/documents.jsonl", data)):
            _write_private(stage / name, raw, before_write=lambda: _grant(a, ledger))
        gate = permissions.EvaluationPermissionGate.from_verified_files(
            snapshot_path=stage / sid, queries_path=stage / "queries", qrels_path=stage / "qrels",
            metadata_path=stage / "metadata", ledger_path=ledger_path, protocol="diagnostic_v1")
    decision = gate.authorize_pair(**{k: g[k] for k in (
        "query_id", "document_id", "actor_id", "actor_role", "execution_location", "purpose", "fields")})
    _require(decision.allowed and decision.grant_id == g["grant_id"]
             and decision.permission_sha256 == a["permission_sha256"])
    return gate.build_view(decision)


def _worker(root, a, model):
    raw = _read(root / (a["model_id"] + ".zlib"), model["model_bytes"], pin=a["model_sha256"])
    _require(len(raw) == model["model_bytes"])
    spec = train_local.pinned(a["model_id"], raw, expected_model_sha256=a["model_sha256"],
                              expected_runner_sha256=a["runner_sha256"], expected_prompt_sha256=a["prompt_sha256"])
    weights = linear_worker.decode_model(raw)
    _require(spec.config_sha256 == a["config_sha256"] and weights["training_sha256"] == model["training_sha256"])
    return spec


def run(*, approval, approval_sha256, experiment, inputs, ledger, output):
    """Execute once in an approved private destination. Nothing issues or broadens a grant."""
    a = _approval(approval, approval_sha256, dict(experiment=experiment, inputs=inputs, ledger=ledger, output=output))
    _private_directory(output.parent)
    _require(not output.exists() and not output.is_relative_to(pilot_plan.ROOT.resolve()))
    model = _qualification(experiment, a)
    _require(ledger.is_file() and ledger.with_name(ledger.name + ".lock").is_file())
    with permissions.locked_permission_ledger(ledger, nonblocking=True, max_bytes=Limits().ledger_bytes) as grants:
        _grant(a, grants)
        output.mkdir(mode=0o700, exist_ok=False)
        view = _view(inputs, ledger, output, a, grants)
        _grant(a, grants)
        spec = _worker(experiment, a, model)
    # The real runtime holds short revocable leases during dispatch. Do not
    # keep the admission lock while a worker is running.
    _window(a)
    run_id = a["approval_id"]
    store, head = append_runs(output / "trace", view.gate, [(run_id, view, spec, None)], run_id)
    export = store.export(output / "export", expected_chain_sha256=head)
    with view.lease() as (_, deadline):
        schedule = _read(output / "trace" / "schedule.json", 65536)
        metrics = _read(output / "trace" / (run_id + ".metrics.json"), 65536)
        _require(permissions._loads(metrics)["receipt_sha256"] == store.batch.runs[0].receipt_sha256)
        receipt = encoded(dict(version=VERSION, approval_sha256=approval_sha256,
                               plan_sha256=a["plan_sha256"], seal_sha256=a["seal_sha256"],
                               report_sha256=a["report_sha256"], replay_sha256=a["replay_sha256"],
                               schedule_sha256=digest(schedule), metrics_sha256=digest(metrics),
                               retain_until=a["retain_until"], batch=asdict(store.batch),
                               head=head, export_sha256=export))
        _write_private(output / "receipt.json", receipt,
                       before_write=lambda: _require(permissions._now() < deadline))
    return digest(receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("approval", "experiment", "inputs", "ledger", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--approval-sha256", required=True)
    args = parser.parse_args()
    try:
        pin = run(**vars(args))
    except Exception:
        # No paths, identifiers, source text, worker stderr or tracebacks.
        parser.exit(2, "Local pilot not completed. Check the private authorization and frozen inputs.\n")
    print(json.dumps({"receipt_sha256": pin}))


if __name__ == "__main__":
    main()
