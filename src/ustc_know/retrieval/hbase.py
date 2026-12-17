"""Adaptive HBase retrieval: authenticated metadata-first filtering."""
from collections import defaultdict, OrderedDict
from datetime import date
from math import log
from threading import RLock
from ustc_know.corpus.snapshot import digest,encoded
from ustc_know.pipeline.hbase import VERSION,bucket,unpack_document,PHRASE_PROOFS
from ustc_know.pipeline.postings import shard_key,unpack_entries
from .analyzer import ANALYZER_VERSION,anchor_groups,exact_posting_proof,normalize,plan_query,matches
from .contract import Context,Result
from .policy import rank_candidate,finish


class HBaseRetrieval:
    def __init__(self,store,snapshot_id):
        self.store=store
        meta=store.get_many(["commit"]).get("commit")
        if not meta or meta["manifest"]["snapshot_id"]!=snapshot_id or meta["run"]["snapshot_id"]!=snapshot_id or meta["index_version"]!=VERSION or meta["analyzer_version"]!=ANALYZER_VERSION or meta.get("phrase_proofs")!=sorted(PHRASE_PROOFS):
            raise ValueError("HBase run not committed or wrong snapshot")
        self.meta=meta
        self.context=Context(snapshot_id,"hbase")
        self._catalogs=OrderedDict()
        self._lock=RLock()

    def checked(self,refs):
        if not refs:
            return {}
        found=self.store.get_many(list(refs))
        if found.keys()!=refs.keys() or any(digest(encoded(found[k]))!=h for k,h in refs.items()):
            raise ValueError("HBase row missing or corrupt")
        return found

    def catalogs(self,prefix,buckets):
        group=self.meta["doc_catalog" if prefix=="dc" else "term_catalog"]
        result={}
        missing={}
        with self._lock:
            for b in buckets:
                key=f"{prefix}_{b}"
                if b not in group:
                    result[b]={}
                elif key in self._catalogs:
                    self._catalogs.move_to_end(key)
                    result[b]=self._catalogs[key]
                else:
                    missing[key]=group[b]
        fetched=self.checked(missing)
        with self._lock:
            for key,v in fetched.items():
                result[key.split("_",1)[1]]=v
                self._catalogs[key]=v
            while len(self._catalogs)>512:
                self._catalogs.popitem(last=False)
        return result

    def refs(self,prefix,keys):
        buckets=self.catalogs(prefix,{bucket(k,prefix) for k in keys})
        return {k:buckets[bucket(k,prefix)][k] for k in keys if k in buckets[bucket(k,prefix)]}

    def documents(self,ids):
        ids=list(dict.fromkeys(ids))
        if len(ids)>100:
            raise ValueError("at most 100 document IDs")
        refs=self.refs("dc",ids)
        return self._documents(ids,refs)

    def _documents(self,ids,refs):
        rows=self.checked({"d_"+k:refs[k]["sha"] for k in ids if k in refs})
        records=[]
        for k in ids:
            if "d_"+k not in rows:
                continue
            rec=unpack_document(rows["d_"+k])
            if rec["document_id"]!=k or rec["body_sha256"]!=refs[k]["body_sha"]:
                raise ValueError("document identity mismatch")
            records.append(rec)
        return records

    def document(self,document_id):
        rows=self.documents([document_id])
        return rows[0] if rows else None

    def sources(self):
        m=self.meta["manifest"]
        return [{"source_id":k,"document_count":v,"attachment_count":self.meta["attachment_counts"].get(k,0)} for k,v in sorted(m["source_counts"].items())]

    def search(self,query):
        clauses=plan_query(query.text)
        if query.text.strip() and not clauses:
            return Result(self.context,0,(),None)
        scores=defaultdict(float)
        possible=[]
        proven=[]
        variant_possible=[]
        if clauses:
            groups=anchor_groups(clauses)
            terms={t for group in groups for variant in group for t in variant}
            metas=self.refs("tc",terms)
            chunks=self.checked({shard_key(t,i):v["sha256"] for t,m in metas.items() for i,v in m.get("chunks",{}).items()})
            postings={}
            for term,m in metas.items():
                blocks=[m["inline"]] if "inline" in m else [chunks[shard_key(term,i)] for i in sorted(m["chunks"],key=int)]
                entries=[entry for block in blocks for entry in unpack_entries(block)]
                if len(entries)!=m["df"] or any(a[0]>=b[0] for a,b in zip(entries,entries[1:])):
                    raise ValueError("posting count/order mismatch")
                postings[term]={entry[0] for entry in entries}
                weight=log(1+(self.meta["manifest"]["document_count"]-m["df"]+0.5)/(m["df"]+0.5))
                for key,t,b in entries:
                    scores[key]+=weight*(5*log(1+t)+log(1+b))
            for clause,group in zip(clauses,groups):
                maybe=set()
                sure=set()
                variant_sets=[]
                for variant,anchor_set in zip(clause.variants,group):
                    found=[postings.get(t,set()) for t in anchor_set]
                    candidates=set.intersection(*found) if found else set()
                    variant_sets.append(candidates)
                    maybe.update(candidates)
                    if exact_posting_proof(variant):
                        sure.update(candidates)
                possible.append(maybe)
                proven.append(sure)
                variant_possible.append(variant_sets)
            eligible=set.union(*possible)
            for i,c in enumerate(clauses):
                if c.required:
                    eligible.intersection_update(possible[i])
            ids=sorted(eligible)
            doc_refs=self.refs("dc",ids)
            if len(doc_refs)!=len(ids):
                raise ValueError("posting references missing document metadata")
        else:
            doc_refs={k:v for content in self.catalogs("dc",self.meta["doc_catalog"]).values() for k,v in content.items()}
            if len(doc_refs)!=self.meta["manifest"]["document_count"]:
                raise ValueError("document catalog count mismatch")
            ids=sorted(doc_refs)
        as_of=(query.as_of or date.today()).isoformat()
        selected=[]
        for key in ids:
            r=doc_refs[key]
            if r["excluded"] or any(want is not None and r[field]!=want for field,want in (
                ("source",query.source_id),("department",query.department_type),("format",query.format))):
                continue
            if query.attachments_only and r["format"]=="html":
                continue
            p=r["published"]
            if query.year is not None and (not p or p>as_of or int(p[:4])!=query.year):
                continue
            selected.append(key)
        candidates=[]
        # Browse needs no document body reads. Keyword matching reads only
        # metadata-filtered candidates, not every global posting.
        for start in range(0,len(selected),256):
            batch=selected[start:start+256]
            # Authenticated phrase evidence is generated from the original
            # normalized body. Only unresolved possible variants require I/O.
            known={}
            need_body=[]
            for key in batch:
                hits=set(doc_refs[key]["phrase_hits"])
                known[key]={i for i,c in enumerate(clauses)
                            if key in proven[i] or any(v in hits for v in c.variants)}
                if any(i not in known[key] and not any(
                        matches(v,doc_refs[key]["title_norm"]) for v in c.variants)
                       and any(v not in PHRASE_PROOFS and not exact_posting_proof(v)
                               and key in variant_possible[i][j]
                               for j,v in enumerate(c.variants))
                       for i,c in enumerate(clauses)):
                    need_body.append(key)
            bodies={r["document_id"]:normalize(r["body"]) for r in self._documents(need_body,doc_refs)}
            for key in batch:
                row={**doc_refs[key],"id":key,"body_norm":bodies.get(key,""), "score":scores[key]}
                candidate=rank_candidate(row,clauses,query,as_of,
                    known[key])
                if candidate is not None:
                    candidates.append(candidate)
        return finish(self.context,query,candidates)
