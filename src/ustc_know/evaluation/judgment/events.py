"""Validated append-only judgment event log with private, hash-bound views."""
from __future__ import annotations

from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import re
import stat
from types import MappingProxyType

from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.knowledge.evidence import Evidence, check_evidence
from . import permissions
from .permissions import AuthorizedView, GateDecision, _loads
from .schema import validate_object

EVENT_SCHEMA = "judgment-event-v1.schema.json"
PAIR_FIELDS = (
    "dataset_id", "manifest_sha256", "source_snapshot_id", "evaluation_snapshot_id",
    "query_id", "query_sha256", "document_id", "input_view_sha256",
    "permission_sha256", "rubric_version",
)
SUPERSEDES_FIELDS = PAIR_FIELDS + ("tier",)
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
HUMAN_ROLES = frozenset({"human_reviewer", "human_adjudicator"})
RESOLVER_ROLES = frozenset({"resolver", "human_adjudicator"})


def _timestamp(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("judgment timestamps must be UTC Z strings")
    return datetime.fromisoformat(value[:-1] + "+00:00").astimezone(timezone.utc)


def validate_event(event):
    validate_object(event, schema_name=EVENT_SCHEMA)
    _timestamp(event["judgment_timestamp"])
    return event


def validate_event_evidence(event, view):
    """Verify view identity, field digests, Unicode offsets, and exact quotes."""
    view_sha = event["input_view_sha256"]
    if view_sha is None:
        if event["evidence_quotes"] or event["evidence_offsets"]:
            raise ValueError("events without an input view cannot contain evidence")
        return True
    if not isinstance(view, dict) or digest(encoded(view)) != view_sha:
        raise ValueError("judgment input-view fingerprint mismatch")
    if view.get("schema_version") != "judgment-view-1" or not isinstance(view.get("document"), dict):
        raise ValueError("invalid judgment input view")
    fields = view["document"].get("fields")
    hashes = view["document"].get("field_sha256")
    if not isinstance(fields, dict) or not isinstance(hashes, dict):
        raise ValueError("invalid judgment view fields")
    quotes = event["evidence_quotes"]
    offsets = event["evidence_offsets"]
    if len(quotes) != len(offsets):
        raise ValueError("evidence quote/offset cardinality mismatch")
    for quote, offset in zip(quotes, offsets):
        field = offset["field"]
        value = fields.get(field)
        if not isinstance(value, str) or hashes.get(field) != digest(value.encode("utf-8")):
            raise ValueError("evidence references an absent or changed view field")
        start, end = offset["start"], offset["end"]
        if not 0 <= start < end <= len(value) or value[start:end] != quote:
            raise ValueError("evidence quote does not match the exact Unicode span")
        if offset["field_sha256"] != hashes[field]:
            raise ValueError("evidence field fingerprint mismatch")
        if field == "body":
            if type(offset["paragraph"]) is not int:
                raise ValueError("body evidence requires a physical paragraph number")
            body_record = {"document_id": event["document_id"],
                           "body": value, "body_sha256": hashes[field]}
            evidence = Evidence(event["document_id"], hashes[field], offset["paragraph"],
                                start, end, quote)
            if not check_evidence(body_record, evidence):
                raise ValueError("body evidence paragraph or source offset is invalid")
        elif offset["paragraph"] is not None:
            raise ValueError("metadata evidence must not have a body paragraph number")
    return True


def validate_event_relations(event, prior_events, *, identity_registry=None):
    """Validate parent lineage, view identity, source tiers, and supersession."""
    return _check_relations(event, prior_events, identity_registry, archived=False)


def _check_relations(event, prior_events, identity_registry, *, archived):
    """Prior v1 semantics apply only to an independently pinned read-only archive."""
    prior = {item["event_id"]: item for item in prior_events}
    if event["event_id"] in prior:
        raise ValueError("duplicate judgment event ID")
    parents = []
    for parent_id in event["parent_event_ids"]:
        parent = prior.get(parent_id)
        if parent is None:
            raise ValueError("judgment parent event is missing or appears after its child")
        if any(parent[field] != event[field] for field in PAIR_FIELDS):
            raise ValueError("judgment parent does not share the exact query/document/view/permission context")
        if parent["record_type"] != "attempt" or parent["judgment_status"] != "judged":
            raise ValueError("decision parents must be completed judgment attempts")
        if _timestamp(parent["judgment_timestamp"]) > _timestamp(event["judgment_timestamp"]):
            raise ValueError("decision timestamp precedes a parent attempt")
        parents.append(parent)

    record_type = event["record_type"]
    status = event["judgment_status"]
    tier = event["tier"]
    if record_type == "attempt" and event["supersedes"] is not None:
        raise ValueError("attempts cannot supersede prior decisions; append a new decision")
    if record_type == "gate" and event["supersedes"] is not None:
        raise ValueError("permission gate events cannot supersede judgments")
    if record_type == "decision":
        if not parents:
            raise ValueError("decision requires at least one completed parent attempt")
        if status == "disputed":
            if len(parents) < 2:
                raise ValueError("disputed decision requires at least two independent attempts")
            grades = {parent["relevance_grade"] for parent in parents}
            judges = {parent["judge_id"] for parent in parents}
            missing = (len(grades) == 1, len(judges) == 1)
            if all(missing) or (not archived and any(missing)):
                raise ValueError("disputed decision requires distinct judges and a grade disagreement")
        elif status == "judged" and tier == "ai_judged":
            model_parents = [parent for parent in parents if parent["judge_kind"] == "model"]
            if not model_parents:
                raise ValueError("AI-Judged decisions require at least one model attempt")
            if event["evidence_validation"]["support_method"] == "independent_model":
                # V1 has no fields for execution or model artifact receipts.
                # Distinct user-supplied names cannot establish independence.
                if not archived:
                    raise ValueError("independent-model verification requires execution receipts absent from v1")
                if len({parent["judge_model"] for parent in model_parents}) < 2:
                    raise ValueError("archived claim requires two distinct model labels")
        elif status == "judged" and tier == "human_calibrated":
            human_parents = [parent for parent in parents if parent["judge_kind"] == "human"]
            if not human_parents:
                raise ValueError("Human-Calibrated decisions require an actual human attempt")
            registry = identity_registry or {}
            if any(parent["judge_id"] not in registry for parent in human_parents):
                raise ValueError("human reviewer identity is not present in the trusted identity registry")
        elif status == "judged" and tier == "gold":
            human_parents = [parent for parent in parents if parent["judge_kind"] == "human"]
            if len(human_parents) < 2 or len(human_parents) != len(parents):
                raise ValueError("Gold requires at least two independent human attempts and no model parents")
            registry = identity_registry or {}
            people = [registry.get(parent["judge_id"]) for parent in human_parents]
            if any(not isinstance(person, str) or not person for person in people):
                raise ValueError("Gold reviewer identity is not present in the trusted identity registry")
            if len(set(people)) != len(people):
                raise ValueError("Gold reviewers are aliases for the same underlying person")
        if not archived and status == "judged" and any(
                p["relevance_grade"] != event["relevance_grade"] for p in parents):
            raise ValueError("changing or arbitrating parent grades requires proof absent from v1")

    supersedes = event["supersedes"]
    if supersedes is not None:
        if record_type != "decision":
            raise ValueError("only a new decision may supersede an earlier decision")
        previous = prior.get(supersedes)
        if previous is None or previous["record_type"] != "decision":
            raise ValueError("supersedes must reference an existing decision")
        fields = PAIR_FIELDS[:7] if archived else SUPERSEDES_FIELDS
        if any(previous[field] != event[field] for field in fields):
            raise ValueError("superseded decision belongs to a different pair, view, rubric, permission or tier")
        if _timestamp(previous["judgment_timestamp"]) > _timestamp(event["judgment_timestamp"]):
            raise ValueError("superseding decision predates the decision it replaces")
        if any(item["supersedes"] == supersedes for item in prior_events):
            raise ValueError("decision has already been superseded")
    return True


class EventStore:
    """Owner-private JSONL event log; API is append-only and replay-validated.

    This protects against accidental mutation and concurrent duplicate writes.
    It is not WORM storage or a cryptographic signature against the file owner.
    """

    def __init__(self, root, *, identity_registry=None):
        self.root = Path(root)
        if self.root.is_symlink():
            raise ValueError("event-store root must not be a symlink")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        root_info = self.root.stat()
        if not stat.S_ISDIR(root_info.st_mode) or root_info.st_uid != os.getuid():
            raise PermissionError("event-store root must be an owner-controlled directory")
        os.chmod(self.root, 0o700)
        self.views = self.root / "views"
        if self.views.is_symlink():
            raise ValueError("event-store views directory must not be a symlink")
        self.views.mkdir(mode=0o700, exist_ok=True)
        views_info = self.views.stat()
        if not stat.S_ISDIR(views_info.st_mode) or views_info.st_uid != os.getuid():
            raise PermissionError("event-store views must be an owner-controlled directory")
        os.chmod(self.views, 0o700)
        self.events_path = self.root / "events.jsonl"
        self.lock_path = self.root / ".events.lock"
        registry = dict(identity_registry or {})
        if any(not isinstance(k, str) or not isinstance(v, str) or not v for k, v in registry.items()):
            raise ValueError("invalid trusted reviewer identity registry")
        self.identity_registry = MappingProxyType(registry)

    def _private_file(self, path):
        if path.is_symlink():
            raise ValueError("event-store files must not be symlinks")
        if path.exists():
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise PermissionError("event-store file is not an owner-controlled regular file")
            if stat.S_IMODE(info.st_mode) & 0o077:
                os.chmod(path, 0o600)

    def _write_view_once(self, view_sha, view):
        if not SHA_RE.fullmatch(view_sha):
            raise ValueError("invalid input-view fingerprint")
        target = self.views / f"{view_sha}.json"
        raw = encoded(view)
        self._private_file(target)
        if target.exists():
            if target.read_bytes() != raw:
                raise ValueError("existing input view does not match its content address")
            return False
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
        dir_fd = os.open(self.views, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
        return True

    def _read_view(self, event):
        sha = event["input_view_sha256"]
        if sha is None:
            return None
        path = self.views / f"{sha}.json"
        self._private_file(path)
        if not path.is_file():
            raise ValueError("judgment event references a missing private input view")
        raw = path.read_bytes()
        view = _loads(raw.decode("utf-8"))
        if encoded(view) != raw or digest(raw) != sha:
            raise ValueError("stored judgment view failed canonical fingerprint verification")
        validate_event_evidence(event, view)
        return view

    def _load_locked(self, *, archive_pin=None):
        self._private_file(self.events_path)
        if not self.events_path.exists():
            if archive_pin is not None:
                raise FileNotFoundError("missing v1 archive")
            return []
        raw = self.events_path.read_bytes()
        if archive_pin is not None and digest(raw) != archive_pin:
            raise ValueError("unexpected v1 archive fingerprint")
        if raw and not raw.endswith(b"\n"):
            raise ValueError("event log ends with a partial record")
        events = []
        for lineno, line in enumerate(raw.splitlines(), 1):
            if not line:
                raise ValueError(f"blank event-log line at {lineno}")
            event = _loads(line.decode("utf-8"))
            if encoded(event).rstrip(b"\n") != line:
                raise ValueError(f"non-canonical event record at line {lineno}")
            validate_event(event)
            _check_relations(event, events, self.identity_registry, archived=archive_pin is not None)
            self._read_view(event)
            events.append(event)
        return events

    def _locked(self):
        self._private_file(self.lock_path)
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(self.lock_path, flags, 0o600)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            os.close(fd)
            raise PermissionError("event-store lock is not an owner-controlled regular file")
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def append(self, event, *, authorized_view: AuthorizedView | None = None,
               gate_decision: GateDecision | None = None):
        validate_event(event)
        if event["evidence_validation"]["support_method"] == "independent_model":
            raise ValueError("v1 cannot establish independent-model review without execution receipts")
        if event["record_type"] == "gate":
            if (gate_decision is None or gate_decision.allowed or gate_decision.event != event
                or gate_decision.event_sha256 != digest(encoded(event))
                or event["query_id"] != gate_decision.request.query_id
                or event["document_id"] != gate_decision.request.document_id
                or event["permission_sha256"] != gate_decision.permission_sha256
                or event["reason_code"] != gate_decision.reason_code
                or event["judgment_timestamp"] != gate_decision.checked_at):
                raise PermissionError("gate events must be the exact output of a denied permission decision")
            if authorized_view is not None:
                raise ValueError("denied gate events cannot contain an authorized view")
        else:
            if not isinstance(authorized_view, AuthorizedView):
                raise PermissionError("attempts and decisions require a current authorized view")
            decision = authorized_view.decision
            request = decision.request
            expected = {
                "dataset_id": authorized_view.gate.dataset_id,
                "manifest_sha256": authorized_view.gate.manifest_sha256,
                "source_snapshot_id": authorized_view.gate.source_snapshot_id,
                "evaluation_snapshot_id": authorized_view.gate.evaluation_snapshot_id,
                "query_id": request.query_id,
                "query_sha256": authorized_view.query_sha256,
                "document_id": request.document_id,
                "input_view_sha256": authorized_view.input_view_sha256,
                "permission_sha256": decision.permission_sha256,
                "rubric_version": authorized_view.gate.rubric_version,
                "judge_id": request.actor_id,
            }
            if any(event[key] != value for key, value in expected.items()):
                raise PermissionError("judgment event does not match its current authorization/view")
            if _timestamp(event["judgment_timestamp"]) < _timestamp(decision.checked_at):
                raise PermissionError("judgment event timestamp predates its authorized view")
            kind = event["judge_kind"]
            if kind == "model":
                if request.execution_location != "local_model" or request.actor_role != "local_model":
                    raise PermissionError("model attempts require the local_model role and execution grant")
            elif kind == "human":
                if request.execution_location != "offline" or request.actor_role not in HUMAN_ROLES:
                    raise PermissionError("human attempts require an approved human reviewer role")
            elif kind == "resolver":
                if request.execution_location != "offline" or request.actor_role not in RESOLVER_ROLES:
                    raise PermissionError("decisions require an approved resolver role")
            else:
                raise PermissionError("unsupported judgment actor kind")
        lock_fd = self._locked()
        try:
            prior = self._load_locked()
            existing = next((item for item in prior if item["event_id"] == event["event_id"]), None)
            if existing is not None:
                if encoded(existing) == encoded(event):
                    if authorized_view is not None:
                        authorized_view.revalidate()
                    return False
                raise ValueError("event ID already exists with different content")
            validate_event_relations(event, prior, identity_registry=self.identity_registry)
            write_started = False
            def append_bytes(valid_until=None):
                nonlocal write_started
                raw = encoded(event)
                if valid_until is not None and permissions._now() >= valid_until:
                    raise PermissionError("authorization expired before event append")
                flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
                if hasattr(os, "O_NOFOLLOW"):
                    flags |= os.O_NOFOLLOW
                fd = os.open(self.events_path, flags, 0o600)
                try:
                    os.fchmod(fd, 0o600)
                    view = memoryview(raw)
                    if valid_until is not None and permissions._now() >= valid_until:
                        raise PermissionError("authorization expired before event append")
                    while view:
                        written = os.write(fd, view)
                        if written <= 0:
                            raise OSError("short append to judgment event log")
                        write_started = True
                        view = view[written:]
                    os.fsync(fd)
                finally:
                    os.close(fd)
                dir_fd = os.open(self.root, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            if event["input_view_sha256"] is not None:
                created_view = False
                try:
                    with authorized_view.lease() as (projection, valid_until):
                        if _timestamp(event["judgment_timestamp"]) > permissions._now():
                            raise PermissionError("judgment timestamp is in the future")
                        validate_event_evidence(event, projection)
                        created_view = self._write_view_once(event["input_view_sha256"], projection)
                        append_bytes(valid_until)
                except Exception:
                    # fsync can fail after a complete append. Keep its evidence
                    # for replay, even when the caller did not receive success.
                    if created_view and not write_started:
                        (self.views / f"{event['input_view_sha256']}.json").unlink(missing_ok=True)
                    raise
            else:
                append_bytes()
            return True
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def prune_orphan_views(self):
        """Delete private content-addressed views not referenced by any event."""
        lock_fd = self._locked()
        try:
            events = self._load_locked()
            referenced = {event["input_view_sha256"] for event in events if event["input_view_sha256"]}
            removed = 0
            for path in self.views.glob("*.json"):
                if path.stem not in referenced:
                    self._private_file(path)
                    path.unlink()
                    removed += 1
            if removed:
                dir_fd = os.open(self.views, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            return removed
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def read_events(self):
        lock_fd = self._locked()
        try:
            return self._load_locked()
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def read_v1_archive(self, *, expected_log_sha256):
        """Read a frozen legacy log without interpreting its claims as trusted tiers."""
        if type(expected_log_sha256) is not str or not SHA_RE.fullmatch(expected_log_sha256):
            raise ValueError("required v1 archive fingerprint")
        lock_fd = self._locked()
        try:
            return {"provenance": "legacy_unverified", "verified_judgment_type": None,
                    "events": self._load_locked(archive_pin=expected_log_sha256)}
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)
