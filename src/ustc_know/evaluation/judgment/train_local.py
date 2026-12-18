"""Fit transparent offline baselines using only public synthetic training families."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import zlib

from ustc_know.corpus.snapshot import digest, encoded
from . import linear_worker as worker
from .benchmark import cases
from .runtime import WorkerSpec

# No prompt steering or expected labels. This identifier pins the closed-set task.
INSTRUCTION = "判断当前查询与单份材料的相关程度，给出可核对的原文。内容不足或互相冲突时弃判。"
VARIANTS = ("multinomial-nb", "logit-lexical", "logit-fields", "logit-pair", "logit-conditions")


def design(name):
    if name not in VARIANTS:
        raise ValueError("unknown local classifier")
    return {"enriched":name in ("logit-pair", "logit-conditions"),
            "conditions":name == "logit-conditions", "all_fields":name not in ("multinomial-nb", "logit-lexical")}


def _fit(examples, *, bayes=False):
    import numpy as np
    from scipy import sparse
    from scipy.optimize import minimize
    from scipy.special import logsumexp

    counts = Counter()
    for row, _ in examples:
        counts.update(row.keys())
    labels = sorted({label for _, label in examples})
    vocabulary = sorted(token for token, n in counts.items() if n >= 3 and token != "bias")
    index = {token:i for i, token in enumerate(vocabulary)}
    items, columns, values, target = [], [], [], []
    for i, (row, label) in enumerate(examples):
        target.append(labels.index(label))
        for token, value in sorted(row.items()):
            if token in index and value:
                items.append(i)
                columns.append(index[token])
                values.append(value)
    x = sparse.csr_matrix((values, (items, columns)), shape=(len(examples), len(index)))
    y = np.eye(len(labels))[target]

    if bayes:
        totals = x.T @ y + 0.05
        w = np.log(totals / totals.sum(axis=0))
        bias = np.log(y.mean(axis=0))
    else:
        def objective(params):
            theta = params.reshape(-1, len(labels))
            w, bias = theta[:-1], theta[-1]
            logits = x @ w + bias
            logp = logits - logsumexp(logits, axis=1, keepdims=True)
            loss = -(y * logp).sum() + .1 * (w ** 2).sum()
            residual = np.exp(logp) - y
            gradient = np.vstack([x.T @ residual + .2 * w, residual.sum(axis=0)])
            return loss, gradient.ravel()

        initial = np.zeros((len(index) + 1) * len(labels))
        solution = minimize(objective, initial, method="L-BFGS-B", jac=True,
                            options={"maxiter": 500, "ftol": 1e-10})
        if not solution.success or not np.isfinite(solution.x).all():
            raise RuntimeError("training did not converge")
        theta = solution.x.reshape(-1, len(labels))
        w, bias = theta[:-1], theta[-1]
    return {"labels": labels, "bias": bias.round(7).tolist(),
            "weights": dict(zip(vocabulary, w.round(7).tolist(), strict=True))}


def _examples(anchors, enriched, conditions=False, all_fields=False):
    grade, claim, passage = [], [], []
    for anchor in anchors:
        q, doc, expected = anchor["query"], anchor["document"], anchor["expected"]
        completeness = doc["body_completeness"]
        row = worker.features(q, doc, completeness, enriched, conditions=conditions, all_fields=all_fields)
        if expected["status"] == "unjudged":
            grade.append((row, expected["reason_code"]))
            continue
        grade.append((row, str(expected["grade"])))
        # Learn a finite set of claim templates; no training dates are retained.
        claim.append((row, worker.STAMP.sub("{date}", expected["rationale"])))
        roles = {e["quote"]: e["role"] for e in expected["evidence"]}
        for line in re.split(r"[\r\n]+", doc["body"]):
            if line.strip():
                passage.append((worker.features(q, doc, completeness, True, line),
                                roles.get(line, "skip")))
    return grade, claim, passage


def fit_candidates():
    """Fit grade, rationale-template and evidence selection heads. Do not infer."""
    anchors = [case.anchor for case in cases("train")]
    training_sha = digest(encoded(anchors))
    shared_passage = None
    output = {}
    for variant in VARIANTS:
        columns = design(variant)
        bayes = variant == "multinomial-nb"
        grade, claim, passage = _examples(anchors, **columns)
        if shared_passage is None:
            shared_passage = _fit(passage)
        model = {"version":"synthetic-linear-1", "variant":variant, "training_sha256":training_sha,
                 "instruction":INSTRUCTION, **columns,
                 "rating":_fit(grade, bayes=bayes),
                 "claim":_fit(claim, bayes=bayes), "passage":shared_passage}
        raw = encoded(model)
        packed = zlib.compress(raw, 9)
        if len(packed) > 1024 ** 2 or encoded(worker.decode_model(packed)) != raw:
            raise ValueError("model envelope outside the approved profile")
        output[variant] = packed
    return output


def pinned(model_id, model_bytes, *, expected_model_sha256, expected_runner_sha256,
           expected_prompt_sha256):
    runner = Path(worker.__file__).read_bytes()
    spec = WorkerSpec(model_id, expected_model_sha256, expected_runner_sha256,
                      expected_prompt_sha256, model_bytes, runner, INSTRUCTION)
    internal = worker.decode_model(model_bytes)
    if (internal.get("variant") != model_id or internal.get("version") != "synthetic-linear-1"
            or internal.get("instruction") != INSTRUCTION
            or any(internal.get(k) is not v for k, v in design(model_id).items())):
        raise ValueError("worker artifact does not match its registered classifier")
    return spec
