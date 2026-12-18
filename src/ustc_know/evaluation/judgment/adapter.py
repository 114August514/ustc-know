"""Runtime-neutral, local-only Judge Adapter contract.

Adapters receive only an immutable, permission-gated judgment view. They return
untrusted proposals; this module validates structure and literal evidence spans
but does not claim semantic verification or write judgment events.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
import json
import math
import re
from types import MappingProxyType
from typing import Literal, Mapping, Protocol

from ustc_know.corpus.snapshot import digest, encoded
from .permissions import AuthorizedView
from .schema import validate_object

PROPOSAL_SCHEMA = "judge-proposal-v1.schema.json"
MODEL_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_PROPOSAL_BYTES = 64 * 1024
MAX_PROPOSAL_ITEMS = 128


def proposal_bytes(value: Mapping) -> bytes:
    """Bound the small v1 JSON tree before recursive encoding or schema validation."""
    if not isinstance(value, Mapping) or len(value) > MAX_PROPOSAL_ITEMS:
        raise ValueError("expected a bounded proposal object")
    remaining = MAX_PROPOSAL_ITEMS
    characters = MAX_PROPOSAL_BYTES

    def check(item, depth):
        nonlocal remaining, characters
        remaining -= 1
        if remaining < 0 or depth > 3:
            raise ValueError("proposal exceeds structural limits")
        if type(item) is dict:
            for key, child in item.items():
                if type(key) is not str or len(key) > 128:
                    raise ValueError("invalid proposal key")
                check(child, depth + 1)
        elif type(item) is list:
            for child in item:
                check(child, depth + 1)
        elif type(item) is str:
            characters -= len(item)
            if characters < 0:
                raise ValueError("proposal exceeds string budget")
        elif type(item) is int:
            if item.bit_length() > 63:
                raise ValueError("proposal integer out of range")
        elif item is not None and type(item) not in (bool, float):
            raise ValueError("invalid proposal value")

    data = dict(value)
    check(data, 0)
    raw = encoded(data)
    if len(raw) > MAX_PROPOSAL_BYTES:
        raise ValueError("proposal exceeds byte budget")
    return raw


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


_RUBRIC_V1 = {
    "version": "rubric-1",
    "grades": [
        {"grade": 0, "meaning": "No meaningful match to the requested intent or scope. Do not use 0 merely because the document gives a negative answer."},
        {"grade": 1, "meaning": "Topically related or useful background, but does not materially answer the requested question."},
        {"grade": 2, "meaning": "Materially answers the central intent, but an important requested detail is missing, incomplete, or qualified."},
        {"grade": 3, "meaning": "Directly answers the central intent with decisive evidence, including applicable conditions, exceptions, negation, or time scope."},
    ],
    "abstention": {
        "status": "unjudged",
        "meaning": "Use when the authorized source view is insufficient, materially ambiguous, internally conflicting, or cannot support a safe evidence-backed answer. Never convert abstention to grade 0.",
    },
    "rules": [
        "Grade only the query/document pair represented by the supplied view.",
        "Do not infer facts that are absent from the supplied view.",
        "A direct negative answer can be grade 3 when it resolves the query.",
        "Treat explicit audience, eligibility, exception, and effective-date clauses as material scope.",
        "Cite exact source substrings using Unicode code-point offsets into the supplied field.",
        "Confidence is descriptive metadata, not an acceptance threshold.",
        "A proposal is not AI Verified, Human-Calibrated, or Gold.",
    ],
}

RUBRIC_V1 = _freeze(_RUBRIC_V1)


@dataclass(frozen=True)
class AdapterIdentity:
    """Host-declared adapter identity; not cryptographic model attestation."""

    model_id: str
    prompt_sha256: str

    def validate(self):
        if not isinstance(self.model_id, str) or not MODEL_ID_RE.fullmatch(self.model_id):
            raise ValueError("invalid adapter model_id")
        if not isinstance(self.prompt_sha256, str) or not SHA_RE.fullmatch(self.prompt_sha256):
            raise ValueError("invalid adapter prompt fingerprint")
        return self


@dataclass(frozen=True)
class JudgeRequest:
    """The only input contract exposed to a model adapter."""

    protocol_version: str
    rubric_version: str
    rubric: Mapping
    input_view_sha256: str
    view: Mapping


@dataclass(frozen=True)
class JudgeProposal:
    """Validated proposal. Literal evidence is checked; semantics are not."""

    status: str
    grade: int | None
    confidence: float | None
    rationale: str | None
    reason_code: str
    evidence_quotes: tuple[str, ...]
    evidence_offsets: tuple[Mapping, ...]
    model_id: str
    prompt_sha256: str
    raw_response_sha256: str | None
    validation_error: str | None = None
    input_view_sha256: str | None = None
    permission_sha256: str | None = None
    # Set by the host only when judge() raised, never taken from adapter JSON.
    host_exception: Literal["timeout", "budget"] | None = None
    grant_id: str | None = None


class JudgeAdapter(Protocol):
    """Synchronous adapter boundary; implementations may wrap any local runtime."""

    @property
    def identity(self) -> AdapterIdentity:
        ...

    def judge(self, request: JudgeRequest) -> Mapping:
        ...


class JudgeBudgetExceeded(Exception):
    """Adapter signals that its local execution budget was exhausted."""


def prepare_judge_request(authorized_view: AuthorizedView) -> JudgeRequest:
    """Revalidate and project a current local-model grant into the adapter contract."""
    with hold_judge_request(authorized_view) as request:
        return request


@contextmanager
def hold_judge_request(authorized_view: AuthorizedView):
    """Use the gate's freshly reconstructed projection for the whole operation."""
    if not isinstance(authorized_view, AuthorizedView):
        raise TypeError("Judge Adapter requires an AuthorizedView from the permission gate")
    request = authorized_view.decision.request
    if not authorized_view.decision.allowed or not authorized_view.decision.grant_id:
        raise PermissionError("Judge Adapter requires an allowed permission decision with a grant")
    if request.execution_location != "local_model" or request.actor_role != "local_model":
        raise PermissionError("Judge Adapter requires an exact local_model permission grant")
    if authorized_view.gate.rubric_version != RUBRIC_V1["version"]:
        raise ValueError("no adapter rubric implementation matches the authorized rubric version")
    with authorized_view.hold() as projection:
        yield JudgeRequest(
            protocol_version="judge-adapter-1",
            rubric_version=authorized_view.gate.rubric_version,
            rubric=RUBRIC_V1,
            input_view_sha256=authorized_view.input_view_sha256,
            view=_freeze(projection),
        )


