"""The same private, append-only evidence path for replay and the synthetic smoke test."""
from dataclasses import asdict
import json

from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.ir import _git_identity, evaluate_dataset
from ustc_know.evaluation.saved import score_pilot_run
from ustc_know.retrieval.analyzer import QUERY_PLAN_VERSION, ANALYZER_VERSION
from ustc_know.retrieval.sqlite import SQLiteRetrieval, build_index
from .pilot_inputs import _build_synthetic
from .pilot_eval import _check_measurements
from .pilot_plan import load_bundle
from .provenance import PilotBatch, PilotRun, PilotStore, _write_private, _read_private
from . import permissions
from .permissions import ID_RE, AuthorizedView
from .runtime import WorkerSpec
from .runtime import execute
from .semantic import verify_semantic


def append_runs(directory, gate, jobs, batch_id, *, require_support=False, check=None):
    """Pin each supervisor receipt before giving anything to the event writer."""
    jobs = tuple(jobs)
    if not jobs or not ID_RE.fullmatch(batch_id):
        raise ValueError("invalid execution batch")
    planned, primary, reviewed = {}, set(), set()
    for run_id, view, spec, review_of in jobs:
        if (not ID_RE.fullmatch(run_id) or run_id in planned or type(view) is not AuthorizedView
                or type(spec) is not WorkerSpec or view.gate is not gate
                or spec.model_id != view.decision.request.actor_id
                or view.decision.request.execution_location != "local_model"
                or view.decision.request.actor_role != "local_model"):
            raise ValueError("invalid or duplicate scheduled run")
        view.revalidate()
        request = view.decision.request
        pair = request.query_id, request.document_id
        if review_of is None:
            if pair in primary:
                raise ValueError("duplicate primary pair")
            primary.add(pair)
        else:
            if review_of not in planned or review_of in reviewed:
                raise ValueError("review requires an unconsumed primary")
            parent, origin, ancestor = planned[review_of]
            if (ancestor is not None or origin.model_id == spec.model_id
                    or origin.model_sha256 == spec.model_sha256
                    or parent.input_view_sha256 != view.input_view_sha256
                    or parent.decision.permission_sha256 != view.decision.permission_sha256
                    or parent.decision.grant_id == view.decision.grant_id
                    or parent.decision.request.fields != request.fields):
                raise ValueError("review needs the same projection and another model")
            reviewed.add(review_of)
        planned[run_id] = view, spec, review_of

    # One reservation covers the complete immutable schedule, including failed runs.
    directory.mkdir(mode=0o700, exist_ok=False)
    schedule = encoded([
        dict(run_id=key, review_of=parent, config_sha256=spec.config_sha256,
             grant_id=view.decision.grant_id, input_view_sha256=view.input_view_sha256,
             permission_sha256=view.decision.permission_sha256)
        for key, (view, spec, parent) in planned.items()])
    _write_private(directory / "schedule.json", schedule, before_write=check)
    file_pins = {"schedule.json":digest(schedule)}
    runs = []
    items = []
    for run_id, view, spec, review_of in jobs:
        if check:
            check()
        execution = execute(view, spec, run_id=run_id)
        _check_measurements(execution.metrics, spec.limits, success=True)
        metrics = encoded({
            "receipt_sha256":digest(encoded(execution.receipt)),
            "measurements":asdict(execution.metrics)})
        name = run_id + ".metrics.json"
        with view.lease() as (_, until):
            def validate_write():
                if check:
                    check()
                if permissions._now() >= until:
                    raise PermissionError("grant expired before host measurement commit")
            _write_private(directory / name, metrics, before_write=validate_write)
        file_pins[name] = digest(metrics)
        pins = PilotRun(run_id, spec.model_id, spec.model_sha256, spec.prompt_sha256,
                        spec.runner_sha256, spec.config_sha256,
                        digest(encoded(execution.receipt)), review_of)
        items.append((view, execution))
        runs.append(pins)
    batch = PilotBatch(batch_id, gate.manifest_sha256, jobs[0][1].decision.permission_sha256,
                       tuple(runs), require_support=require_support)
    store = PilotStore(directory, gate=gate, batch=batch)
    for view, result in items:
        if check:
            check()
        semantic = verify_semantic(view, result.proposal, result.diagnostics)
        head = store.append(view, result.proposal, result.diagnostics, receipt=result.receipt,
                            semantic=semantic)
    events = store.replay(expected_chain_sha256=head)
    if len(events) != len(runs):
        raise ValueError("incomplete pilot execution trace")
    return store, head, file_pins


def _smoke_anchor(scenario="keyword"):
    # This short, exact query exercises the real SQLite ranking adapter.
    # It is a wiring test, not a retrieval or model quality measurement.
    query = {"keyword": "青云竞赛报名", "deadline": "青云竞赛报名截止时间",
             "single": "青云竞赛报名截止时间"}[scenario]
    return dict(query=dict(text=query, filters={}, as_of="2026-04-30"),
                document=dict(title="青云竞赛报名通知", published_date="2026-04-10",
                              source_name="Synthetic Anchor Corpus", body_completeness="complete",
                              body="青云竞赛报名截止时间为2026年5月10日17:00。"))


