"""Trusted synthetic custodian. The worker never receives labels, rows or splits."""
from collections import defaultdict
from dataclasses import asdict, replace
import json
import math
from pathlib import Path
import tempfile
import time

from ustc_know.corpus.snapshot import digest, encoded
from . import benchmark, benchmark_custody, permissions
from .adapter import AdapterIdentity, JudgeProposal, SHA_RE, validate_proposal, prepare_judge_request
from .isolation import PilotFailure, Metrics
from .pilot_inputs import _build_synthetic, _SealedRegistry, TRIAL_ACTOR
from .provenance import _check_invalid
from .pilot_metrics import resources, citation_metrics, paired_comparison
from .pilot_plan import check_window, load_bundle
from .runtime import execute
from .semantic import verify_semantic, check_semantic_review
from .verification import verify_evidence, _canonical_proposal

_TRIAL = AdapterIdentity(TRIAL_ACTOR, digest(b"fixed/adversarial-claim-v1"))


def _challenge(view, trial):
    """Reference probes go only to the independent verifier, never to a judge."""
    request = prepare_judge_request(view)
    proposal = replace(validate_proposal(request, trial.payload, _TRIAL),
                       grant_id=view.decision.grant_id,
                       permission_sha256=view.decision.permission_sha256)
    diag = verify_evidence(view, proposal)
    if diag.literal != "pass":
        raise ValueError("invalid verification control")
    return proposal, diag, verify_semantic(view, proposal, diag)


def _attempt_sha(view, spec, run_id, row):
    # Technical failures have no proposal. Bind them to the same task scope
    # and measured host status before archiving the complete schedule.
    return digest(encoded(dict(
        run_id=run_id, config_sha256=spec.config_sha256, grant_id=view.decision.grant_id,
        input_view_sha256=view.input_view_sha256, permission_sha256=view.decision.permission_sha256,
        result={k:v for k,v in row.items() if k != "attempt_sha256"})))


def _validate_observation(view, spec, run_id, row):
    if row["id"] != run_id:
        raise ValueError("execution schedule changed")
    if row.get("attempt_sha256") != _attempt_sha(view, spec, run_id, row):
        raise ValueError("execution receipt does not match this scheduled observation")
    row = dict(row)
    del row["attempt_sha256"]
    counters = Metrics(**row["metrics"])
    if set(row["metrics"]) != set(asdict(counters)):
        raise ValueError("incomplete measurements")
    _check_measurements(counters, spec.limits, success="failure" not in row)
    if row.get("failure"):
        if set(row) != {"id", "failure", "metrics"} or row["failure"] not in {
                "timeout", "busy", "cancelled", "input_limit", "stdout_limit", "stderr_limit",
                "wrong_actor", "expiring_grant", "authorization_changed", "authorization_failed",
                "isolation_failed", "worker_failed", "startup_failed", "worker_stderr", "resource_limit",
                "noncanonical_result", "scope_limits", "unsupported_runtime", "scope_missing", "unexpected_scope"}:
            raise ValueError("failed attempt cannot be graded")
        return row["failure"], None
    if set(row) != {"id", "metrics", "proposal", "receipt", "diagnostics", "semantic"}:
        raise ValueError("malformed observation")
    proposal = JudgeProposal(**row["proposal"])
    diag = verify_evidence(view, proposal)
    if diag.disposition == "invalid":
        _check_invalid(proposal)
    elif proposal.status == "judged" and diag.literal != "pass":
        raise ValueError("judged observation failed literal verification")
    times = {field:row["receipt"][field] for field in ("authorized_at", "started_at", "finished_at")}
    with view.lease() as (_, expires):
        now = permissions._now()
        # Reconstructed synthetic views have a fresh check time; the original
        # timestamps must resolve to the same actor/grant at all checkpoints.
        timeline = [*map(permissions._utc, times.values()), now]
        if timeline != sorted(timeline) or now >= expires:
            raise ValueError("inconsistent execution chronology")
    with view.gate._locked_ledger() as ledger:
        for timestamp in timeline[:-1]:
            decision = view.gate._decide(view.decision.request, *view.gate._pair(view.decision.request),
                                         ledger=ledger, now=timestamp, make_event=False)
            if (not decision.allowed or decision.grant_id != view.decision.grant_id
                    or decision.permission_sha256 != view.decision.permission_sha256
                    or decision.valid_until <= timeline[2]):
                raise PermissionError("execution outside permitted window")
    receipt = dict(run_id=run_id, model_id=spec.model_id, model_sha256=spec.model_sha256,
                   **times,
                   runner_sha256=spec.runner_sha256, prompt_sha256=spec.prompt_sha256,
                   config_sha256=spec.config_sha256, grant_id=view.decision.grant_id,
                   input_view_sha256=view.input_view_sha256,
                   permission_sha256=view.decision.permission_sha256,
                   proposal_sha256=diag.proposal_sha256)
    if (proposal.prompt_sha256 != spec.prompt_sha256 or diag.proposal_sha256 is None
            or encoded(receipt) != encoded(row["receipt"])
            or encoded(asdict(diag)) != encoded(row["diagnostics"])):
        raise ValueError("execution identity, canonical proposal or diagnostics changed")
    semantic = verify_semantic(view, proposal, diag)
    if encoded(semantic.to_dict()) != encoded(row["semantic"]):
        raise ValueError("semantic replay changed")
    return proposal, semantic


