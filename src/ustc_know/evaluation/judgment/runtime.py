"""Offline local execution. The trusted operator pins the worker and model bytes."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import timedelta
import os
import time

from ustc_know.corpus.snapshot import digest, encoded
from . import permissions
from .adapter import (
    AdapterIdentity, JudgeProposal, JudgeRequest, MODEL_ID_RE, RUBRIC_V1, _abstention,
    _freeze, validate_proposal,
)
from .isolation import Limits, Metrics, PilotFailure, supervise
from .verification import EvidenceDiagnostics, verify_evidence

RUNTIME_VERSION = "local-judge-2"


@dataclass(frozen=True, slots=True)
class WorkerSpec:
    """Approval inputs. Never obtain expected digests from a worker response."""

    model_id: str
    model_sha256: str
    runner_sha256: str
    prompt_sha256: str
    model: bytes = field(repr=False)
    runner: bytes = field(repr=False)
    prompt: str = field(repr=False)
    limits: Limits = Limits()

    def __post_init__(self):
        if (type(self.limits) is not Limits or type(self.runner) is not bytes
                or type(self.model) is not bytes or type(self.prompt) is not str
                or not 0 < len(self.runner) <= 2 ** 20
                or not 0 < len(self.model) <= 64 * 2 ** 20
                or not 0 < len(self.prompt) <= 8192):
            raise ValueError("invalid local worker configuration")
        AdapterIdentity(self.model_id, self.prompt_sha256).validate()
        if (digest(self.model) != self.model_sha256 or digest(self.runner) != self.runner_sha256
                or digest(self.prompt.encode()) != self.prompt_sha256):
            raise ValueError("unapproved local artifact or prompt")

    @property
    def config_sha256(self):
        return configuration_digest(self.model_id, self.model_sha256, self.runner_sha256,
                                    self.prompt_sha256, self.limits)


def configuration_digest(actor, model, runner, prompt, limits):
    """Check a proposed binding before loading its artifact or any document."""
    return digest(encoded({"protocol": RUNTIME_VERSION, "limits": asdict(limits),
                           "model": model, "runner": runner, "prompt": prompt,
                           "actor": actor, "rubric": _plain(RUBRIC_V1)}))


@dataclass(frozen=True)
class Execution:
    proposal: JudgeProposal = field(repr=False)
    diagnostics: EvidenceDiagnostics
    receipt: dict
    metrics: Metrics


def _plain(value):
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    if hasattr(value, "items"):
        return {k:_plain(v) for k, v in value.items()}
    return value


def _revision(path):
    stat = os.stat(path, follow_symlinks=False)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _parse(request, view, identity, response):
    try:
        # Decode UTF-8 explicitly. Refuse duplicate names, non-finite numbers,
        # trailing documents, deep trees and out-of-view citations.
        payload = permissions._loads(response.decode("utf-8"))
        proposal = validate_proposal(request, payload, identity)
        if proposal.status == "unjudged" and proposal.reason_code not in ("insufficient", "conflict"):
            raise ValueError("workers may only report semantic abstentions")
    except (ValueError, TypeError, OverflowError, RecursionError):
        proposal = _abstention("invalid_output", identity,
                               validation_error="proposal_validation_failed",
                               raw_response_sha256=digest(response))
    return replace(proposal, input_view_sha256=view.input_view_sha256,
                   grant_id=view.decision.grant_id,
                   permission_sha256=view.decision.permission_sha256)


def execute(view: permissions.AuthorizedView, spec: WorkerSpec, *, run_id: str, cancel=None):
    """Return only currently authorized results. A technical stop has no grade.

    A failed attempt is counted by the caller, never silently retried. The host
    pins the receipt outside the model's reach before further processing.
    """
    if type(view) is not permissions.AuthorizedView or type(spec) is not WorkerSpec:
        raise TypeError("expected authorized view and pinned worker")
    if not isinstance(run_id, str) or not MODEL_ID_RE.fullmatch(run_id):
        raise ValueError("invalid execution identifier")
    start = time.monotonic()
    metrics = Metrics()
    try:
        return _execute(view, spec, run_id, cancel, start, metrics)
    except PilotFailure as exc:
        exc.metrics = metrics
        raise
    except (OSError, ValueError, KeyError, TypeError):
        error = PilotFailure("authorization_failed")
        error.metrics = metrics
        raise error from None
    finally:
        metrics.elapsed_ms = round(1000 * (time.monotonic() - start), 3)


def _execute(view, spec, run_id, cancel, start, metrics):
    grant = view.decision
    actor = grant.request
    if (actor.execution_location != "local_model" or actor.actor_role != "local_model"
            or actor.actor_id != spec.model_id or view.gate.rubric_version != RUBRIC_V1["version"]):
        raise PilotFailure("wrong_actor")
    limits = spec.limits
    deadline = start + limits.wall_ms / 1000
    def current_lease():
        return view.lease(nonblocking=True, max_bytes=limits.ledger_bytes)

    clock = permissions._now()
    started_at = permissions._iso(clock)
    if permissions._utc(grant.checked_at) > clock:
        raise PilotFailure("authorization_changed")
    with current_lease() as (projection, valid_until):
        if clock + timedelta(milliseconds=limits.wall_ms + limits.cleanup_ms) >= valid_until:
            raise PilotFailure("expiring_grant")
        revision = _revision(view.gate.ledger_path)
        request = JudgeRequest("judge-adapter-1", view.gate.rubric_version, RUBRIC_V1,
                               view.input_view_sha256, _freeze(projection))
        # Neither task_ref nor a label, rank, backend or record identifier goes to the worker.
        data = encoded({"protocol": RUNTIME_VERSION, "rubric": _plain(RUBRIC_V1),
                        "instruction": spec.prompt, "query": projection["query"],
                        "document": projection["document"]})

    def check():
        nonlocal clock
        if cancel is not None and cancel.is_set():
            raise PilotFailure("cancelled")
        if time.monotonic() >= deadline:
            raise PilotFailure("timeout")
        now = permissions._now()
        if now < clock or now >= valid_until or _revision(view.gate.ledger_path) != revision:
            raise PilotFailure("authorization_changed")
        clock = now

    @contextmanager
    def authorize_write():
        # Short non-blocking read lock per writable chunk. Never wait for worker I/O
        # with a lock held. A committed replacement invalidates the whole task.
        try:
            with current_lease():
                check()
                yield
        except (BlockingIOError, PermissionError):
            # A concurrent writer may have the lock before publishing the new inode.
            # Refuse the remainder even when the revision change isn't visible yet.
            raise PilotFailure("authorization_changed") from None

    response = supervise(spec.runner, spec.model, data, limits, metrics, start, check, authorize_write)
    check()
    with current_lease():
        check()
        proposal = _parse(request, view, AdapterIdentity(spec.model_id, spec.prompt_sha256), response)
        diagnostics = verify_evidence(view, proposal)
        if diagnostics.proposal_sha256 is None:
            raise PilotFailure("noncanonical_result")
        check()
        receipt = dict(run_id=run_id, model_id=spec.model_id, model_sha256=spec.model_sha256,
                       authorized_at=grant.checked_at, started_at=started_at,
                       finished_at=permissions._iso(clock),
                       runner_sha256=spec.runner_sha256, prompt_sha256=spec.prompt_sha256,
                       config_sha256=spec.config_sha256, grant_id=grant.grant_id,
                       permission_sha256=grant.permission_sha256,
                       input_view_sha256=view.input_view_sha256,
                       proposal_sha256=diagnostics.proposal_sha256)
        check()
        return Execution(proposal, diagnostics, receipt, metrics)
