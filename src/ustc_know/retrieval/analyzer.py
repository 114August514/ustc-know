"""Deterministic, dependency-free vocabulary shared by all retrieval backends."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

ANALYZER_VERSION = "ngram-2"
# Query planning changes independently of the persisted vocabulary.
QUERY_PLAN_VERSION = "query-3"
_CJK = r"\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af"
_WORD = re.compile(rf"[{_CJK}]+|[a-z0-9]+[+#]*", re.I)
_HAN = re.compile(rf"[{_CJK}]")
# Unicode category Co. HBase checks positions in full candidate bodies;
# avoid a Python call per character when stripping private-use code points.
_PRIVATE_USE = re.compile(r"[\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd]")
_QUERY = re.compile(r'"([^"]+)"|([^\s"]+)')
_ALIASES = (
    ("保研", "推免", "推荐免试"),
    ("gpa", "绩点", "平均学分绩点", "学分绩点"),
    ("大研", "大学生研究计划", "大学生研究训练计划"),
    ("医保报销", "医保政策", "基本医疗保险", "城镇居民医疗保险"),
    ("校车", "校园班车", "班车时刻表"),
    ("退课", "退选", "课程退选", "放弃课程修读"),
    ("选课", "选修", "课程选择"),
    ("助学金", "国家助学金", "奖助学金"),
    ("转专业", "专业调整", "转院系", "专业转换"),
    ("成绩证明", "成绩单", "成绩单办理"),
)
SYNONYMS = {term: group for group in _ALIASES for term in group}
_COMPOUNDS = {"图书馆座位": ("图书馆", "座位")}
# Only explicit leading procedure-question frames; not a general tokenizer.
_PROCEDURE = re.compile(rf"^(?:如何办理|怎么办理)\s*(?P<topic>[{_CJK}].*)$")

# Only expand a complete, unquoted service query. Keep the topic literal:
# aliases for a standalone topic can be much broader than the requested task.
_SERVICES = {
    "转专业申请表": (("转专业",), "申请表"),
    "推免申请": (("推免",), "申请"),
    "奖学金申请表": (("奖学金",), "申请表"),
    "宿舍申请": (("宿舍",), "申请"),
    "校车时刻表": (("校车", "校园班车"), "时刻表"),
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(_PRIVATE_USE.sub("", text).split())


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
    nearby: bool = False


def plan_query(query: str) -> tuple[Clause, ...]:
    query = normalize(query)
    if len(query) > 300 or query.count('"') % 2:
        raise ValueError("query too long or unmatched quote")
    # Preserve explicit quoted syntax and standalone frames. A procedure
    # question with a Han topic is a topic lookup, not a literal full sentence.
    if '"' not in query:
        frame = _PROCEDURE.fullmatch(query)
        if frame:
            topic = frame["topic"].rstrip("? ")
            if terms(topic):
                query = topic

    if query in _SERVICES:
        topics, action = _SERVICES[query]
        return (Clause(topics, required=True, nearby=True),
                Clause((action,), required=True, nearby=True))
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
    """Necessary terms only, so intersection cannot remove an exact match.

    Mixed Han/Latin phrases use Han anchors: literal Han matching does not
    require the Latin part to be a standalone word.
    """
    words = _WORD.findall(variant)
    han = [w for w in words if _HAN.match(w)]
    if han:
        return sorted({t for w in han for t in (
            [w] if len(w)==1 else [w[i:i+2] for i in range(len(w)-1)])})
    return sorted(set(words))


def exact_posting_proof(variant: str) -> bool:
    """A literal Han unigram/bigram has no positional ambiguity."""
    return len(variant) in (1,2) and all(_HAN.fullmatch(c) for c in variant) and variant!="大研"


def anchor_groups(clauses):
    return tuple(tuple(tuple(fts_token(t) for t in anchors(v)) for v in c.variants) for c in clauses)


def fts_expression(clauses):
    groups=anchor_groups(clauses)
    parts=["("+" OR ".join("("+" AND ".join('"'+t+'"' for t in variant)+")" for variant in group)+")" for group in groups]
    required=[part for c,part in zip(clauses,parts) if c.required]
    # If required clauses exist, the OR group is redundant for recall but
    # retain it so optional matches can contribute to BM25.
    union="("+" OR ".join(parts)+")"
    return " AND ".join([union,*required])


def matches(variant: str, text: str) -> bool:
    if not _HAN.search(variant):
        return bool(re.search(r"(?<![a-z0-9+#])" + re.escape(variant) + r"(?![a-z0-9+#])", text,re.I))
    if variant == "大研":
        return bool(re.search(r"(?<![科重])大研(?!委会|究)", text))
    return variant in text
