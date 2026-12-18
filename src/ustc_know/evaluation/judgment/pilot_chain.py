"""The same private, append-only evidence path for replay and the synthetic smoke test."""
from dataclasses import asdict
import json

from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.ir import _git_identity, evaluate_dataset
from ustc_know.evaluation.saved import score_pilot_run
from ustc_know.retrieval.analyzer import QUERY_PLAN_VERSION, ANALYZER_VERSION
from ustc_know.retrieval.sqlite import SQLiteRetrieval, build_index
from .pilot_inputs import _build_synthetic
from .pilot_plan import load_bundle
from .provenance import PilotBatch, PilotRun, PilotStore, _write_private, _read_private
from .runtime import execute
from .semantic import verify_semantic


def append_runs(directory, gate, jobs, batch_id):
    """Pin each supervisor receipt before giving anything to the event writer."""
    runs = []
    items = []
    for run_id, view, spec, review_of in jobs:
        execution = execute(view, spec, run_id=run_id)
        pins = PilotRun(run_id, spec.model_id, spec.model_sha256, spec.prompt_sha256,
                        spec.runner_sha256, spec.config_sha256,
                        digest(encoded(execution.receipt)), review_of)
        items.append((view, execution))
        runs.append(pins)
    batch = PilotBatch(batch_id, gate.manifest_sha256, jobs[0][1].decision.permission_sha256,
                       tuple(runs))
    store = PilotStore(directory, gate=gate, batch=batch)
    for view, result in items:
        semantic = verify_semantic(view, result.proposal, result.diagnostics)
        head = store.append(view, result.proposal, result.diagnostics, receipt=result.receipt,
                            semantic=semantic)
    events = store.replay(expected_chain_sha256=head)
    if len(events) != len(runs):
        raise ValueError("incomplete pilot execution trace")
    return store, head


def _smoke_anchor():
    # This short, exact query exercises the real SQLite ranking adapter.
    # It is a wiring test, not a retrieval or model quality measurement.
    return dict(query=dict(text="青云竞赛报名", filters={}, as_of="2026-04-30"),
                document=dict(title="青云竞赛报名通知", published_date="2026-04-10",
                              source_name="Synthetic Anchor Corpus", body_completeness="complete",
                              body="青云竞赛报名截止时间为2026年5月10日17:00。"))


def smoke(root, plan_sha256, *, replay_pin=None):
    plan, specs = load_bundle(root, plan_sha256)
    directory = root / "integration"
    run = directory / "ranking.run"
    sidecar = directory / "ranking.run.manifest.json"
    trace = directory / "trace"
    export = directory / "export"
    pins_path = directory / "pins.json"
    report = directory / "rescore.json"
    actors = ("logit-pair", "multinomial-nb")
    if replay_pin is None:
        revision, dirty = _git_identity()
        if not revision or dirty is not False:
            raise ValueError("run the integration on a clean revision")
        directory.mkdir(mode=0o700)
        inputs = _build_synthetic(directory / "fixture", _smoke_anchor(), actors,
                                  issued_at=plan["issued_at"], expires_at=plan["expires_at"])
        engine = SQLiteRetrieval(build_index(inputs.snapshot, directory / "indexes"),
                                 inputs.snapshot.name)
        evaluate_dataset(engine, inputs.dataset, backend="sqlite", run_path=run,
                         report_path=directory / "initial.json", tag="pilot_sqlite")
        if len(run.read_bytes().splitlines()) != 1:
            raise ValueError("expected one synthetic retrieval hit")
        pins = {"revision":revision, "analyzer":ANALYZER_VERSION, "planner":QUERY_PLAN_VERSION,
                "sidecar":digest(sidecar.read_bytes()), "ranking":digest(run.read_bytes()),
                "plan_sha256":plan_sha256}
        jobs = [("primary", inputs.view(actors[0]), specs[actors[0]], None),
                ("review", inputs.view(actors[1]), specs[actors[1]], "primary")]
        store, head = append_runs(trace, inputs.gate, jobs, "synthetic-smoke")
        pins.update(batch=asdict(store.batch), head=head,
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
        if pins["plan_sha256"] != plan_sha256:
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
    return {"synthetic_only":True, "revision":pins["revision"], "pins_sha256":digest(encoded(pins)),
            "trace_events":len(events), "head":pins["head"], "ranking_sha256":pins["ranking"],
            "export_sha256":pins["export"], "report_sha256":digest(_read_private(report)),
            "states":result["rescore_receipt"]["export"]["pair_counts"],
            "tier":result["verified_judgment_type"],
            "original_qrels_sha256":result["rescore_receipt"]["original_qrels_sha256"],
            "qrels_sha256":result["qrels_sha256"]}
