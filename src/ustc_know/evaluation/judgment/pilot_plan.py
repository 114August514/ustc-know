"""Pre-registration for a synthetic, offline CPU-only model experiment."""
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import platform
import sys

from ustc_know.corpus.snapshot import digest, encoded
from . import linear_worker
from .benchmark import _private_write
from .isolation import Limits
from .train_local import VARIANTS, INSTRUCTION, fit_candidates, pinned

HERE = Path(__file__).parent
ROOT = HERE.parents[3]
VERSION = "cpu-policy-pilot-1"
REPEATS = 3
FAULTS = {
    "blocked_input":"timeout", "cancel":"cancelled", "control":"ok", "crash":"worker_failed",
    "descendant":"timeout", "exit_cancel":"cancelled", "expire":"authorization_changed",
    "host_exit":"empty_scope", "ignore_term":"timeout", "invalid_bytes":"invalid",
    "late":"timeout", "memory_limit":"worker_failed", "overlap":"cancelled",
    "partial_revoke":"authorization_changed", "recovery":"ok", "revoke":"authorization_changed",
    "revoke_stall":"authorization_changed", "rollback":"authorization_changed", "stall":"timeout",
    "startup_cancel":"cancelled", "stderr_flood":"stderr_limit", "stdout_flood":"stdout_limit",
    "task_limit":"resource_limit",
}


def _hash(path):
    return digest(Path(path).read_bytes())


def _code():
    sources = ("runtime.py", "isolation.py", "permissions.py", "adapter.py", "verification.py",
               "semantic.py", "semantic_rules.py", "linear_worker.py", "train_local.py",
               "pilot_inputs.py", "pilot_plan.py", "pilot_eval.py", "pilot_metrics.py",
               "pilot_chain.py", "pilot_controls.py", "provenance.py", "schema.py", "evaluation-permissions-v1.schema.json",
               "judge-proposal-v1.schema.json", "benchmark_open.py", "benchmark_materials.py",
               "benchmark.py", "benchmark_metrics.py")
    result = {name:_hash(HERE / name) for name in sources}
    for relative in ("scripts/local_judge.py", "uv.lock", "tests/fixtures/judgment/synthetic-anchors-v1.jsonl",
                     "src/ustc_know/evaluation/ir.py",
                     "src/ustc_know/evaluation/saved.py", "src/ustc_know/corpus/snapshot.py"):
        result[relative] = _hash(ROOT / relative)
    return result


def verify_preflight(path, expected):
    raw = Path(path).read_bytes()
    if digest(raw) != expected:
        raise ValueError("unrecognized preflight receipt")
    flight = json.loads(raw)
    expected_sources = {p.name:_hash(p) for p in (HERE / "isolation.py", HERE / "runtime.py",
                        HERE / "permissions.py", ROOT / "tests/pilot_faults.py")}
    if (flight["kind"] != "synthetic-workers" or flight["preflight_version"] != "pilot-faults-1"
            or flight["sources"] != expected_sources or set(flight["cases"]) != set(FAULTS)
            or encoded(flight["limits"]) != encoded(asdict(Limits()))
            or flight["intervention_limit_ms"] != 200):
        raise ValueError("preflight profile mismatch")
    for key, wanted in FAULTS.items():
        row = flight["cases"][key]
        if (type(row["count"]) is not int or row["count"] < 20 or row["expected"] != wanted
                or not 0 < row["max_elapsed_ms"] <= (500 if key == "host_exit" else 900)
                or not 0 <= row.get("max_intervention_ms", 0) <= 200
                or (key in {"cancel", "expire", "rollback", "revoke", "revoke_stall", "partial_revoke",
                            "overlap"} and not row.get("max_intervention_ms"))):
            raise ValueError("incomplete preflight cases")
    return flight


def _environment():
    import numpy
    import scipy
    programs = {"python":sys.executable, "bwrap":"/usr/bin/bwrap",
                "scoper":"/usr/bin/systemd-run", "prlimit":"/usr/bin/prlimit"}
    return {"kernel":platform.release(), "architecture":platform.machine(),
            "versions":{"python":platform.python_version(), "numpy":numpy.__version__,
                        "scipy":scipy.__version__},
            "tools":{k:_hash(v) for k,v in programs.items()},
            "cpu_cores":os.cpu_count(), "worker_devices":"single CPU quota; no GPU"}


