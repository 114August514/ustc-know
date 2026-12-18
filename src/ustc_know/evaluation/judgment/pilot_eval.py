"""Trusted synthetic custodian. The worker never receives labels, rows or splits."""
from collections import defaultdict
from dataclasses import asdict, replace
import json
from pathlib import Path
import tempfile
import time

from ustc_know.corpus.snapshot import digest, encoded
from . import benchmark, permissions
from .adapter import AdapterIdentity, JudgeProposal, validate_proposal, prepare_judge_request
from .isolation import PilotFailure, Metrics
from .pilot_inputs import _build_synthetic, TRIAL_ACTOR
from .pilot_metrics import resources, citation_metrics, paired_comparison
from .pilot_plan import load_bundle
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


def _validate_observation(view, spec, run_id, row):
    if row["id"] != run_id:
        raise ValueError("execution schedule changed")
    counters = Metrics(**row["metrics"])
    if row.get("failure"):
        if set(row) != {"id", "failure", "metrics"} or row["failure"] in ("insufficient", "conflict"):
            raise ValueError("failed attempt cannot be graded")
        return row["failure"], None
    if (set(row) != {"id", "metrics", "proposal", "receipt", "diagnostics", "semantic"}
            or counters.reaped is not True or counters.dispatched is not True
            or counters.scope_cpu_ms is None or not counters.scope_peak_bytes
            or counters.written_bytes != counters.input_bytes or counters.error_bytes
            or counters.output_bytes > spec.limits.output_bytes
            or not 0 < counters.elapsed_ms <= spec.limits.wall_ms):
        raise ValueError("unconfirmed or late execution")
    proposal = JudgeProposal(**row["proposal"])
    diag = verify_evidence(view, proposal)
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


def _observe(view, spec, run_id):
    try:
        result = execute(view, spec, run_id=run_id)
    except PilotFailure as error:
        if error.code in ("quarantined", "cleanup_failed"):
            raise
        return dict(id=run_id, metrics=asdict(error.metrics), failure=error.code)
    semantic = verify_semantic(view, result.proposal, result.diagnostics)
    if result.receipt["authorized_at"] != view.decision.checked_at:
        raise PermissionError("execution receipt does not identify the authorized view")
    return dict(id=run_id, metrics=asdict(result.metrics), receipt=result.receipt,
                proposal=json.loads(_canonical_proposal(result.proposal)),
                diagnostics=asdict(result.diagnostics), semantic=semantic.to_dict())


def _evaluation(plan, specs, cases, root, *, seal=None, replay=None):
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
    # Sequentially balance startup position; no stochastic retries on failures.
    for i, case in enumerate(cases):
        with tempfile.TemporaryDirectory() as temp:
            inputs = _build_synthetic(Path(temp) / "fixture", case.anchor, candidates + [TRIAL_ACTOR],
                                      issued_at=plan["issued_at"], expires_at=plan["expires_at"])
            views = {name:inputs.view(name) for name in candidates}
            control = inputs.view(TRIAL_ACTOR)
            for r in range(repeats):
                order = (i + r) % len(candidates)
                position = case.anchor_id, r
                for name in candidates[order:] + candidates[:order]:
                    spec, view = specs[name], views[name]
                    run_id = f"{name}.{case.anchor_id}.{r}"
                    if observations is None:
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
                        cross_dispatch[name][key] = isinstance(other, JudgeProposal)
                        cross[name][key] = (check_semantic_review(
                            control, claim, diagnostic, views[name], other)
                            if isinstance(other, JudgeProposal) else other)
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
    if any(_digest_file(scores_dir / (k + ".json")) != expected for k, expected in schedule.items()):
        raise ValueError("observation changed during scoring")
    report["observations_sha256"] = digest(encoded(schedule))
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


def evaluate(root, plan_sha256, *, seal=None, replay_pin=None):
    plan, specs = load_bundle(root, plan_sha256)
    location = root / ("holdout" if seal else "dev")
    previous = None
    if not replay_pin and location.exists():
        raise FileExistsError("refuse to rerun or overwrite existing observations")
    if replay_pin:
        raw = (location / "report.json").read_bytes()
        if digest(raw) != replay_pin:
            raise ValueError("report differs from trusted pin")
        previous = json.loads(raw)
    if seal:
        manifest = json.loads(benchmark._read_manifest(root / "seal", seal))
        if encoded(manifest["plan"]) != encoded(plan):
            raise ValueError("unregistered plan")
        if previous is not None:
            # Recompute the sealed references for scoring only. No re-opening or inference.
            regenerated, rows = benchmark._prepare(plan, manifest["frozen_at"])
            if digest(regenerated) != seal or previous["manifest_sha256"] != seal:
                raise ValueError("archived references or inputs changed")
        else:
            rows = benchmark.open_holdout(root / "seal", seal)
    else:
        rows = benchmark.cases("dev")
    if previous is None:
        location.mkdir(mode=0o700, exist_ok=False)
    replay = None if previous is None else _ordered(location, rows, list(specs), plan["repeats"] if seal else 1)
    report, seconds = _evaluation(plan, specs, rows, root, seal=seal, replay=replay)
    report["plan_sha256"] = plan_sha256
    if previous is not None:
        if encoded(report) != encoded(previous):
            raise ValueError("replay differs from archived results")
    else:
        benchmark._private_write(location / "report.json", encoded(report))
    return digest(encoded(report)), seconds
