"""Default-deny, per-query/document evaluation authorization.

The ledger is a protected operator input. SHA-256 binds a decision to its
ledger bytes; it is not a signature and does not establish who approved it.
Remote-model execution is intentionally disabled in v1.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import copy
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import uuid
from types import MappingProxyType

from ustc_know.corpus.snapshot import digest, encoded, verify_snapshot
from ustc_know.knowledge.evidence import paragraphs
from .schema import validate_object

LEDGER_SCHEMA = "evaluation-permissions-v1.schema.json"
LEDGER_VERSION = "evaluation-permissions-1"
ALLOWED_FIELDS = frozenset({"body", "title", "published_date", "source_name", "format", "source_id", "department_type"})
EXECUTION_LOCATIONS = frozenset({"offline", "local_model", "remote_model"})
_VERIFIED_INPUTS = object()
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


def evaluation_manifest_sha256(snapshot_manifest, dataset_metadata):
    """Fingerprint the verified snapshot manifest and frozen dataset metadata."""
    return digest(encoded({"snapshot_manifest": snapshot_manifest,
                           "dataset_metadata": dataset_metadata}))


def query_fingerprint(query):
    """Bind all query text, filters, time, family, and split metadata."""
    return digest(encoded(query))


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _loads(raw):
    return json.loads(raw, object_pairs_hook=_unique_object,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"invalid JSON constant: {value}")))


def _utc(value):
    if isinstance(value, str):
        if not value.endswith("Z"):
            raise ValueError("timestamps must be UTC with Z suffix")
        value = datetime.fromisoformat(value[:-1] + "+00:00")
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def _iso(value):
    return _utc(value).isoformat().replace("+00:00", "Z")


def _now():
    return datetime.now(timezone.utc)


def _empty_ledger():
    return {
        "schema_version": LEDGER_VERSION,
        "ledger_id": "empty-default-deny",
        "revision": 0,
        "issued_at": "1970-01-01T00:00:00Z",
        "grants": [],
        "revocations": [],
    }


class PermissionLedger:
    """Validated immutable snapshot of an operator-controlled grant ledger."""

    def __init__(self, payload):
        validate_object(payload, schema_name=LEDGER_SCHEMA)
        payload = _loads(encoded(payload).decode("utf-8"))
        grants = payload["grants"]
        revocations = payload["revocations"]
        by_id = {grant["grant_id"]: grant for grant in grants}
        if len(by_id) != len(grants):
            raise ValueError("duplicate permission grant ID")
        for grant in grants:
            if grant["issued_revision"] > payload["revision"]:
                raise ValueError("grant issued after current ledger revision")
            if _utc(grant["not_before"]) >= _utc(grant["expires_at"]):
                raise ValueError("permission grant has an empty validity interval")
            if "body" not in grant["fields"]:
                raise ValueError("relevance-judgment grants must explicitly include body")
        sequences = set()
        revoked = {}
        for item in revocations:
            grant = by_id.get(item["grant_id"])
            if grant is None:
                raise ValueError("revocation references an unknown grant")
            if item["sequence"] > payload["revision"] or item["sequence"] <= grant["issued_revision"]:
                raise ValueError("invalid revocation sequence")
            if item["sequence"] in sequences or item["grant_id"] in revoked:
                raise ValueError("duplicate permission revocation")
            sequences.add(item["sequence"])
            revoked[item["grant_id"]] = item
        self._payload = payload
        self.issued_at = _utc(payload["issued_at"])
        self.sha256 = digest(encoded(payload))
        self.grants = MappingProxyType({key: MappingProxyType(value) for key, value in by_id.items()})
        self.revocations = MappingProxyType({key: MappingProxyType(value) for key, value in revoked.items()})

    @property
    def payload(self):
        return copy.deepcopy(self._payload)

    @classmethod
    def empty(cls):
        return cls(_empty_ledger())

    @classmethod
    def load_snapshot(cls, path, sha256):
        path = Path(path)
        if not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("invalid permission snapshot fingerprint")
        history = path.parent / (path.name + ".history")
        if history.is_symlink() or not history.is_dir():
            raise ValueError("permission ledger history is missing or unsafe")
        snapshot = history / f"{sha256}.json"
        if snapshot.is_symlink() or not snapshot.is_file():
            raise ValueError("permission ledger snapshot is missing")
        history_info = history.stat()
        if history_info.st_uid != os.getuid() or stat.S_IMODE(history_info.st_mode) & 0o077:
            raise PermissionError("permission history directory must be owner-only")
        info = snapshot.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise PermissionError("permission snapshot must be owner-only")
        raw = snapshot.read_bytes()
        if digest(raw) != sha256:
            raise ValueError("permission snapshot fingerprint mismatch")
        return cls(_loads(raw.decode("utf-8")))

    @classmethod
    def load(cls, path):
        path = Path(path)
        if path.is_symlink():
            raise ValueError("permission ledger must not be a symlink")
        if not path.exists():
            return cls.empty()
        if path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("permission ledger exceeds the v1 size limit")
        if not path.is_file():
            raise ValueError("permission ledger must be a regular, non-symlink file")
        info = path.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise PermissionError("permission ledger must be owner-controlled (mode 0600 or stricter)")
        return cls(_loads(path.read_text(encoding="utf-8")))

    def revoked_at(self, grant_id):
        return self.revocations.get(grant_id)


def _write_permission_history(path, ledger):
    history = path.parent / (path.name + ".history")
    if history.is_symlink():
        raise PermissionError("permission history must not be a symlink")
    history.mkdir(mode=0o700, exist_ok=True)
    info = history.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise PermissionError("permission history must be an owner-controlled directory")
    os.chmod(history, 0o700)
    target = history / f"{ledger.sha256}.json"
    raw = encoded(ledger.payload)
    if target.is_symlink():
        raise PermissionError("permission history snapshots must not be symlinks")
    if target.exists():
        if target.read_bytes() != raw:
            raise ValueError("permission history content-address collision")
        return
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(target, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(fd)
    finally:
        os.close(fd)
    dir_fd = os.open(history, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


@contextmanager
def locked_permission_ledger(path, *, exclusive=False, nonblocking=False, max_bytes=None):
    """Hold the ledger lock across authorization and the resulting event append."""
    path = Path(path)
    parent = path.parent
    if parent.is_symlink():
        raise PermissionError("permission ledger directory must not be a symlink")
    if not parent.exists():
        if exclusive:
            raise FileNotFoundError("create a private permission directory before granting access")
        yield PermissionLedger.empty()
        return
    parent_info = parent.stat()
    if not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != os.getuid() or stat.S_IMODE(parent_info.st_mode) & 0o077:
        raise PermissionError("permission ledger directory must be owner-controlled (mode 0700)")
    lock_path = path.with_name(path.name + ".lock")
    if lock_path.is_symlink():
        raise ValueError("permission ledger lock must not be a symlink")
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(lock_path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise PermissionError("permission ledger lock is not an owner-controlled regular file")
        os.fchmod(fd, 0o600)
        lock = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(fd, (lock | fcntl.LOCK_NB) if nonblocking else lock)
        if max_bytes is not None and path.stat().st_size > max_bytes:
            raise PermissionError("ledger exceeds runtime budget")
        ledger = PermissionLedger.load(path)
        if path.exists():
            PermissionLedger.load_snapshot(path, ledger.sha256)
        yield ledger
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def write_permission_ledger(path, payload):
    """Atomically replace a private ledger while excluding active gate checks."""
    path = Path(path)
    parent = path.parent
    if parent.is_symlink() or not parent.is_dir():
        raise PermissionError("permission ledger requires an existing private directory")
    info = parent.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise PermissionError("permission ledger directory must be owner-controlled (mode 0700)")
    validated = PermissionLedger(payload)
    with locked_permission_ledger(path, exclusive=True) as current:
        if path.exists() and validated.payload == current.payload:
            return current.sha256
        if path.exists():
            if validated.payload["ledger_id"] != current.payload["ledger_id"]:
                raise ValueError("permission ledger identity cannot be replaced")
            if validated.payload["revision"] <= current.payload["revision"]:
                raise ValueError("permission ledger revision must increase monotonically")
            next_grants = validated.grants
            for grant_id, old_grant in current.grants.items():
                if next_grants.get(grant_id) != old_grant:
                    raise ValueError("permission grants are append-only; revoke and replace with a new ID")
            next_revocations = validated.revocations
            for grant_id, old_revocation in current.revocations.items():
                if next_revocations.get(grant_id) != old_revocation:
                    raise ValueError("permission revocations cannot be removed or rewritten")
            for grant_id in set(next_grants) - set(current.grants):
                if next_grants[grant_id]["issued_revision"] <= current.payload["revision"]:
                    raise ValueError("new grants must be issued in the new ledger revision")
            for grant_id in set(next_revocations) - set(current.revocations):
                if next_revocations[grant_id]["sequence"] <= current.payload["revision"]:
                    raise ValueError("new revocations must use a new ledger sequence")
            if _utc(validated.payload["issued_at"]) < _utc(current.payload["issued_at"]):
                raise ValueError("permission ledger issue time cannot move backwards")
        _write_permission_history(path, validated)
        fd, name = tempfile.mkstemp(prefix=".permissions-", dir=parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(encoded(validated.payload))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, path)
            dir_fd = os.open(parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        finally:
            Path(name).unlink(missing_ok=True)
    return validated.sha256


@dataclass(frozen=True)
class GateRequest:
    query_id: str
    document_id: str
    actor_id: str
    actor_role: str
    execution_location: str
    fields: tuple[str, ...]
    purpose: str = "relevance_judgment"


@dataclass(frozen=True)
class GateDecision:
    allowed: bool
    reason: str
    reason_code: str | None
    permission_sha256: str
    grant_id: str | None
    checked_at: str
    request: GateRequest
    event: dict | None = None
    event_sha256: str | None = None
    valid_until: datetime | None = None


@dataclass(frozen=True, slots=True)
class AuthorizedView:
    """A snapshot of the approved projection, without aliases to the gate's inputs."""
    gate: "EvaluationPermissionGate"
    decision: GateDecision
    query_sha256: str
    _view_bytes: bytes = field(repr=False)

    @property
    def input_view_sha256(self):
        return digest(self._view_bytes)

    @property
    def view(self):
        """Return a detached JSON object for callers that need to inspect the view."""
        return _loads(self._view_bytes)

    @contextmanager
    def hold(self):
        with self.lease() as (projection, _):
            yield projection

    @contextmanager
    def lease(self, *, nonblocking=False, max_bytes=None):
        """Yield the rebuilt view and its first invalid instant under the grant lock."""
        # A revocation writer uses the exclusive side of this same lock. Holding
        # the shared lock through the append closes the check/use race.
        with locked_permission_ledger(self.gate.ledger_path, nonblocking=nonblocking, max_bytes=max_bytes) as ledger:
            current = self.gate._current_view(self.decision, ledger)
            if (type(self._view_bytes) is not bytes or current._view_bytes != self._view_bytes
                    or current.query_sha256 != self.query_sha256):
                raise PermissionError("authorized judgment view changed")
            expires = current.decision.valid_until
            if expires is None or _now() >= expires:
                raise PermissionError("authorization expired during view construction")
            yield current.view, expires

    def revalidate(self):
        with self.hold():
            return True


