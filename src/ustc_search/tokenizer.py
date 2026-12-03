"""Shared Chinese/English tokenization and BM25 scoring helpers for Spark and search API."""

from __future__ import annotations

import math
import re
from collections import Counter

import jieba

STOPWORDS = {
    "的", "了", "和", "是", "在", "与", "及", "等", "对", "为", "中", "之", "并", "或",
    "有", "也", "都", "将", "被", "把", "给", "让", "向", "从", "到", "按", "于", "而",
    "关于", "以及", "有关", "进行", "开展", "通过", "根据", "按照", "可以", "应当", "相关",
    "中国科学技术大学", "中国科大", "科大",
    "the", "a", "an", "of", "to", "in", "for", "and", "or", "is", "are", "on", "by",
    "at", "with", "from", "as", "this", "that", "be", "it",
}

_PUNCT_RE = re.compile(r"^[\W_]+$", re.UNICODE)


def tokenize_text(text: str, *, for_query: bool = False) -> list[str]:
    """Tokenize Chinese/English text using jieba search mode with consistent normalization."""
    if not text:
        return []
    raw_tokens = [tok.strip().lower() for tok in jieba.cut_for_search(text)]
    filtered: list[str] = []
    for tok in raw_tokens:
        if not tok or _PUNCT_RE.match(tok):
            continue
        if tok in STOPWORDS:
            continue
        if len(tok) == 1 and not for_query:
            continue
        filtered.append(tok)

    if for_query and not filtered:
        return [tok for tok in raw_tokens if tok and not _PUNCT_RE.match(tok)]
    return filtered


def count_terms(tokens: list[str]) -> Counter[str]:
    return Counter(tokens)


def compute_idf(n_docs: int, df: int) -> float:
    return math.log((max(n_docs, 1) - df + 0.5) / (df + 0.5) + 1.0)


def bm25_tf_component(tf: int, dl: int, avgdl: float, k1: float = 1.5, b: float = 0.75) -> float:
    if tf <= 0:
        return 0.0
    denom = tf + k1 * (1.0 - b + b * (max(dl, 1) / max(avgdl, 1.0)))
    return (tf * (k1 + 1.0)) / denom


def bm25_doc_term_score(
    idf: float,
    body_tf: int,
    title_tf: int,
    dl: int,
    avgdl: float,
    title_dl: int = 8,
    avg_title_dl: float = 8.0,
) -> float:
    """Compute weighted BM25 score combining body and title field matches."""
    body_part = idf * bm25_tf_component(body_tf, dl, avgdl, k1=1.5, b=0.75)
    title_part = idf * bm25_tf_component(title_tf, title_dl, avg_title_dl, k1=1.2, b=0.5)
    return body_part + 2.5 * title_part