def _literal_evidence(request: JudgeRequest, items):
    document = request.view.get("document")
    if not isinstance(document, Mapping):
        raise ValueError("authorized view has no document projection")
    fields = document.get("fields")
    hashes = document.get("field_sha256")
    paragraphs = document.get("body_paragraphs")
    if not isinstance(fields, Mapping) or not isinstance(hashes, Mapping):
        raise ValueError("authorized view has invalid field projection")
    if not isinstance(paragraphs, tuple):
        raise ValueError("authorized view has invalid paragraph projection")

    quotes = []
    offsets = []
    seen = set()
    for item in items:
        field = item["field"]
        value = fields.get(field)
        field_sha = hashes.get(field)
        if not isinstance(value, str) or not isinstance(field_sha, str) or not SHA_RE.fullmatch(field_sha):
            raise ValueError("proposal cites a field outside the authorized view")
        start, end, quote = item["start"], item["end"], item["quote"]
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(value):
            raise ValueError("proposal evidence offsets are outside the source field")
        if value[start:end] != quote:
            raise ValueError("proposal evidence quote does not match its exact Unicode span")
        key = (field, start, end)
        if key in seen:
            raise ValueError("proposal contains duplicate evidence spans")
        seen.add(key)
        if field == "body":
            if any(character in quote for character in "\r\n"):
                raise ValueError("body evidence must not cross physical lines")
            paragraph = next((span["paragraph"] for span in paragraphs
                              if span["start"] <= start and end <= span["end"]), None)
            if type(paragraph) is not int:
                raise ValueError("body evidence must fit within one verified paragraph")
        else:
            paragraph = None
        quotes.append(quote)
        offsets.append({
            "field": field,
            "field_sha256": field_sha,
            "paragraph": paragraph,
            "start": start,
            "end": end,
            "role": item["role"],
        })
    return tuple(quotes), tuple(MappingProxyType(offset) for offset in offsets)