def _check_measurements(counters, limits, *, success):
    def nonnegative(value):
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    readings = (counters.cpu_ms, counters.scope_cpu_ms, counters.startup_ms)
    if (any(type(x) is not bool for x in (counters.dispatched, counters.reaped))
            or any(type(x) is not int or x < 0 for x in
                   (counters.input_bytes, counters.written_bytes, counters.output_bytes, counters.error_bytes))
            or any(x is not None and not nonnegative(x) for x in readings)
            or any(x is not None and (type(x) is not int or x <= 0)
                   for x in (counters.max_rss_kib, counters.scope_peak_bytes))
            or not 0 <= counters.written_bytes <= counters.input_bytes
            or not nonnegative(counters.elapsed_ms)
            or (counters.dispatched and not counters.reaped)):
        raise ValueError("inconsistent execution measurements")
    if success and (not counters.reaped or not counters.dispatched
            or any(not x for x in readings) or not counters.max_rss_kib
            or not counters.scope_peak_bytes or counters.scope_peak_bytes > limits.memory_mib * 2**20
            or not counters.startup_ms <= counters.elapsed_ms <= limits.wall_ms
            or not 0 < counters.input_bytes <= limits.input_bytes
            or counters.written_bytes != counters.input_bytes or counters.error_bytes
            or not 0 < counters.output_bytes <= limits.output_bytes):
        raise ValueError("unconfirmed or late execution")


def _observe(view, spec, run_id):
    try:
        result = execute(view, spec, run_id=run_id)
    except PilotFailure as error:
        if error.code in ("quarantined", "cleanup_failed"):
            raise
        row = dict(id=run_id, metrics=asdict(error.metrics), failure=error.code)
        return dict(row, attempt_sha256=_attempt_sha(view, spec, run_id, row))
    semantic = verify_semantic(view, result.proposal, result.diagnostics)
    if result.receipt["authorized_at"] != view.decision.checked_at:
        raise PermissionError("execution receipt does not identify the authorized view")
    row = dict(id=run_id, metrics=asdict(result.metrics), receipt=result.receipt,
               proposal=json.loads(_canonical_proposal(result.proposal)),
               diagnostics=asdict(result.diagnostics), semantic=semantic.to_dict())
    return dict(row, attempt_sha256=_attempt_sha(view, spec, run_id, row))


def _cross_review(view, claim, diagnostic, other_view, other):
    if not isinstance(other, JudgeProposal):
        return other, False
    if other.validation_error or other.host_exception or (
            other.status == "unjudged" and other.reason_code not in ("insufficient", "conflict")):
        return "invalid_output", False
    return check_semantic_review(view, claim, diagnostic, other_view, other), True