class EvaluationPermissionGate:
    """Authorize one exact query/document pair before any evidence view exists."""

    def __init__(self, *, dataset_metadata, snapshot_manifest, queries, records,
                 ledger_path, rubric_version="rubric-1", _verified_token=None):
        if _verified_token is not _VERIFIED_INPUTS:
            raise TypeError("construct the permission gate with from_verified_files()")
        self.dataset_metadata = dict(dataset_metadata)
        self.dataset_id = self.dataset_metadata.get("dataset_id")
        if not isinstance(self.dataset_id, str) or not ID_RE.fullmatch(self.dataset_id):
            raise ValueError("invalid evaluation dataset identity")
        if self.dataset_metadata.get("snapshot_id") != snapshot_manifest.get("snapshot_id"):
            raise ValueError("evaluation dataset and verified snapshot mismatch")
        self.snapshot_manifest = dict(snapshot_manifest)
        self.source_snapshot_id = snapshot_manifest["snapshot_id"]
        self.evaluation_snapshot_id = snapshot_manifest["snapshot_id"]
        for value in (self.source_snapshot_id, self.evaluation_snapshot_id):
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError("invalid judgment snapshot identity")
        self.manifest_sha256 = evaluation_manifest_sha256(
            self.snapshot_manifest, self.dataset_metadata)
        if not re.fullmatch(r"[0-9a-f]{64}", self.manifest_sha256):
            raise ValueError("invalid judgment manifest fingerprint")
        # Keep even nested data immutable. Decode only the requested pair for each check.
        self._queries = MappingProxyType({item["qid"]: encoded(item) for item in queries})
        if len(self._queries) != len(queries):
            raise ValueError("duplicate query identity")
        self._records = MappingProxyType({item["document_id"]: encoded(item) for item in records})
        if len(self._records) != len(records):
            raise ValueError("duplicate document identity")
        self.ledger_path = Path(ledger_path)
        if not isinstance(rubric_version, str) or not ID_RE.fullmatch(rubric_version):
            raise ValueError("invalid rubric version")
        self.rubric_version = rubric_version

    @classmethod
    def from_verified_files(cls, *, snapshot_path, queries_path, qrels_path,
                            metadata_path, ledger_path, protocol="diagnostic_v1",
                            rubric_version="rubric-1"):
        """Construct a gate only from a verified snapshot and fingerprinted dataset."""
        from ustc_know.evaluation.ir import load_dataset, load_diagnostic_dataset
        snapshot_path = Path(snapshot_path)
        manifest = verify_snapshot(snapshot_path)
        if protocol not in {"silver_v14_legacy", "diagnostic_v1"}:
            raise ValueError("unsupported judgment evaluation protocol")
        loader = load_dataset if protocol == "silver_v14_legacy" else load_diagnostic_dataset
        dataset = loader(manifest, queries_path, qrels_path, metadata_path)
        raw = (snapshot_path / "documents.jsonl").read_bytes()
        if digest(raw) != manifest["corpus_sha256"]:
            raise ValueError("snapshot changed after verification")
        records = [json.loads(line) for line in raw.splitlines()]
        return cls(dataset_metadata=dataset.metadata, snapshot_manifest=manifest,
                   queries=dataset.queries, records=records, ledger_path=ledger_path,
                   rubric_version=rubric_version, _verified_token=_VERIFIED_INPUTS)

    @classmethod
    def from_single_pair_bytes(cls, *, snapshot_id, manifest, document, metadata, query, ledger_path):
        """Run full snapshot and dataset checks over the operator's exact bounded buffers."""
        from ustc_know.corpus.snapshot import verify_snapshot_bytes
        from ustc_know.evaluation.ir import diagnostic_from_text
        verified, records = verify_snapshot_bytes(snapshot_id, manifest, document)
        dataset = diagnostic_from_text(verified, query.decode("utf-8"), "", metadata.decode("utf-8"))
        if (verified["kind"] != "smoke" or len(records) != 1 or len(dataset.queries) != 1
                or dataset.queries[0]["split"] != "dev" or dataset.queries[0]["kind"] != "retrieval"):
            raise ValueError("expected exactly one development pair")
        return cls(dataset_metadata=dataset.metadata, snapshot_manifest=verified,
                   queries=dataset.queries, records=records, ledger_path=ledger_path,
                   _verified_token=_VERIFIED_INPUTS)

    @contextmanager
    def _locked_ledger(self):
        with locked_permission_ledger(self.ledger_path) as ledger:
            yield ledger

    def authorize_pair(self, *, query_id, document_id, actor_id, actor_role,
                       execution_location="offline", fields=("body", "title", "source_name", "published_date"),
                       purpose="relevance_judgment", now=None, event_id=None):
        request = GateRequest(query_id, document_id, actor_id, actor_role,
                              execution_location, tuple(sorted(fields)), purpose)
        with self._locked_ledger() as ledger:
            return self._decide(request, *self._pair(request), ledger=ledger, now=now,
                                make_event=True, event_id=event_id)

    def _pair(self, request):
        try:
            query = _loads(self._queries[request.query_id])
            record = _loads(self._records[request.document_id])
        except KeyError:
            raise ValueError("judgment pair is not present in the verified query/snapshot inputs") from None
        if query.get("qid") != request.query_id or record.get("document_id") != request.document_id:
            raise ValueError("verified judgment pair identity mismatch")
        return query, record

    def _decide(self, request, query, record, *, ledger, now=None, make_event, event_id=None):
        if not isinstance(request.actor_id, str) or not ID_RE.fullmatch(request.actor_id):
            raise ValueError("invalid actor identity")
        if not isinstance(request.actor_role, str) or not ID_RE.fullmatch(request.actor_role):
            raise ValueError("invalid actor role")
        if request.execution_location not in EXECUTION_LOCATIONS:
            raise ValueError("unsupported execution location")
        if request.purpose != "relevance_judgment":
            raise ValueError("unsupported evaluation purpose")
        if not request.fields or len(set(request.fields)) != len(request.fields) or not set(request.fields) <= ALLOWED_FIELDS or "body" not in request.fields:
            raise ValueError("requested fields must be unique, allowlisted, and include body")
        checked = _utc(now if now is not None else _now())
        checked_text = _iso(checked)
        reason = None
        reason_code = None
        grant_id = None
        valid_until = None
        if checked < ledger.issued_at:
            reason, reason_code = "ledger revision not yet issued", "denied"
        elif record.get("source_type") == "restricted":
            reason, reason_code = "restricted source is quarantined for all judgment modes", "denied"
        elif request.execution_location == "remote_model":
            reason, reason_code = "remote-model execution is disabled in judgment v1", "denied"
        elif record.get("parse_status") not in {"complete", "partial"} or not isinstance(record.get("body"), str) or not record["body"].strip():
            # Not a permission denial and no task was started; do not emit an attempt or gate event.
            return GateDecision(False, "document has no eligible readable body", None,
                                ledger.sha256, None, checked_text, request, None)
        else:
            query_sha = query_fingerprint(query)
            pair_grants = [grant for grant in ledger.grants.values()
                if grant["dataset_id"] == self.dataset_id
                and grant["manifest_sha256"] == self.manifest_sha256
                and grant["source_snapshot_id"] == self.source_snapshot_id
                and grant["evaluation_snapshot_id"] == self.evaluation_snapshot_id
                and grant["query_id"] == request.query_id
                and grant["query_sha256"] == query_sha
                and grant["document_id"] == request.document_id
                and grant["purpose"] == request.purpose]
            exact = [grant for grant in pair_grants
                if grant["actor_id"] == request.actor_id
                and grant["actor_role"] == request.actor_role
                and grant["execution_location"] == request.execution_location
                and set(request.fields) <= set(grant["fields"])]
            active = []
            future = []
            revoked = False
            for grant in exact:
                first, last = _utc(grant["not_before"]), _utc(grant["expires_at"])
                revocation = ledger.revoked_at(grant["grant_id"])
                if revocation:
                    when = _utc(revocation["revoked_at"])
                    revoked |= when <= checked
                    last = min(last, when)
                if first <= checked < last:
                    active.append((grant["grant_id"], last))
                elif checked < first < last:
                    future.append(first)
            if len(active) > 1:
                reason, reason_code = "ambiguous overlapping permission grants", "denied"
            elif not exact:
                reason, reason_code = "no exact grant for this pair, actor, fields, and execution location", "no_grant"
            elif not active:
                if revoked:
                    reason, reason_code = "permission grant has been revoked", "revoked"
                else:
                    reason, reason_code = "permission grant is not currently valid", "denied"
            else:
                grant_id, last = active[0]
                # Any newly active matching grant makes authorization ambiguous.
                valid_until = min([last, *future])
                if len(record["body"]) > 200_000 or not paragraphs(record):
                    return GateDecision(False, "document body is not eligible for the v1 judgment view", None,
                                        ledger.sha256, grant_id, checked_text, request, None)
        if reason is None:
            return GateDecision(True, "authorized", None, ledger.sha256, grant_id,
                                checked_text, request, valid_until=valid_until)
        event = self._denial_event(request, query, ledger.sha256, checked_text,
                                   reason_code, event_id) if make_event and reason_code in {"denied", "no_grant", "revoked"} else None
        return GateDecision(False, reason, reason_code, ledger.sha256, grant_id,
                            checked_text, request, event, digest(encoded(event)) if event is not None else None)

    def build_view(self, decision):
        with self._locked_ledger() as ledger:
            return self._current_view(decision, ledger)

    def _current_view(self, decision, ledger):
        """Check and project the same private pair under the caller's ledger lock."""
        if not decision.allowed:
            raise PermissionError("cannot build a judgment view without an approved grant")
        query, record = self._pair(decision.request)
        current = self._decide(decision.request, query, record, ledger=ledger, make_event=False)
        if (not current.allowed or current.permission_sha256 != decision.permission_sha256
                or current.grant_id != decision.grant_id):
            raise PermissionError("evaluation permission changed or expired")
        return AuthorizedView(self, current, query_fingerprint(query),
                              self._make_view(current, query, record))

    def _make_view(self, decision, query, record):
        fields = {}
        field_hashes = {}
        for field in decision.request.fields:
            value = record.get(field)
            if value is None:
                continue
            if not isinstance(value, str):
                raise ValueError(f"authorized document field is not text: {field}")
            fields[field] = value
            field_hashes[field] = digest(value.encode("utf-8"))
        body = fields.get("body")
        if not body or len(body) > 200_000:
            raise PermissionError("document body is empty or exceeds the v1 view limit")
        spans = paragraphs(record)
        if not spans:
            raise PermissionError("document has no readable evidence paragraphs")
        query_view = {"text": query["query"], "filters": query.get("filters", {}),
                      "as_of": query.get("as_of")}
        task_ref = "task-" + digest(encoded({"dataset_id": self.dataset_id,
            "query_id": decision.request.query_id, "document_id": decision.request.document_id}))[:20]
        view = {
            "schema_version": "judgment-view-1",
            "task_ref": task_ref,
            "query": query_view,
            "document": {
                "body_completeness": "complete" if record.get("parse_status") == "complete" else "partial",
                "fields": fields,
                "field_sha256": field_hashes,
                "body_paragraphs": [{"paragraph": span.paragraph, "start": span.start,
                                     "end": span.end, "text": span.quote} for span in spans],
            },
        }
        raw_view = encoded(view)
        if len(raw_view) > 256 * 1024:
            raise PermissionError("judgment view exceeds the v1 serialized size limit")
        return raw_view

    def _denial_event(self, request, query, permission_sha256, timestamp, reason_code, event_id):
        return {
            "schema_version": "judgment-1",
            "event_id": event_id or "gate-" + uuid.uuid4().hex,
            "record_type": "gate",
            "dataset_id": self.dataset_id,
            "manifest_sha256": self.manifest_sha256,
            "source_snapshot_id": self.source_snapshot_id,
            "evaluation_snapshot_id": self.evaluation_snapshot_id,
            "query_id": request.query_id,
            "query_sha256": query_fingerprint(query),
            "document_id": request.document_id,
            "input_view_sha256": None,
            "permission_sha256": permission_sha256,
            "rubric_version": self.rubric_version,
            "judgment_timestamp": timestamp,
            "judgment_status": "restricted",
            "relevance_grade": None,
            "tier": None,
            "judge_id": "permission-gate.v1",
            "judge_kind": "policy",
            "judge_model": None,
            "prompt_sha256": None,
            "confidence": None,
            "rationale": None,
            "reason_code": reason_code,
            "evidence_quotes": [],
            "evidence_offsets": [],
            "evidence_validation": {
                "validator_id": "permission-gate.v1", "literal": "not_checked",
                "context": "not_checked", "scope": "not_checked",
                "support": "not_checked", "support_method": "none",
            },
            "parent_event_ids": [],
            "supersedes": None,
        }
