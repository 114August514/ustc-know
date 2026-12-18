"""Private, replayable local pilot. No human or verified tier can be issued.

The host supplies a frozen batch independently of this log. A digest binds
bytes, not actor identity or model independence. Historical EventStore rows
and dataset labels are deliberately outside the export trust boundary.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
import os
from pathlib import Path
import stat

from ustc_know.corpus.snapshot import digest, encoded
from . import permissions
from .adapter import JudgeProposal, SHA_RE
from .permissions import (
    AuthorizedView, EvaluationPermissionGate, GateRequest, ID_RE, _loads,
    evaluation_manifest_sha256,
)
from .semantic import check_semantic_review, verify_semantic
from .verification import EvidenceDiagnostics, _canonical_proposal, verify_evidence

TIER = "ai_single_judge"
TRACE_VERSION = "pilot-trace-1"


def _check_string(value, pattern):
    if type(value) is not str or not pattern.fullmatch(value):
        raise ValueError("invalid pilot identifier or SHA-256")


@dataclass(frozen=True, slots=True)
class PilotRun:
    """One host-issued invocation. The receipt digest must be pinned independently."""
    run_id: str
    model_id: str
    model_sha256: str
    prompt_sha256: str
    runner_sha256: str
    config_sha256: str
    receipt_sha256: str
    review_of: str | None = None

    def __post_init__(self):
        _check_string(self.run_id, ID_RE)
        _check_string(self.model_id, ID_RE)
        if self.review_of is not None:
            _check_string(self.review_of, ID_RE)
        for value in (self.model_sha256, self.prompt_sha256, self.runner_sha256,
                      self.config_sha256, self.receipt_sha256):
            _check_string(value, SHA_RE)


@dataclass(frozen=True, slots=True)
class PilotBatch:
    """The complete, ordered set of invocations admitted by a trusted host."""
    batch_id: str
    manifest_sha256: str
    permission_sha256: str
    runs: tuple[PilotRun, ...]
    denied_requests: tuple[GateRequest, ...] = ()
    require_support: bool = False

    def __post_init__(self):
        _check_string(self.batch_id, ID_RE)
        _check_string(self.manifest_sha256, SHA_RE)
        _check_string(self.permission_sha256, SHA_RE)
        if (type(self.require_support) is not bool
                or type(self.runs) is not tuple or type(self.denied_requests) is not tuple
                or not (self.runs or self.denied_requests)
                or any(type(r) is not PilotRun for r in self.runs)
                or any(type(r) is not GateRequest or type(r.fields) is not tuple
                       for r in self.denied_requests)):
            raise ValueError("a pilot batch needs immutable run or denial records")
        seen, reviewed = {}, set()
        for run in self.runs:
            if run.run_id in seen:
                raise ValueError("duplicate pilot run")
            if run.review_of is not None:
                parent = seen.get(run.review_of)
                if (parent is None or parent.review_of is not None or run.review_of in reviewed
                        or parent.model_id == run.model_id or parent.model_sha256 == run.model_sha256):
                    raise ValueError("review requires a prior primary run and a distinct actor and model artifact")
                reviewed.add(run.review_of)
            seen[run.run_id] = run

    @property
    def sha256(self):
        values = asdict(self)
        if not self.require_support:
            del values["require_support"]  # Preserve the synthetic v1 experiment identity.
        return digest(encoded({"schema_version": "pilot-batch-1", **values}))


def _private_directory(path, *, create=False):
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) & 0o077):
        raise PermissionError("pilot artifacts require an owner-only directory")


def _private_fd(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) & 0o077 or info.st_nlink != 1):
        os.close(fd)
        raise PermissionError("pilot artifacts must be private regular files")
    return fd


def _read_private(path, *, before_read=None):
    with os.fdopen(_private_fd(path, os.O_RDONLY), "rb") as stream:
        if before_read:
            before_read()
        return stream.read()


def _write_private(path, raw, *, append=False, before_write=None):
    """Write once or append under the store lock. Never replace existing bytes."""
    _private_directory(path.parent, create=True)
    flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if append else os.O_EXCL)
    if before_write is not None:
        before_write()
    try:
        fd = _private_fd(path, flags)
    except FileExistsError:
        if not append and _read_private(path, before_read=before_write) == raw:
            if before_write is not None:
                before_write()
            return False
        raise ValueError("existing pilot artifact differs from replay") from None
    with os.fdopen(fd, "ab" if append else "wb") as stream:
        # Opening the target can block. Recheck at the first write, while
        # holding the ledger lock. Only roll back an empty file we just created.
        if before_write is not None:
            try:
                before_write()
            except Exception:
                if not append:
                    path.unlink(missing_ok=True)
                raise
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return True


@dataclass(frozen=True)
class _Observation:
    view: AuthorizedView
    proposal: JudgeProposal
    diagnostics: EvidenceDiagnostics
    event: dict

    @property
    def sha256(self):
        return digest(encoded(self.event))


def _single_decision(view, primary, diagnostics, semantic):
    """An exploratory label still needs complete source evidence and scope."""
    if diagnostics.disposition == "invalid":
        return "unjudged", None, "invalid_output", "host_validation" if primary.validation_error else "adapter"
    if primary.status == "unjudged":
        return "unjudged", None, primary.reason_code, "host_exception" if primary.host_exception else "adapter"
    if semantic.verdict in ("disputed", "contradicted"):
        return "disputed", None, "semantic_conflict", "policy_rules"
    if ("partial_source" in diagnostics.findings or not any(
            o["field"] == "body" and o["role"] != "contradiction" for o in primary.evidence_offsets)):
        return "unjudged", None, "insufficient_source", "diagnostics"
    if semantic.verdict != "supported":
        # The closed grammar can be silent on an otherwise complete reading.
        # Any other unknown (including a new finding) is insufficient. A
        # literal coverage pass cannot repair split or omitted premises.
        if (semantic.verdict != "unknown"
                or semantic.findings not in (("outside_policy_grammar",), ("rationale_unknown",))):
            return "unjudged", None, "unresolved_evidence", "policy_rules"
        if diagnostics.context != "pass":
            return "unjudged", None, "incomplete_coverage", "diagnostics"
        # An otherwise unparsed promise of a future notice cannot supply
        # the missing detail. Recognized partial answers retain their grade.
        if "outside_policy_grammar" in semantic.findings:
            body = view.view["document"]["fields"]["body"]
            if any(marker in body for marker in ("另行通知", "待通知", "尚未公布", "暂未公布", "待公布")):
                return "unjudged", None, "deferred_information", "policy_rules"
    return "judged", primary.grade, "single_judge", "adapter"


def _review_decision(parent, reviewer, current, review):
    """Neither an agreement nor a better second citation repairs a blocked primary."""
    original = parent.event["decision"]
    if original["status"] != "judged":
        return tuple(original[k] for k in ("status", "grade", "reason_code", "status_source"))
    if current[0] == "unjudged":
        reason = "review_abstained" if reviewer.status != "judged" else current[2]
        return "unjudged", None, reason, "review"
    if (current[0] == "disputed" or reviewer.grade != original["grade"]
            or review.verdict in ("disputed", "contradicted")):
        return "disputed", None, "review_conflict", "review"
    return "judged", original["grade"], "single_judge", "adapter"


def _check_invalid(proposal):
    """Accept only sanitized validation failure or a bound voluntary invalid_output."""
    if (proposal.status != "unjudged" or proposal.reason_code != "invalid_output"
            or proposal.validation_error not in (None, "proposal_validation_failed")
            or any(v is not None for v in (proposal.grade, proposal.rationale,
                                           proposal.confidence, proposal.host_exception))
            or proposal.evidence_quotes or proposal.evidence_offsets):
        raise ValueError("invalid pilot proposal or evidence")
    if proposal.raw_response_sha256 is not None:
        _check_string(proposal.raw_response_sha256, SHA_RE)
    if proposal.validation_error is None:
        expected = dict(schema_version="judge-proposal-1", status="unjudged", grade=None,
                        confidence=None, rationale=None, reason_code="invalid_output", evidence=[])
        if proposal.raw_response_sha256 != digest(encoded(expected)):
            raise ValueError("adapter invalid_output lacks its canonical response")


class PilotStore:
    """One private append-only trace per frozen batch.

    Only the response-bearing proposal object is kept separately. Replay checks
    permission and the exact historical grant before opening that object.
    """

    def __init__(self, root, *, gate, batch):
        if not isinstance(gate, EvaluationPermissionGate) or type(batch) is not PilotBatch:
            raise TypeError("a verified permission gate and frozen pilot batch are required")
        self.root = Path(root)
        self.gate = gate
        self.batch = batch
        self.events_path = self.root / "trace.jsonl"
        self.proposals = self.root / "proposals"
        _private_directory(self.root, create=True)
        _private_directory(self.proposals, create=True)

    @contextmanager
    def _locked(self):
        _private_directory(self.root)
        _private_directory(self.proposals)
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self.gate._locked_ledger() as ledger:
                if (ledger.sha256 != self.batch.permission_sha256
                        or self.batch.manifest_sha256 != self.gate.manifest_sha256
                        or self.batch.manifest_sha256 != evaluation_manifest_sha256(
                            self.gate.snapshot_manifest, self.gate.dataset_metadata)):
                    raise PermissionError("pilot batch permission or dataset changed")
                yield ledger
        finally:
            os.close(fd)

    def _authorized(self, ledger, request, receipt, checked_at, recorded_at):
        """Verify both historical checkpoints and the currently usable grant."""
        if request.actor_role != "local_model" or request.execution_location != "local_model":
            raise PermissionError("pilot runs require an exact local model grant")
        query, document = self.gate._pair(request)
        if query["kind"] != "retrieval":
            raise ValueError("no-answer queries cannot receive pilot judgments")
        checkpoints = (checked_at, receipt["started_at"], receipt["finished_at"], recorded_at)
        timeline = [ledger.issued_at, *map(permissions._utc, checkpoints), permissions._now()]
        if checked_at != receipt["authorized_at"] or timeline != sorted(timeline):
            raise PermissionError("invalid pilot authorization or observation time")
        for when in checkpoints:
            decision = self.gate._decide(request, query, document, ledger=ledger,
                                         now=when, make_event=False)
            if (not decision.allowed or decision.grant_id != receipt["grant_id"]
                    or decision.valid_until is None or permissions._utc(recorded_at) >= decision.valid_until):
                raise PermissionError("pilot execution does not match the historical grant")
        view = self.gate._current_view(decision, ledger)
        if (permissions._now() >= view.decision.valid_until
                or view.input_view_sha256 != receipt["input_view_sha256"]
                or view.decision.permission_sha256 != receipt["permission_sha256"]
                or request.actor_id != receipt["model_id"]):
            raise PermissionError("pilot receipt does not match the authorized input, ledger or actor")
        return view

    def _observe(self, ledger, prior, *, request, receipt, checked_at, recorded_at, raw=None):
        """Build the same record on append and on replay, ignoring all claimed tiers."""
        run = self.batch.runs[len(prior)]
        if prior:
            previous = next(reversed(prior.values())).event["proposal_observed"]
            if permissions._utc(recorded_at) < permissions._utc(previous["recorded_at"]):
                raise ValueError("pilot event precedes the previous observation")
        if type(receipt) is not dict or digest(encoded(receipt)) != run.receipt_sha256:
            raise ValueError("host execution receipt differs from the frozen pilot run")
        expected = {key: getattr(run, key) for key in (
            "run_id", "model_id", "model_sha256", "prompt_sha256", "runner_sha256", "config_sha256")}
        if (set(receipt) != set(expected) | {
                "authorized_at", "started_at", "finished_at",
                "grant_id", "input_view_sha256", "permission_sha256", "proposal_sha256"}
                or any(receipt[k] != v for k, v in expected.items())):
            raise ValueError("run identity or configuration mismatch")
        _check_string(receipt["proposal_sha256"], SHA_RE)
        view = self._authorized(ledger, request, receipt, checked_at, recorded_at)
        pair = (request.query_id, request.document_id)
        if run.review_of is None and any(
                (item.view.decision.request.query_id, item.view.decision.request.document_id) == pair
                for item in prior.values()):
            raise ValueError("duplicate primary pair in pilot batch")

        if raw is None:
            def check_read():
                now = permissions._now()
                if not permissions._utc(recorded_at) <= now < view.decision.valid_until:
                    raise PermissionError("pilot permission changed before proposal read")
            check_read()
            raw = _read_private(self.proposals / (receipt["proposal_sha256"] + ".json"),
                                before_read=check_read)
        if digest(raw) != receipt["proposal_sha256"]:
            raise ValueError("pilot proposal fingerprint differs from the host receipt")
        proposal = JudgeProposal(**_loads(raw))
        if (proposal.prompt_sha256 != run.prompt_sha256 or proposal.model_id != run.model_id
                or _canonical_proposal(proposal) != raw):
            raise ValueError("pilot model, prompt or canonical representation mismatch")
        diagnostics = verify_evidence(view, proposal)
        if diagnostics.proposal_sha256 != receipt["proposal_sha256"]:
            raise ValueError("pilot diagnostic proposal binding mismatch")
        if diagnostics.disposition == "invalid":
            _check_invalid(proposal)
        semantic = verify_semantic(view, proposal, diagnostics)
        outcome = _single_decision(view, proposal, diagnostics, semantic)
        if self.batch.require_support and semantic.verdict != "supported" and outcome[0] == "judged":
            outcome = "unjudged", None, "requires_semantic_support", "policy_rules"
        parent = prior.get(run.review_of)
        review = None
        if run.review_of is not None:
            if (parent is None or parent.view.input_view_sha256 != view.input_view_sha256
                    or parent.view.decision.request.fields != request.fields):
                raise ValueError("review must reference the same authorized pair and fields")
            review = check_semantic_review(parent.view, parent.proposal, parent.diagnostics,
                                           view, proposal)
            outcome = _review_decision(parent, proposal, outcome, review)
        status, grade, reason, source = outcome

        observed = {
            "request": asdict(request), "checked_at": checked_at, "recorded_at": recorded_at,
            "query_sha256": view.query_sha256, "rubric_version": self.gate.rubric_version,
            "receipt": receipt,
        }
        verification = {
            "observation_sha256": digest(encoded(observed)),
            "diagnostics": asdict(diagnostics), "semantic": semantic.to_dict(),
            "review_of": run.review_of, "review_parent_sha256": parent.sha256 if parent else None,
            "independent_review": review.to_dict() if review else None,
        }
        decision = {
            "verification_sha256": digest(encoded(verification)),
            "run_id": run.run_id, "query_id": request.query_id, "document_id": request.document_id,
            "status": status, "grade": grade, "reason_code": reason, "status_source": source,
            "tier": TIER if status == "judged" else None,
        }
        event = {
            "schema_version": TRACE_VERSION, "batch_sha256": self.batch.sha256,
            "previous_sha256": self._head(prior),
            "proposal_observed": observed, "verification": verification, "decision": decision,
        }
        return _Observation(view, proposal, diagnostics, _loads(encoded(event)))

    def _head(self, observations):
        return next(reversed(observations.values())).sha256 if observations else self.batch.sha256

    def _load(self, ledger):
        prior = {}
        try:
            contents = _read_private(self.events_path)
        except FileNotFoundError:
            return prior
        for line in contents.splitlines(keepends=True):
            if len(prior) >= len(self.batch.runs):
                raise ValueError("extra pilot event outside the admitted batch")
            try:
                event = _loads(line)
                data = event["proposal_observed"]
                request = dict(data["request"])
                request["fields"] = tuple(request["fields"])
                observation = self._observe(
                    ledger, prior, request=GateRequest(**request), receipt=data["receipt"],
                    checked_at=data["checked_at"], recorded_at=data["recorded_at"])
            except (KeyError, TypeError, RecursionError, FileNotFoundError):
                raise ValueError("missing or malformed pilot observation") from None
            if encoded(observation.event) != line:
                raise ValueError("pilot record does not match canonical replay")
            prior[observation.event["decision"]["run_id"]] = observation
        return prior

    def append(self, authorized_view, proposal, diagnostics, *, receipt, semantic=None):
        """Append one run in batch order and return the head digest to pin externally."""
        if not isinstance(authorized_view, AuthorizedView) or authorized_view.gate is not self.gate:
            raise PermissionError("pilot append requires the original authorized gate")
        if (type(proposal) is not JudgeProposal or type(diagnostics) is not EvidenceDiagnostics
                or type(receipt) is not dict):
            raise TypeError("pilot append requires a proposal, diagnostics and a host receipt")
        with self._locked() as ledger:
            authorized_view.revalidate()
            receipt = _loads(encoded(receipt))
            if (authorized_view.decision.grant_id != receipt.get("grant_id")
                    or authorized_view.decision.checked_at != receipt.get("authorized_at")
                    or authorized_view.input_view_sha256 != receipt.get("input_view_sha256")):
                raise PermissionError("execution receipt belongs to another authorization")
            prior = self._load(ledger)
            existing = prior.get(receipt.get("run_id"))
            raw = _canonical_proposal(proposal)
            if existing is None:
                if len(prior) >= len(self.batch.runs):
                    raise ValueError("pilot batch is already complete")
                current = self._observe(
                    ledger, prior, request=authorized_view.decision.request, receipt=receipt,
                    checked_at=authorized_view.decision.checked_at,
                    recorded_at=permissions._iso(permissions._now()), raw=raw)
            else:
                current = existing
                if (receipt != existing.event["proposal_observed"]["receipt"]
                        or raw != _canonical_proposal(existing.proposal)
                        or authorized_view.decision.request != existing.view.decision.request):
                    raise ValueError("pilot run ID reused with different content")
            verification = current.event["verification"]
            if encoded(asdict(diagnostics)) != encoded(verification["diagnostics"]):
                raise ValueError("pilot diagnostic receipt differs from deterministic replay")
            if semantic is not None:
                value = semantic if isinstance(semantic, dict) else semantic.to_dict()
                if encoded(value) != encoded(verification["semantic"]):
                    raise ValueError("pilot semantic receipt differs from deterministic replay")
            if existing is not None:
                self._check_current(prior)
                return self._head(prior)
            prior[receipt["run_id"]] = current

            def check():
                self._check_current(prior)

            path = self.proposals / (digest(raw) + ".json")
            size = self.events_path.stat().st_size if self.events_path.exists() else 0
            created = _write_private(path, raw, before_write=check)
            try:
                _write_private(self.events_path, encoded(current.event), append=True, before_write=check)
            except Exception:
                # A failed fsync can leave a complete, replayable event.
                if created and (not self.events_path.exists() or self.events_path.stat().st_size == size):
                    path.unlink(missing_ok=True)
                raise
            return current.sha256

    def replay(self, *, expected_chain_sha256=None):
        """Reauthorize and recompute observations. No inference is repeated."""
        with self._locked() as ledger:
            prior = self._load(ledger)
            if expected_chain_sha256 is not None and self._head(prior) != expected_chain_sha256:
                raise ValueError("pilot chain differs from the pinned head")
            if expected_chain_sha256 is None and len(prior) != len(self.batch.runs):
                raise ValueError("incomplete pilot chain")
            self._check_current(prior)
            return tuple(item.event for item in prior.values())

    def _export_files(self, ledger, prior):
        if len(prior) != len(self.batch.runs):
            raise ValueError("an incomplete pilot batch cannot be exported")
        pairs = {}
        for item in prior.values():
            decision = item.event["decision"]
            key = (decision["query_id"], decision["document_id"])
            # A declared review consumes its primary decision. Its parent
            # remains in the log with the exact proposed grade and evidence.
            pairs[key] = dict(decision, event_sha256=item.sha256)
        for request in self.batch.denied_requests:
            query, document = self.gate._pair(request)
            key = (request.query_id, request.document_id)
            if (key in pairs or query["kind"] != "retrieval"
                    or request.actor_role != "local_model" or request.execution_location != "local_model"):
                raise ValueError("invalid or duplicate pilot denial")
            denied = self.gate._decide(request, query, document, ledger=ledger, make_event=False)
            if denied.allowed or denied.reason_code not in ("no_grant", "denied", "revoked"):
                raise PermissionError("pilot restriction is not a current permission denial")
            pairs[key] = {
                "query_id": request.query_id, "document_id": request.document_id,
                "status": "restricted", "reason_code": denied.reason_code, "status_source": "permission_gate",
                "tier": None, "grade": None, "run_id": None, "event_sha256": None,
            }
        rows = [pairs[key] for key in sorted(pairs)]
        sidecar = b"".join(encoded(row) for row in rows)
        qrels = "".join(
            f"{row['query_id']} 0 {row['document_id']} {row['grade']}\n"
            for row in rows if row["status"] == "judged"
        ).encode("utf-8")
        metadata = self.gate.dataset_metadata
        manifest = {
            "schema_version": "pilot-export-1", "evaluation_protocol": "diagnostic_v1",
            "judgment_type": TIER, "rubric_version": self.gate.rubric_version,
            "dataset_id": self.gate.dataset_id, "snapshot_id": self.gate.evaluation_snapshot_id,
            "corpus_sha256": metadata["corpus_sha256"], "queries_sha256": metadata["queries_sha256"],
            "original_qrels_sha256": metadata["qrels_sha256"],
            "manifest_sha256": self.batch.manifest_sha256, "permission_sha256": ledger.sha256,
            "batch_id": self.batch.batch_id, "batch_sha256": self.batch.sha256,
            "chain_sha256": self._head(prior), "run_count": len(prior),
            "pairs_sha256": digest(sidecar), "qrels_sha256": digest(qrels),
            "pair_counts": {status: sum(row["status"] == status for row in rows)
                            for status in ("judged", "unjudged", "disputed", "restricted")},
        }
        return {"qrels.txt": qrels, "pairs.jsonl": sidecar, "manifest.json": encoded(manifest)}

    def export(self, directory, *, expected_chain_sha256):
        """Export all and only this approved batch. Return the manifest digest."""
        with self._locked() as ledger:
            prior = self._load(ledger)
            if self._head(prior) != expected_chain_sha256:
                raise ValueError("pilot chain differs from the pinned head")
            files = self._export_files(ledger, prior)
            for name, raw in files.items():
                _write_private(Path(directory) / name, raw,
                               before_write=lambda: self._recheck(ledger, prior, files))
            return digest(files["manifest.json"])

    @staticmethod
    def _check_current(prior):
        # All views were freshly rebuilt under this ledger lock. Check the
        # first invalid instant across the entire transaction before writing.
        if prior:
            now = permissions._now()
            deadline = min(item.view.decision.valid_until for item in prior.values())
            if (now >= deadline or any(
                    now < permissions._utc(item.event["proposal_observed"]["recorded_at"])
                    for item in prior.values())):
                raise PermissionError("pilot authorization expired during processing")

    def _recheck(self, ledger, prior, files):
        if self.batch.denied_requests and self._export_files(ledger, prior) != files:
            raise PermissionError("pilot restrictions changed during export")
        self._check_current(prior)

    @contextmanager
    def verified_export(self, directory, *, expected_export_sha256):
        """Check the exact export against independent pins, under the ledger lock."""
        with self._locked() as ledger:
            prior = self._load(ledger)
            files = self._export_files(ledger, prior)
            if digest(files["manifest.json"]) != expected_export_sha256:
                raise ValueError("pilot export differs from the trusted manifest digest")
            directory = Path(directory)
            _private_directory(directory)
            for name, raw in files.items():
                if _read_private(directory / name, before_read=lambda: self._check_current(prior)) != raw:
                    raise ValueError("pilot export does not match deterministic replay")
            def recheck():
                self._recheck(ledger, prior, files)

            recheck()
            yield _loads(files["manifest.json"]), files["qrels.txt"], recheck