def _evaluation(plan, specs, cases, root, *, seal=None, replay=None, registry=None):
    started = time.monotonic()
    grades, reviews, measurements, dispatched, cross = (defaultdict(dict) for _ in range(5))
    probes = {}
    probe_dispatched = {}
    schedule = {}
    cross_dispatch = defaultdict(dict)
    observations = iter(replay) if replay is not None else None
    candidates = list(specs)
    repeats = plan["repeats"] if seal else 1
    scores_dir = root / ("holdout" if seal else "dev")
    if (len({case.anchor_id for case in cases}) != len(cases) or
            len(cases) != (plan["schedule"]["cases"] if seal else 80)
            or list(specs) != plan["schedule"]["variants"]):
        raise ValueError("unregistered schedule")
    plan_pin = digest(encoded(plan))
    claims = {}
    # Sequentially balance startup position; no stochastic retries on failures.
    for i, case in enumerate(cases):
        with tempfile.TemporaryDirectory() as temp:
            inputs = _build_synthetic(Path(temp) / "fixture", case.anchor, candidates + [TRIAL_ACTOR],
                                      issued_at=plan["issued_at"], expires_at=plan["expires_at"],
                                      registry=registry)
            views = {name:inputs.view(name) for name in candidates}
            control = inputs.view(TRIAL_ACTOR)
            for r in range(repeats):
                order = (i + r) % len(candidates)
                position = case.anchor_id, r
                for name in candidates[order:] + candidates[:order]:
                    spec, view = specs[name], views[name]
                    run_id = f"{name}.{case.anchor_id}.{r}"
                    claim_path = scores_dir / (run_id + ".claim")
                    assignment = encoded(dict(plan=plan_pin, seal=seal, run_id=run_id,
                                              config=spec.config_sha256, input=view.input_view_sha256,
                                              ledger=view.decision.permission_sha256, grant=view.decision.grant_id))
                    if run_id in claims:
                        raise ValueError("duplicate scheduled execution")
                    claims[run_id] = digest(assignment)
                    if observations is None:
                        benchmark._private_write(claim_path, assignment)
                        row = _observe(view, spec, run_id)
                        benchmark._private_write(scores_dir / (run_id + ".json"), encoded(row))
                    else:
                        row = next(observations)
                    schedule[run_id] = digest(encoded(row))
                    value, checked = _validate_observation(view, spec, run_id, row)
                    grades[name][position] = value
                    measurements[name][run_id] = row["metrics"]
                    dispatched[name][position] = row["metrics"]["dispatched"]
                    if getattr(value, "status", None) == "judged":
                        reviews[name][position] = checked
                # Only after all blind calls finish do we load the candidate assertions.
                for trial in benchmark.verifier_trials(case):
                    key = trial.trial_id, r
                    claim, diagnostic, verdict = _challenge(control, trial)
                    probes[key] = verdict
                    probe_dispatched[key] = True
                    for name in candidates:
                        other = grades[name][position]
                        cross[name][key], cross_dispatch[name][key] = _cross_review(
                            control, claim, diagnostic, views[name], other)
        if observations is None and (i+1) % 40 == 0:
            print(f"completed {i+1}/{len(cases)} synthetic groups of calls", flush=True)
    if observations is not None and next(observations, None) is not None:
        raise ValueError("extra execution outside the frozen schedule")
    report = {"kind":"synthetic-only", "model_results":{}, "repeats":repeats,
              "paired":paired_comparison(cases, grades, repeats)}
    for name in candidates:
        kwargs = dict(natural=reviews[name], dispatched=dispatched[name],
                      verifier_dispatched=probe_dispatched)
        if seal:
            baseline = benchmark.score_frozen(root / "seal", seal, cases, grades[name], probes,
                                              model_id=name, **kwargs)
        else:
            baseline = benchmark.score(cases, grades[name], probes, repeats=repeats, **kwargs)
        kwargs["verifier_dispatched"] = cross_dispatch[name]
        combined = benchmark.score(cases, grades[name], cross[name], repeats=repeats, **kwargs)
        report["model_results"][name] = dict(
            scores=baseline, corroborated=combined,
            evidence=citation_metrics(cases, grades[name], reviews[name], repeats),
            resources=resources(list(measurements[name].values())))
    expected_files = {k + suffix for k in schedule for suffix in (".json", ".claim")}
    if observations is not None:
        expected_files.add("report.json")
        if (scores_dir / "replay.json").exists():
            expected_files.add("replay.json")
    if (set(p.name for p in scores_dir.iterdir()) != expected_files
            or any(_digest_file(scores_dir / (k + ".json")) != expected for k, expected in schedule.items())
            or any(_digest_file(scores_dir / (k + ".claim")) != expected for k, expected in claims.items())):
        raise ValueError("observation changed during scoring")
    report["observations_sha256"] = digest(encoded({"scheduled":claims, "observed":schedule}))
    report["manifest_sha256"] = seal
    return report, round(time.monotonic() - started, 3)


