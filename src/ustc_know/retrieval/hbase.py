"""HBase retrieval over validated complete postings; shared final policy."""
from collections import defaultdict
from datetime import date
from math import log
from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.pipeline.hbase import VERSION, bucket
from ustc_know.pipeline.postings import term_key, shard_key
from .analyzer import ANALYZER_VERSION, anchors, fts_token, normalize, plan_query
from .contract import Context, Result
from .policy import rank_candidate, finish, valid_date, excluded_title


class HBaseRetrieval:
    def __init__(self, store, snapshot_id: str):
        self.store=store
        meta=store.get_many(["commit"]).get("commit")
        if not meta or meta["manifest"]["snapshot_id"]!=snapshot_id or meta["run"]["snapshot_id"]!=snapshot_id or meta["index_version"]!=VERSION or meta["analyzer_version"]!=ANALYZER_VERSION:
            raise ValueError("HBase run not committed or wrong snapshot")
        self.meta=meta
        self.context=Context(snapshot_id,"hbase")
        self._catalogs={}

    def checked(self, refs):
        found=self.store.get_many(list(refs))
        if found.keys()!=refs.keys() or any(digest(encoded(found[k]))!=h for k,h in refs.items()):
            raise ValueError("HBase row missing or corrupt")
        return found

    def catalog(self, prefix, b):
        group=self.meta["doc_catalog" if prefix=="dc" else "term_catalog"]
        if b not in group:
            return {}
        key=f"{prefix}_{b}"
        if key not in self._catalogs:
            self._catalogs[key]=self.checked({key:group[b]})[key]
        return self._catalogs[key]

    def documents(self, ids):
        ids=list(dict.fromkeys(ids))
        if len(ids)>100:
            raise ValueError("at most 100 document IDs")
        return self._documents(ids)

    def _documents(self, ids):
        refs={}
        for key in ids:
            h=self.catalog("dc",bucket(key)).get(key)
            if h:
                refs["d_"+key]=h
        rows=self.checked(refs)
        return [rows["d_"+k] for k in ids if "d_"+k in rows]

    def document(self, document_id):
        rows=self.documents([document_id])
        return rows[0] if rows else None

    def sources(self):
        m=self.meta["manifest"]
        return [{"source_id":k,"document_count":v,"attachment_count":self.meta["attachment_counts"].get(k,0)} for k,v in sorted(m["source_counts"].items())]

    def search(self, query):
        clauses=plan_query(query.text)
        if query.text.strip() and not clauses:
            return Result(self.context,0,(),None)
        scores=defaultdict(float)
        if clauses:
            terms={fts_token(t) for c in clauses for v in c.variants for t in anchors(v)}
            for term in sorted(terms):
                h=self.catalog("tc",bucket(term)).get(term)
                if h is None:
                    continue
                meta=self.checked({term_key(term):h})[term_key(term)]
                shards=self.checked({shard_key(term,b):v["sha256"] for b,v in meta["shards"].items()})
                if sum(map(len,shards.values()))!=meta["df"]:
                    raise ValueError("posting count mismatch")
                weight=log(1+(self.meta["manifest"]["document_count"]-meta["df"]+0.5)/(meta["df"]+0.5))
                for entries in shards.values():
                    for key,t,b in entries:
                        scores[key]+=weight*(5*log(1+t)+log(1+b))
            ids=sorted(scores)
        else:
            ids=sorted(k for b in self.meta["doc_catalog"] for k in self.catalog("dc",b))
            if len(ids)!=self.meta["manifest"]["document_count"]:
                raise ValueError("document catalog count mismatch")
        as_of=(query.as_of or date.today()).isoformat()
        candidates=[]
        for start in range(0,len(ids),100):
            batch=ids[start:start+100]
            records=self._documents(batch)
            if len(records)!=len(batch):
                raise ValueError("posting references missing document")
            for r in records:
                title=normalize(r["title"])
                if excluded_title(title):
                    continue
                if any(want is not None and r[field]!=want for field,want in (
                    ("source_id",query.source_id),("department_type",query.department_type),("format",query.format))):
                    continue
                if query.attachments_only and r["format"]=="html":
                    continue
                published=valid_date(r)
                if query.year is not None and (not published or published>as_of or int(published[:4])!=query.year):
                    continue
                row={"id":r["document_id"],"source":r["source_id"],"title":r["title"],
                     "format":r["format"],"published":published,"collected":r["collected_at"],
                     "title_norm":title,"body_norm":normalize(r["body"]) if clauses else "",
                     "body_sha":r["body_sha256"],"score":scores[r["document_id"]]}
                candidate=rank_candidate(row,clauses,query,as_of)
                if candidate is not None:
                    candidates.append(candidate)
        return finish(self.context,query,candidates)
