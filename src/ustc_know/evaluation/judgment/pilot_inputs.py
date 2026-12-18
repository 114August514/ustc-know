"""Synthetic-only host fixture builder. Never imports an external document."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from ustc_know.corpus.snapshot import build_snapshot, digest, encoded, verify_snapshot
from ustc_know.evaluation.ir import input_fingerprints, load_diagnostic_dataset
from .permissions import (
    EvaluationPermissionGate, evaluation_manifest_sha256, query_fingerprint, write_permission_ledger,
)

FIELDS = ("body", "title", "published_date", "source_name")
TRIAL_ACTOR = "synthetic-claim-control"


@dataclass
class Inputs:
    gate: EvaluationPermissionGate
    snapshot: Path
    dataset: object
    query_id: str
    document_id: str
    permission_sha256: str

    def view(self, actor):
        decision = self.gate.authorize_pair(
            query_id=self.query_id, document_id=self.document_id, actor_id=actor,
            actor_role="local_model", execution_location="local_model", fields=FIELDS)
        return self.gate.build_view(decision)


@lru_cache(maxsize=1)
def _open_registry():
    from .benchmark import cases
    from .pilot_chain import _smoke_anchor
    from .pilot_controls import variants
    anchors = [item.anchor for item in cases("dev")]
    anchors.extend(anchor for anchor, _ in variants())
    anchors.extend(_smoke_anchor(s) for s in ("keyword", "deadline", "single"))
    return frozenset(digest(encoded(a)) for a in anchors)


class _SealedRegistry:
    """Created only by the custodian after validating its consumption receipt."""
    def __init__(self, cases, root, seal, credential):
        from .benchmark import _inventory, _read_manifest
        from .benchmark_custody import verify_replay
        verify_replay(root, seal, credential)
        manifest = json.loads(_read_manifest(root / "seal", seal))
        if encoded(_inventory(cases, "holdout")) != encoded(manifest["splits"]["holdout"]):
            raise ValueError("unregistered sealed material")
        self.allowed = frozenset(digest(encoded(row.anchor)) for row in cases)


def _build_synthetic(root, anchor, actors, *, issued_at, expires_at, registry=None):
    """For generated cases only. Never call from the real operator entry point."""
    from .train_local import VARIANTS
    anchor = json.loads(encoded(anchor))
    actors = tuple(actors)
    if registry is not None and type(registry) is not _SealedRegistry:
        raise PermissionError("a verified sealed inventory is required")
    approved = _open_registry() if registry is None else registry.allowed
    if (digest(encoded(anchor)) not in approved or not actors
            or len(set(actors)) != len(actors)
            or not set(actors) <= {*VARIANTS, TRIAL_ACTOR}):
        raise PermissionError("unregistered synthetic task")
    root = Path(root)
    root.mkdir(mode=0o700, exist_ok=False)
    doc, query = anchor["document"], anchor["query"]
    if doc["source_name"] != "Synthetic Anchor Corpus":
        raise ValueError("expected synthetic test fixture")
    qid = "fixture"
    url = "https://synthetic.invalid/record"
    docid = hashlib.sha1(url.encode()).hexdigest()[:16]
    row = dict(canonical_url=url, doc_id=docid, site_id="synthetic", doc_type="html",
               site_name=doc["source_name"], dept_type="synthetic", title=doc["title"],
               parse_status=doc["body_completeness"], published_at=doc["published_date"],
               collected_at=issued_at, content_text=doc["body"], file_size=len(doc["body"].encode()))
    raw_path = root / "fixture.jsonl"
    raw_path.write_bytes(encoded(row))
    snapshot = build_snapshot(raw_path, root / "snapshots", "smoke")
    manifest = verify_snapshot(snapshot)
    q = dict(qid=qid, group_id="synthetic", kind="retrieval", family="policy_question",
             split="dev", query=query["text"], filters=query["filters"], as_of=query["as_of"])
    queries, qrels, metadata = (root / n for n in ("queries.jsonl", "qrels.txt", "metadata.json"))
    queries.write_bytes(encoded(q))
    # No ground truth, grade, family or benchmark ID in any worker input.
    qrels.write_bytes(b"")
    meta = dict(dataset_id="synthetic-policy-probe", snapshot_id=snapshot.name,
                corpus_sha256=manifest["corpus_sha256"], evaluation_protocol="diagnostic_v1",
                judgment_type="silver", query_count=1, qrel_count=0,
                **input_fingerprints(encoded(q).decode(), ""))
    metadata.write_bytes(encoded(meta))
    dataset = load_diagnostic_dataset(manifest, queries, qrels, metadata)
    scope = evaluation_manifest_sha256(manifest, meta)
    grants = [dict(grant_id="fixture-" + str(i), issued_revision=1, actor_id=actor,
                   actor_role="local_model", purpose="relevance_judgment",
                   execution_location="local_model", fields=list(FIELDS),
                   not_before=issued_at, expires_at=expires_at, dataset_id=meta["dataset_id"],
                   manifest_sha256=scope, source_snapshot_id=snapshot.name,
                   evaluation_snapshot_id=snapshot.name, query_id=qid,
                   query_sha256=query_fingerprint(q), document_id=docid)
              for i, actor in enumerate(actors)]
    ledger = root / "synthetic-grants.json"
    permission = write_permission_ledger(ledger, dict(
        schema_version="evaluation-permissions-1", ledger_id="test-fixtures-only",
        revision=1, issued_at=issued_at, grants=grants, revocations=[]))
    gate = EvaluationPermissionGate.from_verified_files(
        snapshot_path=snapshot, queries_path=queries, qrels_path=qrels,
        metadata_path=metadata, ledger_path=ledger, protocol="diagnostic_v1")
    return Inputs(gate, snapshot, dataset, qid, docid, permission)
