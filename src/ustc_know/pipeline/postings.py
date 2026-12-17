"""Adaptive, lossless postings: compact term rows and bounded high-DF chunks."""
import base64
import struct
import zlib
from collections import Counter
from ustc_know.retrieval.analyzer import terms, fts_token
from ustc_know.corpus.snapshot import digest, encoded

CHUNK_SIZE = 1024
ENTRY = struct.Struct(">QII")


def contributions(record):
    doc_id = record["document_id"]
    a,b = Counter(terms(record["title"])),Counter(terms(record["body"]))
    for term in a.keys() | b.keys():
        yield fts_token(term),(doc_id,a[term],b[term])


def pack_entries(entries):
    rows=sorted(entries)
    if not rows or len(rows)>CHUNK_SIZE or len({r[0] for r in rows})!=len(rows):
        raise ValueError("invalid posting block")
    raw=b"".join(ENTRY.pack(int(k,16),t,b) for k,t,b in rows)
    return {"n":len(rows),"b":base64.b64encode(zlib.compress(raw,1)).decode("ascii")}


def unpack_entries(block):
    n=block["n"]
    if type(n) is not int or not 1<=n<=CHUNK_SIZE:
        raise ValueError("invalid block size")
    compressed=base64.b64decode(block["b"],validate=True)
    dec=zlib.decompressobj()
    raw=dec.decompress(compressed,n*ENTRY.size+1)
    if len(raw)!=n*ENTRY.size or not dec.eof or dec.unused_data or dec.unconsumed_tail:
        raise ValueError("invalid posting payload")
    rows=[(f"{k:016x}",t,b) for k,t,b in ENTRY.iter_unpack(raw)]
    if any(t+b==0 for k,t,b in rows) or any(a[0]>=b[0] for a,b in zip(rows,rows[1:])):
        raise ValueError("invalid posting order or frequency")
    return rows


def term_key(term):
    return f"t_{term}"


def shard_key(term, chunk):
    return f"p_{term}_{chunk}"


def pack_term_rows(item):
    term,entries=item
    rows=sorted(entries)
    if not rows or len({r[0] for r in rows})!=len(rows):
        raise ValueError("duplicate or empty term")
    if len(rows)<=CHUNK_SIZE:
        yield term_key(term),{"df":len(rows),"inline":pack_entries(rows)}
        return
    refs={}
    for start in range(0,len(rows),CHUNK_SIZE):
        index=str(start//CHUNK_SIZE)
        block=pack_entries(rows[start:start+CHUNK_SIZE])
        refs[index]={"count":block["n"],"sha256":digest(encoded(block))}
        yield shard_key(term,index),block
    yield term_key(term),{"df":len(rows),"chunks":refs}
