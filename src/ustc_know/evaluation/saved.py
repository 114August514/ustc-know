"""Strict validation and offline scoring for saved, snapshot-bound TREC runs."""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from ustc_know.corpus.snapshot import digest
from ustc_know.evaluation.ir import DOCID_RE, diagnostic_audit, score_run_rows

TAG_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
RUN_MANIFEST_FIELDS = {
    "schema_version", "evaluation_protocol", "dataset_id", "snapshot_id",
    "corpus_sha256", "queries_sha256", "qrels_sha256", "query_plan_version",
    "analyzer_version", "backend", "run_tag", "top_k", "run_sha256",
    "run_line_count", "query_count", "executed_qids", "result_counts",
    "no_answer_totals", "code_revision", "working_tree_dirty", "created_at",
}


def _read_manifest(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("cannot read run manifest") from exc
    if not isinstance(value, dict) or set(value) != RUN_MANIFEST_FIELDS:
        raise ValueError("invalid run manifest fields")
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ValueError("unsupported run manifest version")
    return value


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
    if manifest["backend"] not in {"sqlite", "hbase"}:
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


def score_saved_run(dataset, *, run_path, run_manifest_path, report_path):
    """Recompute IR metrics from verified inputs and saved run bytes only."""
    run_path = Path(run_path)
    manifest_path = Path(run_manifest_path)
    manifest = _read_manifest(manifest_path)
    rows, result_counts, no_answer_totals = _validate_run_manifest(dataset, manifest, run_path)
    metrics = score_run_rows(dataset.queries, dataset.qrels, rows, result_counts,
                             no_answer_totals=no_answer_totals)
    report = {
        "snapshot_id": manifest["snapshot_id"],
        "backend": manifest["backend"],
        "run_tag": manifest["run_tag"],
        "top_k": manifest["top_k"],
        "query_count": len(dataset.queries),
        "qrel_count": len(dataset.qrels),
        "qrels_grade_scale": "0=irrelevant,1=stale/weak,2=relevant,3=authoritative",
        "judgment_type": dataset.metadata["judgment_type"],
        "strict_design": getattr(dataset, "protocol", "silver_v14_legacy") == "silver_v14_legacy",
        "evaluation_protocol": manifest["evaluation_protocol"],
        "dataset_id": manifest["dataset_id"],
        "corpus_sha256": manifest["corpus_sha256"],
        "queries_sha256": manifest["queries_sha256"],
        "qrels_sha256": manifest["qrels_sha256"],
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
            "manifest_sha256": digest(manifest_path.read_bytes()),
        },
    }
    if getattr(dataset,"protocol","silver_v14_legacy")=="diagnostic_v1":
        report["diagnostic_audit"]=diagnostic_audit(dataset.queries,dataset.qrels)
    target = Path(report_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return report