def smoke(root, plan_sha256, *, replay_pin=None, scenario="keyword"):
    if scenario not in ("keyword", "deadline", "single"):
        raise ValueError("unregistered smoke scenario")
    plan, specs = load_bundle(root, plan_sha256)
    directory = root / ("integration" if scenario == "keyword" else "integration-" + scenario)
    run = directory / "ranking.run"
    sidecar = directory / "ranking.run.manifest.json"
    trace = directory / "trace"
    export = directory / "export"
    pins_path = directory / "pins.json"
    report = directory / "rescore.json"
    actors = ("logit-pair",) if scenario == "single" else ("logit-pair", "multinomial-nb")
    if replay_pin is None:
        revision, dirty = _git_identity()
        if not revision or dirty is not False:
            raise ValueError("run the integration on a clean revision")
        directory.mkdir(mode=0o700)
        inputs = _build_synthetic(directory / "fixture", _smoke_anchor(scenario), actors,
                                  issued_at=plan["issued_at"], expires_at=plan["expires_at"])
        engine = SQLiteRetrieval(build_index(inputs.snapshot, directory / "indexes"),
                                 inputs.snapshot.name)
        evaluate_dataset(engine, inputs.dataset, backend="sqlite", run_path=run,
                         report_path=directory / "initial.json", tag="pilot_sqlite")
        if len(run.read_bytes().splitlines()) != 1:
            raise ValueError("expected one synthetic retrieval hit")
        pins = {"revision":revision, "scenario":scenario, "analyzer":ANALYZER_VERSION, "planner":QUERY_PLAN_VERSION,
                "sidecar":digest(sidecar.read_bytes()), "ranking":digest(run.read_bytes()),
                "plan_sha256":plan_sha256}
        jobs = [(scenario + ".primary", inputs.view(actors[0]), specs[actors[0]], None)]
        if len(actors) == 2:
            jobs.append((scenario + ".review", inputs.view(actors[1]), specs[actors[1]], jobs[0][0]))
        store, head, measurements = append_runs(trace, inputs.gate, jobs, "synthetic-" + scenario)
        if measurements != {p.name:digest(_read_private(p)) for p in trace.glob("*.json")}:
            raise ValueError("unexpected integration measurement records")
        pins.update(batch=asdict(store.batch), head=head,
                    runtime_files=measurements,
                    export=store.export(export, expected_chain_sha256=head))
        _write_private(pins_path, encoded(pins))
    else:
        from .permissions import EvaluationPermissionGate
        from .pilot_inputs import Inputs
        from ustc_know.evaluation.ir import load_diagnostic_dataset
        raw = _read_private(pins_path)
        if digest(raw) != replay_pin:
            raise ValueError("wrong integration pin")
        pins = json.loads(raw)
        if (pins["plan_sha256"] != plan_sha256 or pins["scenario"] != scenario
                or pins["runtime_files"] != {p.name:digest(_read_private(p)) for p in trace.glob("*.json")}):
            raise ValueError("integration belongs to a different plan")
        fixture = directory / "fixture"
        snapshot, = (fixture / "snapshots" / "smoke").iterdir()
        paths = (fixture / "queries.jsonl", fixture / "qrels.txt", fixture / "metadata.json")
        gate = EvaluationPermissionGate.from_verified_files(
            snapshot_path=snapshot, queries_path=paths[0], qrels_path=paths[1], metadata_path=paths[2],
            ledger_path=fixture / "synthetic-grants.json", protocol="diagnostic_v1")
        batch = pins["batch"]
        restored = PilotBatch(batch["batch_id"], batch["manifest_sha256"], batch["permission_sha256"],
                              tuple(PilotRun(**r) for r in batch["runs"]))
        inputs = Inputs(gate, snapshot, load_diagnostic_dataset(gate.snapshot_manifest, *paths),
                        "fixture", None, restored.permission_sha256)
        store = PilotStore(trace, gate=gate, batch=restored)
    events = store.replay(expected_chain_sha256=pins["head"])
    result = score_pilot_run(
        inputs.dataset, store=store, export_dir=export, expected_export_sha256=pins["export"],
        run_path=run, run_manifest_path=sidecar, expected_run_manifest_sha256=pins["sidecar"],
        expected_code_revision=pins["revision"], expected_query_plan_version=pins["planner"],
        expected_analyzer_version=pins["analyzer"], report_path=report)
    if (digest(run.read_bytes()) != pins["ranking"] or digest(sidecar.read_bytes()) != pins["sidecar"]
            or result["verified_judgment_type"] != "ai_single_judge"):
        raise ValueError("ranking or tier changed")
    return {"synthetic_only":True, "scenario":scenario, "revision":pins["revision"], "pins_sha256":digest(encoded(pins)),
            "trace_events":len(events), "head":pins["head"], "ranking_sha256":pins["ranking"],
            "export_sha256":pins["export"], "report_sha256":digest(_read_private(report)),
            "states":result["rescore_receipt"]["export"]["pair_counts"],
            "tier":result["verified_judgment_type"],
            "original_qrels_sha256":result["rescore_receipt"]["original_qrels_sha256"],
            "qrels_sha256":result["qrels_sha256"]}