def _digest_file(path):
    return digest(path.read_bytes())


def _ordered(root, rows, names, repeats):
    for i, row in enumerate(rows):
        for r in range(repeats):
            order = (i + r) % len(names)
            for name in names[order:] + names[:order]:
                run_id = f"{name}.{row.anchor_id}.{r}"
                yield json.loads((root / (run_id + ".json")).read_bytes())


def evaluate(root, plan_sha256, *, mode, seal=None, replay_pin=None, credential=None):
    if (mode not in ("dev", "test", "replay") or (mode == "replay") != (replay_pin is not None)
            or mode == "test" and seal is None or mode == "dev" and seal is not None
            or (seal is not None) != (credential is not None)):
        raise ValueError("unexpected operation or missing experimental pins")
    for value in (plan_sha256, seal, replay_pin):
        if value is not None and (type(value) is not str or not SHA_RE.fullmatch(value)):
            raise ValueError("missing or malformed verification pin")
    plan, specs = load_bundle(root, plan_sha256)
    replaying = mode == "replay"
    location = root / ("holdout" if seal else "dev")
    previous = None
    registry = None
    custody = None
    if not replaying and (location.exists() or location.is_symlink()):
        raise FileExistsError("refuse to rerun or overwrite existing observations")
    if replaying:
        raw = (location / "report.json").read_bytes()
        if digest(raw) != replay_pin:
            raise ValueError("report differs from trusted pin")
        previous = permissions._loads(raw)
        if (not isinstance(previous, dict) or previous.get("kind") != "synthetic-only"
                or previous.get("manifest_sha256") != seal or previous.get("plan_sha256") != plan_sha256
                or not isinstance(previous.get("model_results"), dict)
                or set(previous["model_results"]) != set(specs)):
            raise ValueError("invalid replay report")
    if seal:
        manifest = json.loads(benchmark._read_manifest(root / "seal", seal))
        if encoded(manifest["plan"]) != encoded(plan):
            raise ValueError("unregistered plan")
        if replaying:
            custody = benchmark_custody.verify_replay(root, seal, credential)
            # Recompute the sealed references for scoring only. No re-opening or inference.
            regenerated, rows = benchmark._prepare(plan, manifest["frozen_at"])
            if digest(regenerated) != seal or previous["manifest_sha256"] != seal:
                raise ValueError("archived references or inputs changed")
        elif mode == "test":
            check_window(plan, formal=True)
            rows = benchmark_custody.open_registered(root, seal, credential)
            custody = benchmark_custody.verify_replay(root, seal, credential)
        registry = _SealedRegistry(rows, root, seal, credential)
    else:
        rows = benchmark.cases("dev")
    if not replaying:
        location.mkdir(mode=0o700, exist_ok=False)
    replay = _ordered(location, rows, list(specs), plan["repeats"] if seal else 1) if replaying else None
    report, seconds = _evaluation(plan, specs, rows, root, seal=seal, replay=replay, registry=registry)
    report["plan_sha256"] = plan_sha256
    report["custody"] = custody
    if replaying:
        if encoded(report) != encoded(previous):
            raise ValueError("replay differs from archived results")
        replay_receipt = encoded(dict(version="pilot-replay-1", report_sha256=replay_pin,
                                      plan_sha256=plan_sha256, seal_sha256=seal,
                                      observations_sha256=report["observations_sha256"], custody=custody))
        target = location / "replay.json"
        if target.exists():
            if target.read_bytes() != replay_receipt:
                raise ValueError("unexpected replay receipt")
        else:
            benchmark._private_write(target, replay_receipt)
    else:
        benchmark._private_write(location / "report.json", encoded(report))
    return digest(encoded(report)), seconds