def create_bundle(root, preflight, preflight_sha256):
    """Keep model weights and working artifacts outside the source checkout."""
    verify_preflight(preflight, preflight_sha256)
    if root.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("store the experiment outside the repository")
    if os.getenv("OPENBLAS_NUM_THREADS") != "1" or os.getenv("OMP_NUM_THREADS") != "1":
        raise ValueError("fit with OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1")
    root.mkdir(mode=0o700, exist_ok=False)
    _private_write(root / "preflight.json", Path(preflight).read_bytes())
    files = _code()
    runner_sha = _hash(linear_worker.__file__)
    plan = {
        "version": VERSION, "synthetic_only": True, "code":files,
        "verifier_sha256":digest(encoded([files["semantic.py"], files["semantic_rules.py"]])),
        "runner_sha256":runner_sha, "preflight_sha256":preflight_sha256,
        "environment":_environment(), "budgets":asdict(Limits()),
        "timeout_seconds":Limits().wall_ms / 1000, "retries":0, "repeats":REPEATS,
        "schedule":"case order, rotate variant by case and repetition",
        "secondary_comparison":"logit-conditions minus logit-pair; paired correct grade and claim, descriptive",
        "candidates":[], "primary_comparison":"logit-pair minus logit-lexical",
        "pair_unit":"whole scenario group stratified by policy category",
        "selection":"Screen only. No deployment. Macro F1 improvement only if paired CI lower bound > 0.",
        "review":"policy grammar on fixed trials and natural claims, plus blind-model corroboration",
        "claim_alignment":"exact train-vocabulary template and extracted argument, counted only with right grade",
        "scope":"Fictional policies only. No real document, trust promotion or release.",
    }
    now = datetime.now(timezone.utc).replace(microsecond=0)
    plan["issued_at"] = now.isoformat().replace("+00:00", "Z")
    plan["expires_at"] = (now + timedelta(days=7)).isoformat().replace("+00:00", "Z")
    for name, weights in fit_candidates().items():
        spec = pinned(name, weights, expected_model_sha256=digest(weights),
                      expected_runner_sha256=runner_sha, expected_prompt_sha256=digest(INSTRUCTION.encode()))
        _private_write(root / (name + ".zlib"), weights)
        plan["candidates"].append({
            "model_id":name, "model_family":"multinomial NB" if name == "multinomial-nb" else "softmax",
            "model_sha256":spec.model_sha256, "model_bytes":len(weights),
            "training_sha256":linear_worker.decode_model(weights)["training_sha256"],
            "quantization":"decimal coefficients rounded to 7 places, zlib",
            "inference_version":VERSION, "prompt_sha256":spec.prompt_sha256,
            "config_sha256":spec.config_sha256, "sampling":"deterministic argmax",
        })
    raw = encoded(plan)
    _private_write(root / "plan.json", raw)
    return digest(raw)


def load_bundle(root, plan_sha256):
    """Require an independently retained pin. Do not learn expected IDs from a worker."""
    raw = (root / "plan.json").read_bytes()
    if digest(raw) != plan_sha256:
        raise ValueError("unexpected experiment plan")
    plan = json.loads(raw)
    if (plan["version"] != VERSION or plan["synthetic_only"] is not True
            or plan["code"] != _code() or plan["environment"] != _environment()
            or [c["model_id"] for c in plan["candidates"]] != list(VARIANTS)
            or plan["retries"] or plan["repeats"] != REPEATS
            or plan["budgets"] != asdict(Limits()) or plan["timeout_seconds"] != Limits().wall_ms / 1000):
        raise ValueError("unregistered execution environment or profile")
    verify_preflight(root / "preflight.json", plan["preflight_sha256"])
    workers = {}
    for item in plan["candidates"]:
        name = item["model_id"]
        weight_file = root / (name + ".zlib")
        if weight_file.stat().st_size != item["model_bytes"] or item["model_bytes"] > 1024 ** 2:
            raise ValueError("unexpected model artifact size")
        spec = pinned(name, weight_file.read_bytes(),
                      expected_model_sha256=item["model_sha256"], expected_runner_sha256=plan["runner_sha256"],
                      expected_prompt_sha256=item["prompt_sha256"])
        if spec.config_sha256 != item["config_sha256"]:
            raise ValueError("unregistered model configuration")
        workers[name] = spec
    return plan, workers
