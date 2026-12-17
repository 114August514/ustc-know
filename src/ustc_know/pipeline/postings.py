"""Shared full inverted index layout; one term, up to 16 ID-prefix shards."""
from collections import Counter
from ustc_know.retrieval.analyzer import terms, fts_token, normalize
from ustc_know.corpus.snapshot import digest, encoded

SHARDS = "0123456789abcdef"


def contributions(record):
    doc_id = record["document_id"]
    a, b = Counter(terms(record["title"])), Counter(terms(record["body"]))
    for term in a.keys() | b.keys():
        yield (fts_token(term), doc_id[0]), (doc_id, a[term], b[term])


def pack_shard(entries):
    rows = sorted(entries)
    if len({r[0] for r in rows}) != len(rows):
        raise ValueError("duplicate posting")
    return rows


def shard_key(term, shard):
    return f"p_{term}_{shard}"


def term_key(term):
    return f"t_{term}"


def pack_term(shards):
    refs = {}
    for shard, entries in shards:
        if shard not in SHARDS or shard in refs:
            raise ValueError("invalid posting shard")
        refs[shard] = {"count": len(entries), "sha256": digest(encoded(entries))}
    return {"df": sum(v["count"] for v in refs.values()), "shards": refs}
