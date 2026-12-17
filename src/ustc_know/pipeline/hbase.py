"""Run-specific HBase publication and strict REST reads.

Only a verified run with a final commit row may be queried. Never reset tables.
"""
from __future__ import annotations

import base64
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from ustc_know.corpus.snapshot import digest, encoded, verify_snapshot
from ustc_know.retrieval.analyzer import ANALYZER_VERSION
from .batch import Run
from .postings import contributions, pack_shard, pack_term, shard_key, term_key, SHARDS

VERSION = "hbase-1"


def b64(data):
    return base64.b64encode(data).decode("ascii")


class RestStore:
    """Single family v, single JSON cell v:json; strict readback."""
    def __init__(self, endpoint: str, table: str):
        if not table.startswith("ustc_v2_"):
            raise ValueError("V2 tables only")
        self.url = endpoint.rstrip("/") + "/" + quote(table, safe="")
        self.table = table

    def request(self, path, method="GET", payload=None, missing=False):
        req = Request(self.url + path, data=None if payload is None else encoded(payload),
                      headers={"Accept":"application/json","Content-Type":"application/json"}, method=method)
        try:
            with urlopen(req, timeout=30) as res:
                data = res.read()
                return json.loads(data) if method=="GET" else None
        except HTTPError as exc:
            if missing and exc.code == 404:
                return None
            raise

    def create(self):
        # POST creates only; explicitly reject an existing schema.
        if self.request("/schema", missing=True) is not None:
            raise ValueError("table already exists; use a new run")
        self.request("/schema", "POST", {"name":self.table,"ColumnSchema":[{"name":"v","VERSIONS":"1"}]})

    def put_many(self, rows):
        payload = {"Row":[{"key":b64(k.encode()),"Cell":[{"column":b64(b"v:json"),"$":b64(encoded(v))}]} for k,v in rows.items()]}
        self.request("/fakerow","PUT",payload)

    def get_many(self, keys):
        result = {}
        keys = list(dict.fromkeys(keys))
        for i in range(0,len(keys),32):
            part = keys[i:i+32]
            data = self.request("/multiget?" + urlencode([("row",key) for key in part]),missing=True)
            if data is None:
                continue
            for row in data["Row"]:
                key = base64.b64decode(row["key"]).decode()
                cells = row["Cell"]
                if key not in part or key in result or len(cells)!=1 or base64.b64decode(cells[0]["column"])!=b"v:json":
                    raise ValueError("invalid HBase row response")
                result[key] = json.loads(base64.b64decode(cells[0]["$"]))
        return result


def verified_rows(store, rows):
    pending = {}
    for key,value in rows:
        if key in pending:
            raise ValueError("duplicate row key")
        pending[key]=value
        if len(pending)>=32:
            store.put_many(pending)
            if store.get_many(list(pending)) != pending:
                raise ValueError("HBase write verification failed")
            pending={}
    if pending:
        store.put_many(pending)
        if store.get_many(list(pending)) != pending:
            raise ValueError("HBase write verification failed")


def bucket(key):
    return digest(key.encode())[0]


def catalog_rows(entries, prefix):
    buckets=defaultdict(dict)
    for key,value in entries.items():
        buckets[bucket(key)][key]=value
    rows={}
    refs={}
    for b,content in sorted(buckets.items()):
        key=f"{prefix}_{b}"
        rows[key]=content
        refs[b]=digest(encoded(content))
    return rows,refs


def load_postings(directory: Path):
    if not (directory/"_SUCCESS").is_file():
        raise ValueError("Spark postings output incomplete")
    for part in sorted(directory.glob("part-*")):
        with part.open() as stream:
            for line in stream:
                row=json.loads(line)
                yield row["key"],row["value"]


def posting_fingerprint(term, entry):
    return int(digest(encoded([term,list(entry)])),16)


def publish(store, run: Run, snapshot: Path, posting_rows):
    manifest=verify_snapshot(snapshot)
    if (run.snapshot_id,run.kind)!=(manifest["snapshot_id"],manifest["kind"]):
        raise ValueError("wrong HBase snapshot")
    # Independently compute expected per-term counts and order-independent
    # fingerprints, without retaining every document-term pair in memory.
    expected=defaultdict(lambda:[0,0])
    docs={}
    modulus=2**256
    with (snapshot/"documents.jsonl").open() as stream:
        for line in stream:
            r=json.loads(line)
            docs[r["document_id"]]=r
            for (term,_),entry in contributions(r):
                expected[term][0]+=1
                expected[term][1]=(expected[term][1]+posting_fingerprint(term,entry))%modulus
    actual=defaultdict(lambda:[0,0])
    term_refs={}
    shard_refs=defaultdict(dict)
    seen=set()
    store.create()
    def checked():
        for key,value in posting_rows:
            if key in seen:
                raise ValueError("duplicate Spark row")
            seen.add(key)
            if key.startswith("p_"):
                _,term,shard=key.split("_")
                if shard not in SHARDS or not value or value!=[list(x) for x in pack_shard(value)]:
                    raise ValueError("invalid shard")
                for entry in value:
                    if len(entry)!=3 or entry[0] not in docs or entry[0][0]!=shard or any(type(n) is not int or n<0 for n in entry[1:]) or sum(entry[1:])==0:
                        raise ValueError("invalid posting")
                    actual[term][0]+=1
                    actual[term][1]=(actual[term][1]+posting_fingerprint(term,entry))%modulus
                shard_refs[term][shard]={"count":len(value),"sha256":digest(encoded(value))}
            elif key.startswith("t_"):
                term_refs[key[2:]]=value
            else:
                raise ValueError("unknown posting row")
            yield key,value
    verified_rows(store, checked())
    if dict(actual)!=dict(expected) or set(term_refs)!=set(expected):
        raise ValueError("incomplete or inconsistent postings")
    for term,refs in term_refs.items():
        if refs!={"df":expected[term][0],"shards":shard_refs[term]}:
            raise ValueError("term/shard metadata mismatch")
    verified_rows(store, (("d_"+k,v) for k,v in docs.items()))
    doc_rows,doc_refs=catalog_rows({k:digest(encoded(v)) for k,v in docs.items()},"dc")
    term_rows,term_catalog=catalog_rows({k:digest(encoded(v)) for k,v in term_refs.items()},"tc")
    verified_rows(store, doc_rows.items())
    verified_rows(store, term_rows.items())
    meta={"run":run.__dict__,"manifest":manifest,"index_version":VERSION,
          "analyzer_version":ANALYZER_VERSION,"doc_catalog":doc_refs,"term_catalog":term_catalog,
          "term_count":len(expected),"posting_count":sum(v[0] for v in expected.values()),
          "attachment_counts":dict(Counter(r["source_id"] for r in docs.values() if r["format"]!="html"))}
    verified_rows(store,[("commit",meta)])
    return meta
