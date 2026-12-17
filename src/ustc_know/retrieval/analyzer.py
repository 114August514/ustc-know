"""Deterministic, dependency-free vocabulary shared by all retrieval backends."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

ANALYZER_VERSION = "ngram-1"
_CJK = r"\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af"
_WORD = re.compile(rf"[{_CJK}]+|[a-z0-9]+[+#]*", re.I)
_HAN = re.compile(rf"[{_CJK}]")
_QUERY = re.compile(r'"([^"]+)"|([^\s"]+)')
_ALIASES = (("保研", "推免", "推荐免试"), ("gpa", "绩点", "平均学分绩点"), ("大研", "大学生研究计划", "大学生研究训练计划"))
SYNONYMS = {term: group for group in _ALIASES for term in group}
_COMPOUNDS = {"图书馆座位": ("图书馆", "座位")}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Co").split())


def terms(text: str) -> list[str]:
    """Index Han unigrams and overlapping bigrams; Latin words retain +/#."""
    out = []
    for word in _WORD.findall(normalize(text)):
        if _HAN.match(word):
            out.extend(word)
            out.extend(word[i:i+2] for i in range(len(word)-1))
        else:
            out.append(word)
    return out


def fts_token(term: str) -> str:
    # Lossless encoding prevents FTS unicode61 from stripping punctuation.
    return "t" + term.encode("utf-8").hex()


@dataclass(frozen=True)
class Clause:
    variants: tuple[str, ...]
    required: bool = False


def plan_query(query: str) -> tuple[Clause, ...]:
    query = normalize(query)
    if len(query) > 300 or query.count('"') % 2:
        raise ValueError("query too long or unmatched quote")
    clauses = []
    for match in _QUERY.finditer(query):
        value = match.group(1) or match.group(2)
        if not terms(value):
            continue
        pieces = (value,) if match.group(1) else _COMPOUNDS.get(value, (value,))
        for piece in pieces:
            variants = (piece,) if match.group(1) else SYNONYMS.get(piece, (piece,))
            clause = Clause(tuple(variants), bool(match.group(1)) or len(pieces) > 1)
            if clause not in clauses:
                clauses.append(clause)
    if len(clauses) > 16:
        raise ValueError("at most 16 query clauses")
    return tuple(clauses)


def anchors(variant: str) -> list[str]:
    """Only a necessary subset is used for candidate recall, never truncation."""
    words = _WORD.findall(variant)
    if not words:
        return []
    first = words[0]
    return [first[:2] if _HAN.match(first) else first]


def matches(variant: str, text: str) -> bool:
    # Han strings use substring matching; ASCII terms use lexical boundaries.
    # Check Latin boundaries even when a phrase also contains Chinese.
    if variant.isascii():
        return bool(re.search(r"(?<![a-z0-9+#])" + re.escape(variant) + r"(?![a-z0-9+#])", text))
    if variant == "大研":
        return bool(re.search(r"(?<![科重])大研(?!委会|究)", text))
    return variant in text
