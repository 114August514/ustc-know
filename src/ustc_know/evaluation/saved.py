"""Strict validation and offline scoring for saved, snapshot-bound TREC runs."""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.ir import (
    DOCID_RE, GRADE_SCALE, LEGACY_SCALE, VerifiedDataset, _parse_qrels, declared_judgments, diagnostic_audit,
    score_run_rows,
)

TAG_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
RUN_MANIFEST_FIELDS = {
    "schema_version", "evaluation_protocol", "dataset_id", "snapshot_id",
    "corpus_sha256", "queries_sha256", "qrels_sha256", "query_plan_version",
    "analyzer_version", "backend", "run_tag", "top_k", "run_sha256",
    "run_line_count", "query_count", "executed_qids", "result_counts",
    "no_answer_totals", "code_revision", "working_tree_dirty", "created_at",
}


def _read_manifest(path: Path) -> tuple[dict, str]:
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate key in run manifest")
        return result

    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("cannot read run manifest") from exc
    if not isinstance(value, dict) or set(value) != RUN_MANIFEST_FIELDS:
        raise ValueError("invalid run manifest fields")
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ValueError("unsupported run manifest version")
    return value, digest(raw)


def _validate_run_manifest(dataset, manifest: dict, run_path: Path) -> tuple[list[tuple[str, str, int]], dict, dict]:
    metadata = dataset.metadata
    protocol = getattr(dataset, "protocol", "silver_v14_legacy")
    expected = {
        "evaluation_protocol": protocol,
        "dataset_id": metadata.get("dataset_id"),
        "snapshot_id": metadata.get("snapshot_id"),
        "corpus_sha256": metadata.get("corpus_sha256"),
        "queries_sha256": metadata.get("queries_sha256"),
        "qrels_sha256": metadata.get("qrels_sha256"),
    }
    for field, actual in expected.items():
        if not isinstance(actual, str) or manifest.get(field) != actual:
            raise ValueError(f"saved run {field} does not match the verified dataset")
    for field in ("query_plan_version", "analyzer_version"):
        if not isinstance(manifest[field], str) or not manifest[field].strip():
            raise ValueError(f"invalid run manifest {field}")
    if manifest["backend"] not in ("sqlite", "hbase"):
        raise ValueError("invalid saved run backend")
    if not isinstance(manifest["run_tag"], str) or not TAG_RE.fullmatch(manifest["run_tag"]):
        raise ValueError("invalid saved run tag")
    if type(manifest["top_k"]) is not int or not 50 <= manifest["top_k"] <= 100:
        raise ValueError("invalid saved run depth")
    if not isinstance(manifest["run_sha256"], str) or not SHA256_RE.fullmatch(manifest["run_sha256"]):
        raise ValueError("invalid saved run digest")
    try:
        run_bytes = run_path.read_bytes()
    except OSError as exc:
        raise ValueError("cannot read saved TREC run") from exc
    if digest(run_bytes) != manifest["run_sha256"]:
        raise ValueError("saved TREC run fingerprint mismatch")
    if type(manifest["run_line_count"]) is not int or manifest["run_line_count"] < 0:
        raise ValueError("invalid run line count")

    queries = dataset.queries
    qids = [q["qid"] for q in queries]
    if type(manifest["query_count"]) is not int or manifest["query_count"] != len(qids):
        raise ValueError("saved run query count mismatch")
    if manifest["executed_qids"] != qids:
        raise ValueError("saved run execution receipt does not cover the exact query set")
    counts = manifest["result_counts"]
    if not isinstance(counts, dict) or set(counts) != set(qids):
        raise ValueError("saved run result-count receipt is incomplete")
    for qid, count in counts.items():
        if type(count) is not int or not 0 <= count <= manifest["top_k"]:
            raise ValueError(f"invalid result count for {qid}")
    negative_qids = {q["qid"] for q in queries if q["kind"] == "no_answer"}
    totals = manifest["no_answer_totals"]
    if not isinstance(totals, dict) or set(totals) != negative_qids:
        raise ValueError("saved run no-answer receipt is incomplete")
    if any(type(v) is not int or v < 0 for v in totals.values()):
        raise ValueError("invalid no-answer result total")
    for qid, total in totals.items():
        if total < counts[qid] or (total > 0 and counts[qid] == 0):
            raise ValueError(f"no-answer totals conflict with returned rows for {qid}")
    if sum(counts.values()) != manifest["run_line_count"]:
        raise ValueError("run line count does not equal the per-query execution receipt")
    if manifest["code_revision"] is not None and not isinstance(manifest["code_revision"], str):
        raise ValueError("invalid code revision")
    if manifest["working_tree_dirty"] is not None and type(manifest["working_tree_dirty"]) is not bool:
        raise ValueError("invalid working-tree status")
    if not isinstance(manifest["created_at"], str) or not manifest["created_at"].endswith("Z"):
        raise ValueError("invalid run manifest timestamp")
    try:
        datetime.fromisoformat(manifest["created_at"].replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid run manifest timestamp") from exc

    query_set = set(qids)
    rows: list[tuple[str, str, int]] = []
    ranks: dict[str, set[int]] = defaultdict(set)
    docs: dict[str, set[str]] = defaultdict(set)
    tags: set[str] = set()
    try:
        text = run_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("saved TREC run is not valid UTF-8") from exc
    for line_no, line in enumerate(text.splitlines(), 1):
        fields = line.split()
        if len(fields) != 6:
            raise ValueError(f"invalid TREC run line {line_no}")
        qid, iteration, docid, rank_text, score_text, tag = fields
        if qid not in query_set or iteration != "Q0" or not DOCID_RE.fullmatch(docid) or not TAG_RE.fullmatch(tag):
            raise ValueError(f"invalid TREC run identity on line {line_no}")
        try:
            rank = int(rank_text)
            score = float(score_text)
        except ValueError as exc:
            raise ValueError(f"invalid TREC rank/score on line {line_no}") from exc
        if rank < 1 or rank > manifest["top_k"] or not math.isfinite(score):
            raise ValueError(f"invalid TREC rank/score on line {line_no}")
        if abs(score - float(100000 - rank)) > 1e-6:
            raise ValueError(f"TREC score is not the canonical rank-preserving score on line {line_no}")
        if rank in ranks[qid] or docid in docs[qid]:
            raise ValueError(f"duplicate rank or document for {qid}")
        ranks[qid].add(rank)
        docs[qid].add(docid)
        tags.add(tag)
        rows.append((qid, docid, rank))
    if len(rows) != manifest["run_line_count"]:
        raise ValueError("saved run line count does not match manifest")
    if tags and tags != {manifest["run_tag"]}:
        raise ValueError("saved run tag does not match manifest")
    if not tags and manifest["run_line_count"] != 0:
        raise ValueError("empty run has inconsistent line count")
    for qid in qids:
        expected_ranks = set(range(1, counts[qid] + 1))
        if ranks[qid] != expected_ranks or len(docs[qid]) != counts[qid]:
            raise ValueError(f"saved run rows do not match execution receipt for {qid}")
    order = {qid: i for i, qid in enumerate(qids)}
    rows.sort(key=lambda row: (order[row[0]], row[2]))
    return rows, counts, totals


def _report(queries, qrels, run_path, manifest_path, manifest, manifest_sha, execution):
    rows, result_counts, no_answer_totals = execution
    metrics = score_run_rows(queries, qrels, rows, result_counts,
                             no_answer_totals=no_answer_totals)
    return {
        "snapshot_id": manifest["snapshot_id"],
        "backend": manifest["backend"],
        "run_tag": manifest["run_tag"],
        "top_k": manifest["top_k"],
        "query_count": len(queries),
        "qrel_count": len(qrels),
        "qrels_grade_scale": LEGACY_SCALE if manifest["evaluation_protocol"] == "silver_v14_legacy" else GRADE_SCALE,
        "dataset_id": manifest["dataset_id"],
        "corpus_sha256": manifest["corpus_sha256"],
        "queries_sha256": manifest["queries_sha256"],
        "query_plan_version": manifest["query_plan_version"],
        "analyzer_version": manifest["analyzer_version"],
        "code_revision": manifest["code_revision"],
        "working_tree_dirty": manifest["working_tree_dirty"],
        "metrics": metrics,
        "no_answer_totals": no_answer_totals,
        "execution_receipt": {
            "executed_queries": len(manifest["executed_qids"]),
            "zero_result_queries": sum(value == 0 for value in result_counts.values()),
            "returned_documents": sum(result_counts.values()),
        },
        "saved_run": {
            "file": run_path.name,
            "sha256": manifest["run_sha256"],
            "manifest_file": manifest_path.name,
            "manifest_sha256": manifest_sha,
        },
    }


def score_saved_run(dataset, *, run_path, run_manifest_path, report_path):
    """Recompute IR metrics from verified inputs and saved run bytes only."""
    run_path, manifest_path = Path(run_path), Path(run_manifest_path)
    manifest, manifest_sha = _read_manifest(manifest_path)
    execution = _validate_run_manifest(dataset, manifest, run_path)
    if getattr(dataset, "_loaded_sha256", None) is not None:
        dataset.check_loaded_inputs()
    report = _report(dataset.queries, dataset.qrels, run_path, manifest_path, manifest,
                     manifest_sha, execution)
    report.update(declared_judgments(dataset.metadata["judgment_type"]),
                  strict_design=manifest["evaluation_protocol"] == "silver_v14_legacy",
                  evaluation_protocol=manifest["evaluation_protocol"],
                  qrels_sha256=manifest["qrels_sha256"])
    if manifest["evaluation_protocol"] == "diagnostic_v1":
        report["diagnostic_audit"] = diagnostic_audit(dataset.queries, dataset.qrels)
    target = Path(report_path)
    if target.exists() and any(target.samefile(source) for source in (run_path, manifest_path)):
        raise ValueError("the report must not overwrite the ranking or receipt")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return report


def score_pilot_run(dataset, *, store, export_dir, expected_export_sha256,
                    run_path, run_manifest_path, expected_run_manifest_sha256,
                    expected_code_revision, expected_query_plan_version,
                    expected_analyzer_version, report_path):
    """Re-score a pinned execution against replayed pilot qrels, fully offline.

    Pins are supplied by the trusted host, not taken from the files under test.
    The original execution and its exact qrels remain independently verifiable.
    """
    from copy import deepcopy
    from .judgment.permissions import evaluation_manifest_sha256
    from .judgment.provenance import PilotStore, _write_private

    if type(store) is not PilotStore or type(dataset) is not VerifiedDataset:
        raise TypeError("pilot scoring requires a verified dataset and a trusted pilot store")
    dataset = deepcopy(dataset)
    dataset.check_loaded_inputs()
    if (evaluation_manifest_sha256(store.gate.snapshot_manifest, dataset.metadata)
            != store.batch.manifest_sha256):
        raise ValueError("original ranking and pilot batch have different verified inputs")
    run_path, manifest_path = Path(run_path), Path(run_manifest_path)
    manifest, manifest_sha = _read_manifest(manifest_path)
    if manifest_sha != expected_run_manifest_sha256:
        raise ValueError("run manifest differs from the approved execution receipt")
    if (not isinstance(expected_code_revision, str)
            or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", expected_code_revision)
            or manifest["code_revision"] != expected_code_revision
            or manifest["working_tree_dirty"] is not False
            or manifest["query_plan_version"] != expected_query_plan_version
            or manifest["analyzer_version"] != expected_analyzer_version):
        raise ValueError("run code, query plan or analyzer differs from the frozen clean execution")
    execution = _validate_run_manifest(dataset, manifest, run_path)

    with store.verified_export(export_dir, expected_export_sha256=expected_export_sha256) as verified:
        export, qrels_raw, recheck = verified
        qrels = _parse_qrels(qrels_raw.decode("utf-8"), dataset.queries,
                             strict_design=False, protocol=export["evaluation_protocol"])
        report = _report(dataset.queries, qrels, run_path, manifest_path, manifest,
                         manifest_sha, execution)
        report.update(
            judgment_type=export["judgment_type"],
            qrels_grade_scale=GRADE_SCALE,
            verified_judgment_type=export["judgment_type"],
            judgment_provenance="pilot_replay",
            strict_design=False,
            evaluation_protocol=export["evaluation_protocol"],
            qrels_sha256=export["qrels_sha256"],
            diagnostic_audit=diagnostic_audit(dataset.queries, qrels),
            rescore_receipt={
                "schema_version": "pilot-rescore-1",
                "execution_manifest_sha256": manifest_sha,
                "run_sha256": manifest["run_sha256"],
                "original_evaluation_protocol": manifest["evaluation_protocol"],
                "original_qrels_sha256": manifest["qrels_sha256"],
                "export_manifest_sha256": expected_export_sha256,
                "export": export,
                "metrics_sha256": digest(encoded(report["metrics"])),
            },
        )
        _write_private(Path(report_path), encoded(report), before_write=recheck)
        return report
