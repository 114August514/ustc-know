"""Explicit, default-deny publication candidates. Never activates a release."""
from __future__ import annotations

from pathlib import Path
import json
import re
import tempfile

from .snapshot import build_snapshot, digest, encoded, verify_snapshot
from .candidate import to_raw, atomic_once

VERSION="publication-1"
AUTH_REQUIRED="requires_authentication"
METADATA_ONLY="public_metadata_only"

def _unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError("duplicate approval field")
        result[key]=value
    return result

def load_approvals(path,manifest,records):
    """The operator supplies a reviewed, private approval file for this snapshot.

    Source IDs, reachability and model classifications never grant permissions.
    No approval means the document is absent from the projected index entirely.
    """
    payload=json.loads(Path(path).read_text(),object_pairs_hook=_unique_object)
    if not isinstance(payload,dict) or set(payload)!={"version","snapshot_id","approvals"} or payload["version"]!=VERSION or payload["snapshot_id"]!=manifest["snapshot_id"]:
        raise ValueError("publication approval context mismatch")
    entries=payload["approvals"]
    if not isinstance(entries,list) or not entries:raise ValueError("no explicit publication approvals")
    approved={}
    for entry in entries:
        if not isinstance(entry,dict) or set(entry)!={"document_id","scope","requires_authentication","allow_external_model"}:
            raise ValueError("invalid publication approval fields")
        key=entry["document_id"];scope=entry["scope"]
        if not isinstance(key,str) or not re.fullmatch(r"[0-9a-f]{16}",key) or key not in records or key in approved:
            raise ValueError("unknown or duplicate publication approval")
        if scope not in ("metadata","body") or type(entry["requires_authentication"]) is not bool or type(entry["allow_external_model"]) is not bool:
            raise ValueError("invalid publication approval scope")
        restricted=records[key]["source_type"]=="restricted"
        if restricted and (scope!="metadata" or not entry["requires_authentication"]):
            raise ValueError("restricted source requires metadata-only approval and official authentication")
        if scope=="body" and entry["requires_authentication"]:
            raise ValueError("authenticated content cannot be approved as public body")
        if scope=="metadata" and entry["allow_external_model"]:
            raise ValueError("metadata-only entries do not grant model access")
        approved[key]=entry
    return approved

def project_records(records,approved):
    """Only explicitly reviewed data enters the new canonical corpus.

    This is an index-time projection, not post-search result filtering. File
    grants are deliberately not implemented; no local attachment bytes or
    private file inventory are copied. Only the documented metadata fields
    (identity, URL, source name/type, department, format, title, dates) survive.
    """
    urls={records[key]["canonical_url"] for key in approved}
    out=[]
    for key,entry in sorted(approved.items()):
        original=records[key]
        raw=to_raw(original)
        raw.update(section=None, parent_page_url=None, file_size=0,
                   parse_note="publication_candidate",access_note=None)
        if entry["scope"]=="metadata":
            raw.update(content_text="",parse_status="metadata_only",
                       access_note=AUTH_REQUIRED if entry["requires_authentication"] else METADATA_ONLY)
        elif original["parent_url"] in urls:
            raw["parent_page_url"]=original["parent_url"]
        out.append(raw)
    return out

