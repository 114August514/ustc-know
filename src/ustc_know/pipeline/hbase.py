"""Adaptive run-specific HBase publication with strict verification."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import zlib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

from ustc_know.corpus.snapshot import digest, encoded, verify_snapshot
from ustc_know.retrieval.analyzer import ANALYZER_VERSION,normalize,matches
from ustc_know.retrieval.policy import valid_date,excluded_title
from .batch import Run
from .postings import contributions,unpack_entries,CHUNK_SIZE,ENTRY

VERSION="hbase-3"
# Small versioned domain vocabulary for exact-match evidence. This is an
# optimization of existing literal matching, NOT an expansion of recall.
PHRASE_PROOFS=frozenset("""
培养方案 转专业 推荐免试 平均学分绩点 大学生研究计划 大学生研究训练计划
大研 图书馆 座位预约 医保报销 医疗保险 研究生 本科生 奖学金 助学金
国家奖学金 学生资助 学籍管理 教学管理 课程安排 课程大纲 选课系统
学分认定 免修申请 学术交流 创新创业 科研训练 学生工作 校园招聘
就业指导 毕业论文 学位论文 实习实践 研究生院 教务处 学生处
图书馆座位 通知公告 申请条件 报名时间 截止日期 gpa a+
""".split())
MAX_DOCUMENT_BYTES=32*1024*1024
WRITE_ROWS=256
WRITE_BYTES=2*1024*1024
READ_ROWS=128


def b64(data):
    return base64.b64encode(data).decode("ascii")


class RestStore:
    """Persistent connection pool; bounded batch payloads and parallel reads."""
    def __init__(self,endpoint,table):
        import httpx
        if not re.fullmatch(r"ustc_v2_(full|smoke)_[0-9a-f]{32}",table):
            raise ValueError("V2 tables only")
        self.url=endpoint.rstrip("/")+"/"+quote(table,safe="")
        self.table=table
        self.client=httpx.Client(timeout=30,limits=httpx.Limits(max_connections=8,max_keepalive_connections=8),trust_env=False)

    def close(self):
        self.client.close()

    def request(self,path,method="GET",payload=None,missing=False,params=None):
        res=self.client.request(method,self.url+path,content=None if payload is None else encoded(payload),
                                headers={"Accept":"application/json","Content-Type":"application/json"},params=params)
        if missing and res.status_code==404:
            return None
        res.raise_for_status()
        return res.json() if method=="GET" else None

    def create(self):
        if self.request("/schema",missing=True) is not None:
            raise ValueError("table already exists; use a new run")
        self.request("/schema","POST",{"name":self.table,"ColumnSchema":[{"name":"v","VERSIONS":"1"}]})

    def put_many(self,rows):
        payload={"Row":[{"key":b64(k.encode()),"Cell":[{"column":b64(b"v:json"),"$":b64(encoded(v))}]} for k,v in rows.items()]}
        self.request("/fakerow","PUT",payload)

    def _read(self,part):
        data=self.request("/multiget",missing=True,params=[("row",k) for k in part])
        result={}
        if data is None:
            return result
        for row in data["Row"]:
            key=base64.b64decode(row["key"]).decode()
            cells=row["Cell"]
            if key not in part or key in result or len(cells)!=1 or base64.b64decode(cells[0]["column"])!=b"v:json":
                raise ValueError("invalid HBase row response")
            result[key]=json.loads(base64.b64decode(cells[0]["$"]))
        return result

    def get_many(self,keys):
        keys=list(dict.fromkeys(keys))
        parts=[keys[i:i+READ_ROWS] for i in range(0,len(keys),READ_ROWS)]
        if len(parts)<=1:
            return self._read(parts[0]) if parts else {}
        result={}
        with ThreadPoolExecutor(max_workers=min(8,len(parts))) as pool:
            for rows in pool.map(self._read,parts):
                result.update(rows)
        return result


def verified_rows(store,rows):
    pending={}
    size=0
    count=0
    def flush():
        if pending:
            store.put_many(pending)
            if store.get_many(list(pending))!=pending:
                raise ValueError("HBase write verification failed")
    for key,value in rows:
        if key in pending:
            raise ValueError("duplicate row key")
        n=len(encoded(value))*4//3+len(key)*2+128
        if pending and (len(pending)>=WRITE_ROWS or size+n>WRITE_BYTES):
            flush()
            pending={}
            size=0
        pending[key]=value
        size+=n
        count+=1
    flush()
    return count


def bucket(key,prefix="tc"):
    return digest(key.encode())[:3 if prefix=="tc" else 2]


def catalog_rows(entries,prefix):
    buckets=defaultdict(dict)
    for key,value in entries.items():
        buckets[bucket(key,prefix)][key]=value
    rows={}
    refs={}
    for b,content in sorted(buckets.items()):
        key=f"{prefix}_{b}"
        rows[key]=content
        refs[b]=digest(encoded(content))
    return rows,refs


def load_postings(directory:Path):
    if not (directory/"_SUCCESS").is_file():
        raise ValueError("Spark postings output incomplete")
    for part in sorted(directory.glob("part-*")):
        with part.open() as stream:
            for line in stream:
                row=json.loads(line)
                yield row["key"],row["value"]


def posting_fingerprint(entry):
    # The accumulator is per term. Hash the canonical fixed-width tuple.
    k,t,b=entry
    return int.from_bytes(hashlib.sha256(ENTRY.pack(int(k,16),t,b)).digest(),"big")


def pack_document(record):
    raw=encoded(record)
    if len(raw)>MAX_DOCUMENT_BYTES:
        raise ValueError("document exceeds HBase payload budget")
    return {"n":len(raw),"b":b64(zlib.compress(raw,1))}


def unpack_document(block):
    n=block["n"]
    if type(n) is not int or not 1<=n<=MAX_DOCUMENT_BYTES:
        raise ValueError("invalid document payload size")
    dec=zlib.decompressobj()
    raw=dec.decompress(base64.b64decode(block["b"],validate=True),n+1)
    if len(raw)!=n or not dec.eof or dec.unused_data or dec.unconsumed_tail:
        raise ValueError("invalid document payload")
    record=json.loads(raw)
    if not isinstance(record,dict):
        raise ValueError("invalid document record")
    return record


def doc_ref(r,packed):
    title=normalize(r["title"])
    body=normalize(r["body"])
    return {"sha":digest(encoded(packed)),"source":r["source_id"],"department":r["department_type"],
            "format":r["format"],"title":r["title"],"title_norm":title,"published":valid_date(r),
            "collected":r["collected_at"],"body_sha":r["body_sha256"],"excluded":excluded_title(title),
            "phrase_hits":sorted(v for v in PHRASE_PROOFS if matches(v,body))}


def publish(store,run:Run,snapshot:Path,posting_rows):
    manifest=verify_snapshot(snapshot)
    if (run.snapshot_id,run.kind)!=(manifest["snapshot_id"],manifest["kind"]):
        raise ValueError("wrong HBase snapshot")
    expected=defaultdict(lambda:[0,0])
    docs={}
    modulus=2**256
    with (snapshot/"documents.jsonl").open() as stream:
        for line in stream:
            r=json.loads(line)
            docs[r["document_id"]]=r
            for term,entry in contributions(r):
                expected[term][0]+=1
                expected[term][1]=(expected[term][1]+posting_fingerprint(entry))%modulus
    actual=defaultdict(lambda:[0,0])
    term_refs={}
    catalog={}
    chunk_refs=defaultdict(dict)
    chunk_ranges=defaultdict(dict)
    seen=set()
    store.create()

    def accumulate(term,block):
        entries=unpack_entries(block)
        for entry in entries:
            if entry[0] not in docs:
                raise ValueError("posting references unknown doc")
            actual[term][0]+=1
            actual[term][1]=(actual[term][1]+posting_fingerprint(entry))%modulus
        return entries

    def checked():
        for key,value in posting_rows:
            if key in seen:
                raise ValueError("duplicate Spark row")
            seen.add(key)
            if key.startswith("p_"):
                _,term,index=key.split("_")
                if not index.isdecimal() or str(int(index))!=index:
                    raise ValueError("invalid chunk key")
                entries=accumulate(term,value)
                chunk_refs[term][index]={"count":len(entries),"sha256":digest(encoded(value))}
                chunk_ranges[term][index]=(entries[0][0],entries[-1][0])
                yield key,value
            elif key.startswith("t_"):
                term=key[2:]
                df=value["df"]
                if type(df) is not int or df<=0:
                    raise ValueError("invalid df")
                if df<=CHUNK_SIZE:
                    if set(value)!={"df","inline"} or len(accumulate(term,value["inline"]))!=df:
                        raise ValueError("invalid inline term")
                    term_refs[term]=None
                else:
                    if set(value)!={"df","chunks"} or set(value["chunks"])!={str(i) for i in range((df+CHUNK_SIZE-1)//CHUNK_SIZE)}:
                        raise ValueError("invalid chunk descriptor")
                    term_refs[term]=value["chunks"]
                # The authenticated hash bucket contains the entire descriptor.
                # Only high-DF blocks have separate HBase rows.
                catalog[term]=value
            else:
                raise ValueError("unknown posting row")
    count=verified_rows(store,checked())
    if dict(actual)!=dict(expected) or set(term_refs)!=set(expected):
        raise ValueError("incomplete or inconsistent postings")
    for term,refs in term_refs.items():
        if catalog[term]["df"]!=expected[term][0]:
            raise ValueError("term df mismatch")
        if (refs or {})!=chunk_refs.get(term,{}):
            raise ValueError("term/chunk metadata mismatch")
        if refs and (sum(v["count"] for v in refs.values())!=expected[term][0] or any(v["count"]!=min(CHUNK_SIZE,expected[term][0]-int(i)*CHUNK_SIZE) for i,v in refs.items())):
            raise ValueError("invalid chunk count")
        if refs:
            ranges=[chunk_ranges[term][i] for i in sorted(refs,key=int)]
            if any(a[1]>=b[0] for a,b in zip(ranges,ranges[1:])):
                raise ValueError("invalid chunk order")
    refs={}
    def packed_docs():
        for k,v in docs.items():
            packed=pack_document(v)
            refs[k]=doc_ref(v,packed)
            yield "d_"+k,packed
    count+=verified_rows(store,packed_docs())
    doc_rows,doc_refs=catalog_rows(refs,"dc")
    term_rows,term_catalog=catalog_rows(catalog,"tc")
    count+=verified_rows(store,doc_rows.items())
    count+=verified_rows(store,term_rows.items())
    meta={"run":run.__dict__,"manifest":manifest,"index_version":VERSION,
          "analyzer_version":ANALYZER_VERSION,"phrase_proofs":sorted(PHRASE_PROOFS),"doc_catalog":doc_refs,"term_catalog":term_catalog,
          "term_count":len(expected),"posting_count":sum(v[0] for v in expected.values()),
          "row_count":count+1,"inline_term_count":sum("inline" in v for v in catalog.values()),
          "attachment_counts":dict(Counter(r["source_id"] for r in docs.values() if r["format"]!="html"))}
    verified_rows(store,[("commit",meta)])
    return meta