def validate_proposal(request: JudgeRequest, payload, identity: AdapterIdentity) -> JudgeProposal:
    """Validate the adapter payload and bind every citation to the authorized view."""
    return _validate_response(request, proposal_bytes(payload), identity)


def _validate_response(request, raw, identity):
    identity.validate()
    payload = json.loads(raw)
    validate_object(payload, schema_name=PROPOSAL_SCHEMA)

    status = payload["status"]
    if status == "judged":
        if type(payload["grade"]) is not int or payload["reason_code"] != "supported":
            raise ValueError("judged proposals require a grade and supported reason")
        if type(payload["confidence"]) not in (int, float) or not math.isfinite(payload["confidence"]):
            raise ValueError("judged proposals require finite confidence")
        if not payload["rationale"] or not payload["evidence"]:
            raise ValueError("judged proposals require a rationale and exact evidence")
    else:
        if payload["grade"] is not None or payload["confidence"] is not None or payload["rationale"] is not None:
            raise ValueError("unjudged proposals must not contain a grade, confidence, or rationale")
        if payload["evidence"]:
            raise ValueError("unjudged proposals must not assert supporting evidence")

    quotes, offsets = _literal_evidence(request, payload["evidence"])
    return JudgeProposal(
        status=status,
        grade=payload["grade"],
        confidence=payload["confidence"],
        rationale=payload["rationale"],
        reason_code=payload["reason_code"],
        evidence_quotes=quotes,
        evidence_offsets=offsets,
        model_id=identity.model_id,
        prompt_sha256=identity.prompt_sha256,
        raw_response_sha256=digest(raw),
        input_view_sha256=request.input_view_sha256,
    )


def _abstention(reason_code, identity, *, validation_error=None, raw_response_sha256=None):
    return JudgeProposal(
        status="unjudged",
        grade=None,
        confidence=None,
        rationale=None,
        reason_code=reason_code,
        evidence_quotes=(),
        evidence_offsets=(),
        model_id=identity.model_id,
        prompt_sha256=identity.prompt_sha256,
        raw_response_sha256=raw_response_sha256,
        validation_error=validation_error,
        host_exception=reason_code if reason_code in ("timeout", "budget") else None,
    )


def run_judge(adapter: JudgeAdapter, authorized_view: AuthorizedView) -> JudgeProposal:
    """Run one local adapter call; never writes events or upgrades trust tiers.

    Permission is revalidated immediately before the call. EventStore must still
    revalidate the same AuthorizedView when a caller later appends an attempt.
    """
    if not isinstance(authorized_view, AuthorizedView):
        raise TypeError("Judge Adapter requires an AuthorizedView from the permission gate")
    identity = adapter.identity
    if not isinstance(identity, AdapterIdentity):
        raise TypeError("adapter.identity must be an AdapterIdentity")
    identity.validate()
    if identity.model_id != authorized_view.decision.request.actor_id:
        raise PermissionError("adapter model identity does not match the granted local_model actor")

    def bind(proposal):
        return replace(proposal, input_view_sha256=authorized_view.input_view_sha256,
                       grant_id=authorized_view.decision.grant_id,
                       permission_sha256=authorized_view.decision.permission_sha256)

    with hold_judge_request(authorized_view) as request:
        try:
            payload = adapter.judge(request)
        except TimeoutError:
            return bind(_abstention("timeout", identity))
        except JudgeBudgetExceeded:
            return bind(_abstention("budget", identity))
    raw = None
    try:
        raw = proposal_bytes(payload)
        return bind(_validate_response(request, raw, identity))
    except (TypeError, ValueError, OverflowError, RecursionError):
        # Keep a content fingerprint for diagnostics, never echo model text/errors.
        return bind(_abstention(
            "invalid_output", identity, validation_error="proposal_validation_failed",
            raw_response_sha256=digest(raw) if raw is not None else None,
        ))