def build_publication_candidate(snapshot,approval_path,root):
    """Build a separate local-only snapshot and a private approval receipt."""
    snapshot=Path(snapshot).resolve();root=Path(root).resolve()
    if root.is_relative_to(snapshot) or root==snapshot.parent.parent:
        raise ValueError("use a separate publication candidate root")
    manifest=verify_snapshot(snapshot)
    raw=(snapshot/"documents.jsonl").read_bytes()
    if digest(raw)!=manifest["corpus_sha256"]:raise ValueError("source changed after verification")
    records={r["document_id"]:r for r in map(json.loads,raw.splitlines())}
    approved=load_approvals(approval_path,manifest,records)
    rows=project_records(records,approved)
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tempfile.TemporaryDirectory(prefix=".publication-",dir=root) as tmp:
        path=Path(tmp)/"projection.jsonl"
        path.write_bytes(b"".join(encoded(r) for r in rows))
        projection=build_snapshot(path,root/"snapshots",manifest["kind"])
    projected=verify_snapshot(projection)
    if projected["document_count"]!=len(approved):raise ValueError("projection count mismatch")
    policy={"version":VERSION,"snapshot_id":manifest["snapshot_id"],
            "approvals":[approved[k] for k in sorted(approved)]}
    policy_sha=digest(encoded(policy))
    receipt={"version":VERSION,"source_snapshot_id":manifest["snapshot_id"],
             "snapshot_id":projected["snapshot_id"],"corpus_sha256":projected["corpus_sha256"],
             "approval_sha256":policy_sha,"approvals":policy["approvals"],
             "file_grants":[],"public_serving_approved":False}
    directory=root/"receipts"/projected["snapshot_id"]
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    target=directory/(policy_sha+".json")
    atomic_once(target,encoded({"payload":receipt,"sha256":digest(encoded(receipt))}))
    return {"snapshot":str(projection),"receipt":str(target),
            "approved_documents":len(approved),
            "metadata_only":sum(e["scope"]=="metadata" for e in approved.values()),
            "public_serving_approved":False}


def verify_publication_receipt(wrapper, manifest):
    """Verify integrity and explicit serving approval for one exact projection.

    The SHA-256 envelope is not a signature; it only binds content to this
    process. The approval file must be protected by the deployment operator.
    """
    if not isinstance(wrapper,dict) or set(wrapper)!={"payload","sha256"}:
        raise ValueError("invalid publication receipt envelope")
    payload=wrapper["payload"]
    if not isinstance(payload,dict) or digest(encoded(payload))!=wrapper["sha256"]:
        raise ValueError("publication receipt integrity failure")
    required={"version","source_snapshot_id","snapshot_id","corpus_sha256",
              "approval_sha256","approvals","file_grants","public_serving_approved"}
    if set(payload)!=required or payload["version"]!=VERSION:
        raise ValueError("invalid publication receipt schema")
    if (not isinstance(payload["source_snapshot_id"],str) or
        not re.fullmatch(r"[0-9a-f]{64}",payload["source_snapshot_id"]) or
        not isinstance(payload["corpus_sha256"],str) or
        not re.fullmatch(r"[0-9a-f]{64}",payload["corpus_sha256"]) or
        not isinstance(payload["approval_sha256"],str) or
        not re.fullmatch(r"[0-9a-f]{64}",payload["approval_sha256"])):
        raise ValueError("invalid publication receipt identity")
    approvals=payload["approvals"]
    if (payload["snapshot_id"]!=manifest["snapshot_id"] or
        payload["corpus_sha256"]!=manifest["corpus_sha256"] or
        not isinstance(approvals,list) or len(approvals)!=manifest["document_count"] or
        type(payload["public_serving_approved"]) is not bool or
        payload["public_serving_approved"] is not True):
        raise ValueError("publication is not approved for this snapshot")
    if not isinstance(payload["file_grants"],list) or payload["file_grants"]:
        raise ValueError("invalid publication file grants")
    ids=[]
    for entry in approvals:
        if not isinstance(entry,dict) or set(entry)!={"document_id","scope","requires_authentication","allow_external_model"}:
            raise ValueError("invalid publication approval")
        key=entry["document_id"]
        if not isinstance(key,str) or not re.fullmatch(r"[0-9a-f]{16}",key):
            raise ValueError("invalid approved document ID")
        if entry["scope"] not in {"metadata","body"} or type(entry["requires_authentication"]) is not bool or type(entry["allow_external_model"]) is not bool:
            raise ValueError("invalid publication approval")
        if entry["scope"]=="metadata" and entry["allow_external_model"]:
            raise ValueError("metadata-only document cannot be sent to external models")
        if entry["scope"]=="body" and entry["requires_authentication"]:
            raise ValueError("authenticated document cannot be approved as public body")
        ids.append(key)
    if ids!=sorted(set(ids)):
        raise ValueError("publication approvals are not canonical")
    policy={"version":VERSION,"snapshot_id":payload["source_snapshot_id"],"approvals":approvals}
    if digest(encoded(policy))!=payload["approval_sha256"]:
        raise ValueError("publication policy digest mismatch")
    return payload
